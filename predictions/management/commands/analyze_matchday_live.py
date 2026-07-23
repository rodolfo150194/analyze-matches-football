"""
Comando Django para analizar jornadas EN VIVO usando SofaScore API + LLM
NO guarda nada en base de datos - análisis en tiempo real para apuestas profesionales

Obtiene:
- Stats de equipos (temporada completa, home/away, últimos 5)
- Lesiones y suspensiones actuales
- Alineaciones probables
- Próximos partidos (fixture congestion)
- Días de descanso
- Cuotas de múltiples bookmakers
- Stats detalladas: corners, shots, xG, possession
- Importancia del partido (posición en tabla)

Uso:
  python manage.py analyze_matchday_live --competition PL --round 20 --season 2025
  python manage.py analyze_matchday_live --competition PL --round 20 --season 2025 --fetch-odds
"""

from django.core.management.base import BaseCommand
from django.db import transaction
import requests
import json
import os
from datetime import datetime, timedelta
from collections import defaultdict
from predictions.sofascore_api import SofascoreAPI
from predictions.models import Competition, Match, LLMAnalysis, LLMValueBet
from asgiref.sync import async_to_sync, sync_to_async
import asyncio


class SofaScoreLiveClient:
    """Cliente para obtener datos en vivo de SofaScore usando SofascoreAPI"""

    # Mapeo de competiciones
    TOURNAMENT_IDS = {
        'PL': 17,      # Premier League
        'PD': 8,       # La Liga
        'BL1': 35,     # Bundesliga
        'SA': 23,      # Serie A
        'FL1': 34,     # Ligue 1
        'CL': 7,       # Champions League
        'WC': 16,      # FIFA World Cup
    }

    def __init__(self):
        self.api = SofascoreAPI()

    async def get_season_id(self, tournament_id, year):
        """Obtiene el season_id para un torneo y año"""
        data = await self.api.get_temporadas_ligas_info(tournament_id)
        seasons = data.get('seasons', [])

        # Buscar temporada que contenga el año
        for season in seasons:
            season_name = season.get('name', '')
            if str(year) in season_name or f"{year}/{year+1}" in season_name:
                return season['id']

        # Si no encuentra, devolver la más reciente
        return seasons[0]['id'] if seasons else None

    async def get_matchday_events(self, tournament_id, season_id, round_num):
        """Obtiene todos los eventos de una jornada"""
        data = await self.api.get_torneo_partidos_round(tournament_id, season_id, round_num)
        return data.get('events', [])

    async def get_team_statistics(self, team_id, tournament_id, season_id):
        """Obtiene estadísticas completas del equipo en la temporada"""
        try:
            endpoint = f"/team/{team_id}/unique-tournament/{tournament_id}/season/{season_id}/statistics/overall"
            data = await self.api._get(endpoint)
            return data.get('statistics', {})
        except:
            return {}

    async def get_team_form(self, team_id, tournament_id, season_id):
        """Obtiene forma reciente del equipo (últimos 5 partidos)"""
        try:
            endpoint = f"/team/{team_id}/unique-tournament/{tournament_id}/season/{season_id}/form/overall"
            data = await self.api._get(endpoint)
            return {
                'form': data.get('form', ''),  # "WWDLW"
                'position': data.get('position'),
                'value': data.get('value')  # Points in last 5
            }
        except:
            return {}

    async def get_team_injuries(self, team_id):
        """Obtiene jugadores lesionados/suspendidos"""
        try:
            data = await self.api.get_equipo_lesiones(team_id)
            injured = data.get('sidelined', [])
            return [{
                'name': p.get('player', {}).get('name'),
                'position': p.get('player', {}).get('position'),
                'type': p.get('type'),  # injury/suspension
                'reason': p.get('reason', 'Unknown')
            } for p in injured]
        except:
            return []

    async def get_event_statistics(self, event_id):
        """Obtiene estadísticas previas del evento (si ya se jugó)"""
        try:
            data = await self.api.get_partido_estadisticas(event_id)
            return data.get('statistics', [])
        except:
            return []

    async def get_event_lineups(self, event_id):
        """Obtiene alineaciones previstas o confirmadas"""
        try:
            return await self.api.get_partido_lineups(event_id)
        except:
            return {}

    async def get_team_next_matches(self, team_id, num=3):
        """Obtiene próximos N partidos del equipo (fixture congestion)"""
        try:
            data = await self.api.get_equipo_proximos_partidos(team_id)
            events = data.get('events', [])[:num]
            return [{
                'date': datetime.fromtimestamp(e.get('startTimestamp', 0)),
                'opponent': e.get('homeTeam', {}).get('name') if e.get('awayTeam', {}).get('id') == team_id else e.get('awayTeam', {}).get('name'),
                'tournament': e.get('tournament', {}).get('name'),
                'home_away': 'away' if e.get('awayTeam', {}).get('id') == team_id else 'home'
            } for e in events]
        except:
            return []

    async def get_team_last_matches(self, team_id, num=5):
        """Obtiene últimos N partidos del equipo"""
        try:
            data = await self.api.get_equipo_ultimos_partidos(team_id)
            events = data.get('events', [])[:num]
            results = []
            for e in events:
                if e.get('status', {}).get('type') != 'finished':
                    continue

                is_home = e.get('homeTeam', {}).get('id') == team_id
                home_score = e.get('homeScore', {}).get('current', 0)
                away_score = e.get('awayScore', {}).get('current', 0)

                results.append({
                    'date': datetime.fromtimestamp(e.get('startTimestamp', 0)).strftime('%Y-%m-%d'),
                    'opponent': e.get('awayTeam', {}).get('name') if is_home else e.get('homeTeam', {}).get('name'),
                    'score': f"{home_score}-{away_score}",
                    'venue': 'H' if is_home else 'A',
                    'result': 'W' if (is_home and home_score > away_score) or (not is_home and away_score > home_score) else 'L' if (is_home and home_score < away_score) or (not is_home and away_score < home_score) else 'D'
                })
            return results
        except:
            return []

    async def get_event_odds(self, event_id):
        """Obtiene cuotas de un evento desde SofaScore"""
        try:
            endpoint = f"/event/{event_id}/odds/1/all"
            data = await self.api._get(endpoint)
            return data
        except:
            return {}

    async def close(self):
        """Cierra el cliente API"""
        await self.api.close()


class OddsAPIClient:
    """Cliente para obtener cuotas de The Odds API"""

    BASE_URL = "https://api.the-odds-api.com/v4"

    SPORT_KEYS = {
        'PL': 'soccer_epl',
        'PD': 'soccer_spain_la_liga',
        'BL1': 'soccer_germany_bundesliga',
        'SA': 'soccer_italy_serie_a',
        'FL1': 'soccer_france_ligue_one',
        'CL': 'soccer_uefa_champs_league',
        'WC': 'soccer_fifa_world_cup',
    }

    def __init__(self, api_key):
        self.api_key = api_key

    def get_odds(self, competition_code):
        """Obtiene cuotas para una competición"""
        if not self.api_key:
            return []

        sport_key = self.SPORT_KEYS.get(competition_code)
        if not sport_key:
            return []

        url = f"{self.BASE_URL}/sports/{sport_key}/odds"
        params = {
            'apiKey': self.api_key,
            'regions': 'eu,us,uk',
            'markets': 'h2h,totals,btts',
            'oddsFormat': 'decimal'
        }

        try:
            resp = requests.get(url, params=params, timeout=30)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            print(f"[WARNING] Error fetching odds: {e}")
            return []


class Command(BaseCommand):
    help = 'Analiza una jornada EN VIVO desde SofaScore + LLM (sin guardar en BD)'

    def add_arguments(self, parser):
        parser.add_argument('--competition', type=str, required=True, help='Codigo (PL, PD, etc)')
        parser.add_argument('--round', type=int, required=True, help='Numero de jornada')
        parser.add_argument('--season', type=int, required=True, help='Temporada (2025 = 2025/26)')
        parser.add_argument('--model', type=str, default='llama-3.3-70b-versatile', help='Modelo Groq')
        parser.add_argument('--bankroll', type=float, default=1000, help='Bankroll')
        parser.add_argument('--temperature', type=float, default=0.2, help='Temperature (0.1-0.5)')
        parser.add_argument('--fetch-odds', action='store_true', help='Obtener cuotas de bookmakers')
        parser.add_argument('--save', action='store_true', help='Guardar análisis en base de datos')
        parser.add_argument('--only-upcoming', action='store_true', help='Solo partidos que no han empezado')
        parser.add_argument('--markets', type=str, default='1X2,GOALS', help='Mercados a analizar (1X2,GOALS,CORNERS,SHOTS)')

    def parse_statistics(self, stats):
        """Parsea estadísticas de SofaScore en formato útil"""
        result = {}

        # Si stats es un diccionario vacío o None, retornar vacío
        if not stats or not isinstance(stats, list):
            return result

        for period in stats:
            if not isinstance(period, dict):
                continue

            groups = period.get('groups', [])
            for group in groups:
                items = group.get('statisticsItems', [])
                for item in items:
                    key = item.get('name', '').lower().replace(' ', '_')
                    result[key] = {
                        'home': item.get('home'),
                        'away': item.get('away')
                    }
        return result

    def calculate_days_rest(self, last_match_date, next_match_date):
        """Calcula días de descanso"""
        if isinstance(last_match_date, str):
            last_match_date = datetime.strptime(last_match_date, '%Y-%m-%d')
        if isinstance(next_match_date, str):
            next_match_date = datetime.strptime(next_match_date, '%Y-%m-%d')
        return (next_match_date - last_match_date).days

    def parse_sofascore_odds(self, odds_data, home_team_name, away_team_name):
        """Parsea cuotas de SofaScore"""
        odds_info = {'margin': 0}

        if not odds_data or 'markets' not in odds_data:
            return odds_info

        markets = odds_data.get('markets', [])

        for market in markets:
            market_name = market.get('marketName', '').lower()
            choices = market.get('choices', [])

            # 1X2 (Full Time Result)
            if '1x2' in market_name or 'full time result' in market_name:
                h2h_odds = {}
                for choice in choices:
                    name = choice.get('name', '').lower()
                    fractional_value = choice.get('fractionalValue')

                    if fractional_value:
                        # Convertir de fracción a decimal
                        try:
                            if '/' in fractional_value:
                                num, den = fractional_value.split('/')
                                decimal_odds = (float(num) / float(den)) + 1
                            else:
                                decimal_odds = float(fractional_value)
                        except:
                            continue

                        if '1' in name or home_team_name.lower() in name:
                            h2h_odds['home'] = decimal_odds
                        elif 'x' in name or 'draw' in name:
                            h2h_odds['draw'] = decimal_odds
                        elif '2' in name or away_team_name.lower() in name:
                            h2h_odds['away'] = decimal_odds

                if len(h2h_odds) == 3:
                    odds_info['h2h'] = h2h_odds
                    # Calcular margin
                    odds_info['margin'] = (1/h2h_odds['home'] + 1/h2h_odds['draw'] + 1/h2h_odds['away'] - 1) * 100

            # Over/Under 2.5 goals
            elif 'over/under' in market_name and '2.5' in market_name:
                totals_odds = {}
                for choice in choices:
                    name = choice.get('name', '').lower()
                    fractional_value = choice.get('fractionalValue')

                    if fractional_value:
                        try:
                            if '/' in fractional_value:
                                num, den = fractional_value.split('/')
                                decimal_odds = (float(num) / float(den)) + 1
                            else:
                                decimal_odds = float(fractional_value)
                        except:
                            continue

                        if 'over' in name:
                            totals_odds['over'] = decimal_odds
                        elif 'under' in name:
                            totals_odds['under'] = decimal_odds

                if len(totals_odds) == 2:
                    odds_info['totals'] = totals_odds

            # Both Teams To Score
            elif 'both teams to score' in market_name or 'btts' in market_name:
                btts_odds = {}
                for choice in choices:
                    name = choice.get('name', '').lower()
                    fractional_value = choice.get('fractionalValue')

                    if fractional_value:
                        try:
                            if '/' in fractional_value:
                                num, den = fractional_value.split('/')
                                decimal_odds = (float(num) / float(den)) + 1
                            else:
                                decimal_odds = float(fractional_value)
                        except:
                            continue

                        if 'yes' in name:
                            btts_odds['yes'] = decimal_odds
                        elif 'no' in name:
                            btts_odds['no'] = decimal_odds

                if len(btts_odds) == 2:
                    odds_info['btts'] = btts_odds

        return odds_info

    def build_comprehensive_prompt(self, matches_data, competition, round_num, season, bankroll, markets=None):
        """Construye prompt ultra-completo para análisis profesional"""
        if markets is None:
            markets = ['1X2', 'GOALS']

        # Determinar qué mercados analizar
        analyze_1x2 = '1X2' in markets
        analyze_goals = 'GOALS' in markets
        analyze_corners = 'CORNERS' in markets
        analyze_shots = 'SHOTS' in markets

        markets_str = ', '.join(markets)

        prompt = f"""You are a PROFESSIONAL SPORTS BETTING ANALYST with 15+ years of experience in football betting markets. You specialize in value betting, statistical analysis, and market inefficiencies.

TASK: Provide EXPERT-LEVEL betting analysis for this matchday focusing ONLY on these markets: {markets_str}

IMPORTANT: Analyze and provide predictions ONLY for the selected markets to keep the analysis focused and noise-free.

COMPETITION: {competition}
MATCHDAY: {round_num}
SEASON: {season}/{season+1}
BANKROLL: €{bankroll}

"""

        for i, md in enumerate(matches_data, 1):
            prompt += f"\n{'='*80}\n"
            prompt += f"MATCH {i}: {md['home_team']['name']} vs {md['away_team']['name']}\n"
            prompt += f"Date: {md['date']} | Venue: {md.get('venue', 'Unknown')}\n"
            prompt += f"{'='*80}\n\n"

            # HOME TEAM
            prompt += f"HOME TEAM: {md['home_team']['name']}\n"
            prompt += f"{'─'*60}\n"

            stats = md['home_team']
            if stats.get('season_stats'):
                ss = stats['season_stats']
                prompt += f"Season Record: {ss.get('wins')}W-{ss.get('draws')}D-{ss.get('losses')}L | "
                prompt += f"Position: {ss.get('position', 'N/A')} | Points: {ss.get('points', 'N/A')}\n"
                prompt += f"Goals: {ss.get('goals_scored')}/{ss.get('goals_conceded')} (Avg: {ss.get('avg_goals_for', 0):.2f}/{ss.get('avg_goals_against', 0):.2f})\n"
                prompt += f"Home Record: {ss.get('home_wins')}W-{ss.get('home_draws')}D-{ss.get('home_losses')}L | "
                prompt += f"Goals: {ss.get('home_goals_for')}/{ss.get('home_goals_against')}\n"

                if ss.get('xg_for'):
                    prompt += f"xG: {ss.get('xg_for'):.2f} for / {ss.get('xg_against'):.2f} against (Diff: {ss.get('xg_diff', 0):+.2f})\n"

                prompt += f"Corners: {ss.get('avg_corners_for', 0):.1f} for / {ss.get('avg_corners_against', 0):.1f} against\n"
                prompt += f"Shots: {ss.get('avg_shots_for', 0):.1f} total ({ss.get('avg_shots_on_target_for', 0):.1f} on target)\n"
                prompt += f"BTTS%: {ss.get('btts_percentage', 0):.1f}% | Over 2.5%: {ss.get('over25_percentage', 0):.1f}%\n"

            if stats.get('form'):
                form = stats['form']
                prompt += f"Form (L5): {form.get('form', 'N/A')} | Points: {form.get('value', 'N/A')}\n"

            if stats.get('recent_matches'):
                prompt += f"Recent Results: "
                for rm in stats['recent_matches'][:5]:
                    prompt += f"{rm.get('result')}{rm.get('venue')[0]} "
                prompt += "\n"

            if stats.get('injuries'):
                prompt += f"[CRITICAL] Injuries/Suspensions ({len(stats['injuries'])}):\n"
                for inj in stats['injuries'][:5]:
                    prompt += f"  - {inj.get('name')} ({inj.get('position')}) - {inj.get('reason')}\n"

            if stats.get('days_rest'):
                prompt += f"Days Rest: {stats['days_rest']} days since last match\n"

            if stats.get('next_matches'):
                prompt += f"Next Fixtures: "
                for nm in stats['next_matches'][:2]:
                    prompt += f"{nm.get('opponent')} ({nm.get('home_away')[0].upper()}) | "
                prompt += "\n"

            # Lineups
            if stats.get('key_players'):
                prompt += f"Key Players Available: {', '.join(stats['key_players'][:5])}\n"

            prompt += "\n"

            # AWAY TEAM (mismo formato)
            prompt += f"AWAY TEAM: {md['away_team']['name']}\n"
            prompt += f"{'─'*60}\n"

            stats = md['away_team']
            if stats.get('season_stats'):
                ss = stats['season_stats']
                prompt += f"Season Record: {ss.get('wins')}W-{ss.get('draws')}D-{ss.get('losses')}L | "
                prompt += f"Position: {ss.get('position', 'N/A')} | Points: {ss.get('points', 'N/A')}\n"
                prompt += f"Goals: {ss.get('goals_scored')}/{ss.get('goals_conceded')} (Avg: {ss.get('avg_goals_for', 0):.2f}/{ss.get('avg_goals_against', 0):.2f})\n"
                prompt += f"Away Record: {ss.get('away_wins')}W-{ss.get('away_draws')}D-{ss.get('away_losses')}L | "
                prompt += f"Goals: {ss.get('away_goals_for')}/{ss.get('away_goals_against')}\n"

                if ss.get('xg_for'):
                    prompt += f"xG: {ss.get('xg_for'):.2f} for / {ss.get('xg_against'):.2f} against (Diff: {ss.get('xg_diff', 0):+.2f})\n"

                prompt += f"Corners: {ss.get('avg_corners_for', 0):.1f} for / {ss.get('avg_corners_against', 0):.1f} against\n"
                prompt += f"Shots: {ss.get('avg_shots_for', 0):.1f} total ({ss.get('avg_shots_on_target_for', 0):.1f} on target)\n"
                prompt += f"BTTS%: {ss.get('btts_percentage', 0):.1f}% | Over 2.5%: {ss.get('over25_percentage', 0):.1f}%\n"

            if stats.get('form'):
                form = stats['form']
                prompt += f"Form (L5): {form.get('form', 'N/A')} | Points: {form.get('value', 'N/A')}\n"

            if stats.get('recent_matches'):
                prompt += f"Recent Results: "
                for rm in stats['recent_matches'][:5]:
                    prompt += f"{rm.get('result')}{rm.get('venue')[0]} "
                prompt += "\n"

            if stats.get('injuries'):
                prompt += f"[CRITICAL] Injuries/Suspensions ({len(stats['injuries'])}):\n"
                for inj in stats['injuries'][:5]:
                    prompt += f"  - {inj.get('name')} ({inj.get('position')}) - {inj.get('reason')}\n"

            if stats.get('days_rest'):
                prompt += f"Days Rest: {stats['days_rest']} days since last match\n"

            if stats.get('next_matches'):
                prompt += f"Next Fixtures: "
                for nm in stats['next_matches'][:2]:
                    prompt += f"{nm.get('opponent')} ({nm.get('home_away')[0].upper()}) | "
                prompt += "\n"

            if stats.get('key_players'):
                prompt += f"Key Players Available: {', '.join(stats['key_players'][:5])}\n"

            prompt += "\n"

            # BOOKMAKER ODDS
            if md.get('odds'):
                prompt += f"BOOKMAKER ODDS (Market Consensus):\n"
                prompt += f"{'─'*60}\n"
                odds = md['odds']
                if odds.get('h2h'):
                    h2h = odds['h2h']
                    prompt += f"1X2: {h2h.get('home', 'N/A')} | {h2h.get('draw', 'N/A')} | {h2h.get('away', 'N/A')}\n"
                    prompt += f"  Implied: {100/h2h.get('home', 100):.1f}% | {100/h2h.get('draw', 100):.1f}% | {100/h2h.get('away', 100):.1f}%\n"

                if odds.get('totals'):
                    prompt += f"Over/Under 2.5: {odds['totals'].get('over', 'N/A')} / {odds['totals'].get('under', 'N/A')}\n"

                if odds.get('btts'):
                    prompt += f"BTTS: Yes {odds['btts'].get('yes', 'N/A')} / No {odds['btts'].get('no', 'N/A')}\n"

                prompt += f"  Bookmaker Margin: {odds.get('margin', 0):.2f}%\n"

            # HEAD TO HEAD
            if md.get('h2h'):
                h2h = md['h2h']
                prompt += f"\nHEAD-TO-HEAD:\n"
                prompt += f"Last {h2h.get('total', 0)} matches: "
                prompt += f"{md['home_team']['name']} {h2h.get('home_wins')}W | "
                prompt += f"Draw {h2h.get('draws')} | "
                prompt += f"{md['away_team']['name']} {h2h.get('away_wins')}W\n"
                prompt += f"Goals: {h2h.get('home_goals')}-{h2h.get('away_goals')}\n"

            # MATCH IMPORTANCE
            if md.get('importance'):
                imp = md['importance']
                prompt += f"\nMATCH IMPORTANCE:\n"
                prompt += f"  {md['home_team']['name']}: {imp.get('home', 'Medium')} (next: {imp.get('home_next', 'Unknown')})\n"
                prompt += f"  {md['away_team']['name']}: {imp.get('away', 'Medium')} (next: {imp.get('away_next', 'Unknown')})\n"

            prompt += "\n"

        # INSTRUCCIONES DETALLADAS
        prompt += f"\n{'='*80}\n"
        prompt += "ANALYSIS REQUIREMENTS:\n"
        prompt += f"{'='*80}\n\n"

        prompt += "Provide COMPREHENSIVE betting analysis for EACH match focusing on:\n\n"

        # Agregar instrucciones según mercados seleccionados
        section_num = 1
        if analyze_1x2:
            prompt += f"{section_num}. MATCH RESULT (1X2):\n"
            prompt += "   - Home Win probability (%)\n"
            prompt += "   - Draw probability (%)\n"
            prompt += "   - Away Win probability (%)\n"
            prompt += "   - Most likely outcome\n"
            prompt += "   - Confidence level (1-10)\n"
            prompt += "   - Key factors (injuries, form, h2h, rest days, fixture congestion)\n\n"
            section_num += 1

        if analyze_goals:
            prompt += f"{section_num}. GOALS MARKETS:\n"
            prompt += "   - Over/Under 2.5 Goals (FT) - probability & recommendation\n"
            prompt += "   - Over/Under 1.5 Goals (FT) - probability\n"
            prompt += "   - Over/Under 0.5 Goals (1H) - probability\n"
            prompt += "   - Over/Under 1.5 Goals (1H) - probability\n"
            prompt += "   - BTTS (Both Teams To Score) - probability & recommendation\n"
            prompt += "   - Expected score range (e.g., \"1-0 to 2-1\")\n\n"
            section_num += 1

        if analyze_corners:
            prompt += f"{section_num}. CORNERS MARKET:\n"
            prompt += "   - Total Corners prediction (exact number)\n"
            prompt += "   - Over/Under 9.5 Corners - probability\n"
            prompt += "   - Over/Under 10.5 Corners - probability\n"
            prompt += "   - Over/Under 11.5 Corners - probability\n"
            prompt += "   - Reasoning based on team averages\n\n"
            section_num += 1

        if analyze_shots:
            prompt += f"{section_num}. SHOTS MARKET:\n"
            prompt += "   - Total Shots prediction\n"
            prompt += "   - Over/Under 22.5 Shots - probability\n"
            prompt += "   - Shots on Target prediction\n"
            prompt += "   - Over/Under 9.5 Shots on Target - probability\n\n"
            section_num += 1

        prompt += f"{section_num}. CRITICAL FACTORS ANALYSIS:\n"
        prompt += """   - Impact of injuries/suspensions (how much does it affect odds?)
   - Fatigue factor (days rest, fixture congestion)
   - Motivation (league position, objectives)
   - Tactical matchup
   - Weather conditions (if relevant)

"""
        section_num += 1
        prompt += f"{section_num}. VALUE BET IDENTIFICATION:\n"
        prompt += """   - Compare your probabilities vs bookmaker odds
   - Identify markets with 5%+ edge
   - Calculate fair odds for each market

Then provide:

TOP 5 VALUE BETS (across all matches):
  For each bet provide:
  - Match & Market (e.g., "Match 3: Arsenal Win", "Match 1: Over 10.5 Corners")
  - Your probability estimate (%)
  - Bookmaker odds
  - Implied probability from odds (%)
  - EDGE (Your prob - Implied prob)
  - Fair odds (1 / your probability)
  - Recommended stake (% of bankroll using fractional Kelly: 0.25 * edge / (odds - 1))
  - Risk Level (Low/Medium/High)
  - Confidence (1-10)
  - Detailed reasoning (2-3 sentences explaining WHY this is value)

BETTING STRATEGY:
  - Should bets be singles or accumulators?
  - Risk management recommendations
  - Bankroll allocation across matches
  - Markets to AVOID and why
  - Best time to place bets (now vs closer to kickoff)
"""

        prompt += """
RESPOND IN VALID JSON FORMAT:
{
  "matches": [
    {
      "match_number": 1,
      "teams": "Home vs Away",
      "predictions": {"""

        # Agregar campos JSON según mercados seleccionados
        json_fields = []

        if analyze_1x2:
            json_fields.append("""
        "result": {
          "home": 0.XX,
          "draw": 0.XX,
          "away": 0.XX,
          "most_likely": "...",
          "confidence": X
        }""")

        if analyze_goals:
            json_fields.append("""
        "goals_ft": {
          "over_25": 0.XX,
          "over_15": 0.XX,
          "btts": 0.XX,
          "expected_score": "X-X to X-X"
        },
        "goals_1h": {
          "over_05": 0.XX,
          "over_15": 0.XX
        }""")

        if analyze_corners:
            json_fields.append("""
        "corners": {
          "total": X.X,
          "over_95": 0.XX,
          "over_105": 0.XX,
          "over_115": 0.XX
        }""")

        if analyze_shots:
            json_fields.append("""
        "shots": {
          "total": X.X,
          "over_225": 0.XX,
          "shots_on_target": X.X,
          "over_95_sot": 0.XX
        }""")

        prompt += ','.join(json_fields)

        prompt += """
      },
      "critical_factors": ["factor1", "factor2", ...],
      "injury_impact": "High/Medium/Low - explanation",
      "fatigue_impact": "High/Medium/Low - explanation",
      "value_markets": ["market1", "market2"]
    }
  ],
  "top_value_bets": [
    {
      "rank": 1,
      "match_number": 1,
      "match": "Match X",
      "market": "Market name",
      "your_probability": 0.XX,
      "bookmaker_odds": X.XX,
      "implied_probability": 0.XX,
      "edge": 0.XX,
      "fair_odds": X.XX,
      "stake_percentage": X.X,
      "risk_level": "Low/Medium/High",
      "confidence": X,
      "reasoning": "Detailed explanation..."
    }
  ],
  "strategy": {
    "recommended_approach": "...",
    "risk_management": "...",
    "bankroll_allocation": "...",
    "markets_to_avoid": "...",
    "timing_advice": "..."
  }
}
"""

        return prompt

    def call_groq_api(self, prompt, model, temperature):
        """Llama a Groq API"""
        api_key = os.getenv('GROQ_API_KEY')
        if not api_key:
            raise ValueError('GROQ_API_KEY no configurada')

        url = "https://api.groq.com/openai/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }

        payload = {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": "You are an elite professional sports betting analyst with deep expertise in football statistics, value betting, and market analysis. You provide precise, data-driven recommendations."
                },
                {
                    "role": "user",
                    "content": prompt
                }
            ],
            "temperature": temperature,
            "max_tokens": 8000,
            "response_format": {"type": "json_object"}
        }

        response = requests.post(url, headers=headers, json=payload, timeout=90)
        response.raise_for_status()

        result = response.json()
        return result['choices'][0]['message']['content']

    async def save_analysis_to_db(self, analysis, matches_data, competition_code, season, round_num, model, temperature, bankroll):
        """Guarda el análisis LLM en la base de datos"""
        try:
            # Obtener Competition
            competition = await sync_to_async(Competition.objects.get)(code=competition_code)

            # Procesar cada match del análisis
            for idx, match_analysis in enumerate(analysis.get('matches', [])):
                # Buscar el match correspondiente en matches_data
                if idx >= len(matches_data):
                    continue

                match_data = matches_data[idx]
                home_team_name = match_data['home_team']['name']
                away_team_name = match_data['away_team']['name']

                # Buscar el Match en BD
                match = await sync_to_async(
                    Match.objects.filter(
                        competition=competition,
                        season=season,
                        home_team__name__icontains=home_team_name.split()[-1],  # Último palabra del nombre
                        away_team__name__icontains=away_team_name.split()[-1],
                    ).first
                )()

                if not match:
                    self.stdout.write(f"[WARNING] No se encontró el partido {home_team_name} vs {away_team_name} en BD")
                    continue

                # Extraer predicciones
                preds = match_analysis.get('predictions', {})
                result_pred = preds.get('result', {})
                goals_ft = preds.get('goals_ft', {})
                goals_1h = preds.get('goals_1h', {})
                corners = preds.get('corners', {})
                shots = preds.get('shots', {})

                # Crear LLMAnalysis
                llm_analysis = await sync_to_async(LLMAnalysis.objects.create)(
                    match=match,
                    competition=competition,
                    matchday=round_num,
                    season=season,
                    llm_model=model,
                    temperature=temperature,
                    full_analysis=match_analysis,
                    # 1X2
                    prob_home=result_pred.get('home'),
                    prob_draw=result_pred.get('draw'),
                    prob_away=result_pred.get('away'),
                    predicted_result=result_pred.get('most_likely'),
                    result_confidence=result_pred.get('confidence'),
                    # Goals FT
                    prob_over_25_ft=goals_ft.get('over_25'),
                    prob_over_15_ft=goals_ft.get('over_15'),
                    prob_btts=goals_ft.get('btts'),
                    expected_score=goals_ft.get('expected_score'),
                    # Goals 1H
                    prob_over_05_1h=goals_1h.get('over_05'),
                    prob_over_15_1h=goals_1h.get('over_15'),
                    # Corners
                    total_corners_prediction=corners.get('total'),
                    prob_over_95_corners=corners.get('over_95'),
                    prob_over_105_corners=corners.get('over_105'),
                    prob_over_115_corners=corners.get('over_115'),
                    # Shots
                    total_shots_prediction=shots.get('total'),
                    prob_over_225_shots=shots.get('over_225'),
                    total_sot_prediction=shots.get('shots_on_target'),
                    prob_over_95_sot=shots.get('over_95_sot'),
                    # Factores
                    critical_factors=match_analysis.get('critical_factors', []),
                    injury_impact=match_analysis.get('injury_impact'),
                    fatigue_impact=match_analysis.get('fatigue_impact'),
                    value_markets=match_analysis.get('value_markets', []),
                    # Odds snapshot
                    odds_snapshot=match_data.get('odds'),
                )

                # Avoid accessing ForeignKey in async context
                match_info = f"{home_team_name} vs {away_team_name}"
                self.stdout.write(f"[OK] Análisis guardado: {match_info}")

            # Guardar value bets
            for vb_data in analysis.get('top_value_bets', [])[:5]:
                # Encontrar el match por el nombre
                match_str = vb_data.get('match', '')
                # Extraer nombres de equipos del string "Match X" o similar
                # Por ahora, buscaremos en matches_data por ranking

                # Buscar el análisis correspondiente
                match_number = vb_data.get('match_number')
                if match_number and match_number <= len(matches_data):
                    match_data = matches_data[match_number - 1]
                    home_team_name = match_data['home_team']['name']
                    away_team_name = match_data['away_team']['name']
                    match_info = f"{home_team_name} vs {away_team_name}"

                    match = await sync_to_async(
                        Match.objects.filter(
                            competition=competition,
                            season=season,
                            home_team__name__icontains=home_team_name.split()[-1],
                            away_team__name__icontains=away_team_name.split()[-1],
                        ).first
                    )()

                    if match:
                        # Buscar el LLMAnalysis correspondiente
                        llm_analysis = await sync_to_async(
                            LLMAnalysis.objects.filter(match=match).order_by('-analyzed_at').first
                        )()

                        if llm_analysis:
                            await sync_to_async(LLMValueBet.objects.create)(
                                analysis=llm_analysis,
                                match=match,
                                rank=vb_data.get('rank'),
                                market=vb_data.get('market'),
                                llm_probability=vb_data.get('your_probability'),
                                bookmaker_odds=vb_data.get('bookmaker_odds'),
                                implied_probability=vb_data.get('implied_probability'),
                                edge=vb_data.get('edge'),
                                fair_odds=vb_data.get('fair_odds'),
                                stake_percentage=vb_data.get('stake_percentage'),
                                stake_amount=bankroll * vb_data.get('stake_percentage', 0) / 100,
                                risk_level=vb_data.get('risk_level', 'Medium'),
                                confidence=vb_data.get('confidence'),
                                reasoning=vb_data.get('reasoning'),
                                result='pending',
                            )
                            self.stdout.write(f"[OK] Value bet guardada: {vb_data.get('market')} - {match_info}")

            self.stdout.write(self.style.SUCCESS(f"\n[OK] Análisis completo guardado en base de datos"))

        except Exception as e:
            self.stdout.write(self.style.ERROR(f"\n[ERROR] No se pudo guardar en BD: {e}"))
            import traceback
            traceback.print_exc()

    def handle(self, *args, **options):
        """Entry point - runs async analysis"""
        asyncio.run(self.analyze_async(*args, **options))

    async def analyze_async(self, *args, **options):
        """Main async analysis method"""
        competition_code = options['competition']
        round_num = options['round']
        season = options['season']
        model = options['model']
        bankroll = options['bankroll']
        temperature = options['temperature']
        fetch_odds = options['fetch_odds']
        save_to_db = options['save']
        only_upcoming = options.get('only_upcoming', False)
        markets_str = options.get('markets', '1X2,GOALS')
        markets = [m.strip() for m in markets_str.split(',')]

        self.stdout.write("="*80)
        self.stdout.write(self.style.SUCCESS('ANALISIS PROFESIONAL EN VIVO - SofaScore + LLM'))
        self.stdout.write("="*80)
        self.stdout.write(f"Competicion: {competition_code}")
        self.stdout.write(f"Jornada: {round_num}")
        self.stdout.write(f"Temporada: {season}/{season+1}")
        self.stdout.write(f"Modelo LLM: {model}")
        self.stdout.write(f"Bankroll: EUR{bankroll:.2f}")
        self.stdout.write(f"Temperature: {temperature}")
        self.stdout.write(f"Mercados: {', '.join(markets)}")
        if only_upcoming:
            self.stdout.write(self.style.WARNING("[FILTRO] Solo partidos pendientes (no iniciados)"))
        self.stdout.write("")

        # Inicializar clientes
        sofascore = SofaScoreLiveClient()

        try:
            # Obtener tournament ID
            tournament_id = sofascore.TOURNAMENT_IDS.get(competition_code)
            if not tournament_id:
                self.stdout.write(self.style.ERROR(f'[ERROR] Competicion {competition_code} no soportada'))
                return

            # Obtener season ID
            self.stdout.write("[INFO] Obteniendo season ID...")
            season_id = await sofascore.get_season_id(tournament_id, season)
            if not season_id:
                self.stdout.write(self.style.ERROR('[ERROR] No se pudo obtener season ID'))
                return

            self.stdout.write(f"[OK] Season ID: {season_id}")

            # Obtener eventos de la jornada
            self.stdout.write(f"[INFO] Obteniendo partidos de la jornada {round_num}...")
            events = await sofascore.get_matchday_events(tournament_id, season_id, round_num)

            if not events:
                self.stdout.write(self.style.WARNING(f'[WARNING] No se encontraron partidos'))
                return

            # Filtrar por estado si only_upcoming está activado
            if only_upcoming:
                original_count = len(events)
                events = [e for e in events if e.get('status', {}).get('type') in ['notstarted', 'postponed']]
                filtered_count = original_count - len(events)
                if filtered_count > 0:
                    self.stdout.write(f"[INFO] Filtrados {filtered_count} partidos ya iniciados/finalizados")

            if not events:
                self.stdout.write(self.style.WARNING(f'[WARNING] No hay partidos pendientes'))
                return

            self.stdout.write(f"[OK] {len(events)} partidos encontrados")
            self.stdout.write("")

            # Obtener odds desde SofaScore si está habilitado
            self.stdout.write("[INFO] Las cuotas se obtendran de SofaScore para cada partido...")
            self.stdout.write("")

            # Recopilar datos completos para cada partido
            matches_data = []

            for event in events:
                home_team_data = event.get('homeTeam', {})
                away_team_data = event.get('awayTeam', {})

                home_team_id = home_team_data.get('id')
                away_team_id = away_team_data.get('id')
                event_id = event.get('id')

                match_date = datetime.fromtimestamp(event.get('startTimestamp', 0))

                self.stdout.write(f"[INFO] Procesando: {home_team_data.get('name')} vs {away_team_data.get('name')}")

                match_info = {
                    'date': match_date.strftime('%Y-%m-%d %H:%M'),
                    'venue': event.get('venue', {}).get('stadium', {}).get('name', 'Unknown'),
                    'home_team': {'name': home_team_data.get('name')},
                    'away_team': {'name': away_team_data.get('name')}
                }

                # Obtener datos del equipo local
                home_stats = await sofascore.get_team_statistics(home_team_id, tournament_id, season_id)
                home_form = await sofascore.get_team_form(home_team_id, tournament_id, season_id)
                home_injuries = await sofascore.get_team_injuries(home_team_id)
                home_next = await sofascore.get_team_next_matches(home_team_id, 3)
                home_last = await sofascore.get_team_last_matches(home_team_id, 5)

                # Parsear stats del equipo local
                home_parsed = self.parse_statistics(home_stats) if home_stats else {}

                match_info['home_team']['season_stats'] = {
                    'wins': home_parsed.get('wins', {}).get('home', 0),
                    'draws': home_parsed.get('draws', {}).get('home', 0),
                    'losses': home_parsed.get('losses', {}).get('home', 0),
                    'position': home_form.get('position', 'N/A'),
                    'points': home_parsed.get('points', {}).get('home', 0),
                    'goals_scored': home_parsed.get('goals', {}).get('home', 0),
                    'goals_conceded': home_parsed.get('goals_conceded', {}).get('home', 0),
                    'avg_goals_for': home_parsed.get('average_goals_per_game', {}).get('home', 0),
                    'avg_goals_against': home_parsed.get('average_goals_conceded_per_game', {}).get('home', 0),
                    'home_wins': home_parsed.get('home_wins', {}).get('home', 0),
                    'home_draws': home_parsed.get('home_draws', {}).get('home', 0),
                    'home_losses': home_parsed.get('home_losses', {}).get('home', 0),
                    'home_goals_for': home_parsed.get('home_goals', {}).get('home', 0),
                    'home_goals_against': home_parsed.get('home_goals_conceded', {}).get('home', 0),
                    'xg_for': home_parsed.get('expected_goals', {}).get('home', 0),
                    'xg_against': home_parsed.get('expected_goals_against', {}).get('home', 0),
                    'xg_diff': home_parsed.get('expected_goals', {}).get('home', 0) - home_parsed.get('expected_goals_against', {}).get('home', 0),
                    'avg_corners_for': home_parsed.get('corner_kicks', {}).get('home', 0),
                    'avg_corners_against': home_parsed.get('corner_kicks_against', {}).get('home', 0),
                    'avg_shots_for': home_parsed.get('total_shots', {}).get('home', 0),
                    'avg_shots_on_target_for': home_parsed.get('shots_on_target', {}).get('home', 0),
                    'btts_percentage': home_parsed.get('both_teams_to_score_percentage', {}).get('home', 0),
                    'over25_percentage': home_parsed.get('over_2.5_goals_percentage', {}).get('home', 0),
                }

                match_info['home_team']['form'] = home_form
                match_info['home_team']['injuries'] = home_injuries
                match_info['home_team']['next_matches'] = home_next
                match_info['home_team']['recent_matches'] = home_last

                # Calcular días de descanso
                if home_last:
                    last_date = home_last[0].get('date')
                    match_info['home_team']['days_rest'] = self.calculate_days_rest(last_date, match_date)

                # Obtener datos del equipo visitante (mismo proceso)
                away_stats = await sofascore.get_team_statistics(away_team_id, tournament_id, season_id)
                away_form = await sofascore.get_team_form(away_team_id, tournament_id, season_id)
                away_injuries = await sofascore.get_team_injuries(away_team_id)
                away_next = await sofascore.get_team_next_matches(away_team_id, 3)
                away_last = await sofascore.get_team_last_matches(away_team_id, 5)

                away_parsed = self.parse_statistics(away_stats) if away_stats else {}

                match_info['away_team']['season_stats'] = {
                    'wins': away_parsed.get('wins', {}).get('away', 0),
                    'draws': away_parsed.get('draws', {}).get('away', 0),
                    'losses': away_parsed.get('losses', {}).get('away', 0),
                    'position': away_form.get('position', 'N/A'),
                    'points': away_parsed.get('points', {}).get('away', 0),
                    'goals_scored': away_parsed.get('goals', {}).get('away', 0),
                    'goals_conceded': away_parsed.get('goals_conceded', {}).get('away', 0),
                    'avg_goals_for': away_parsed.get('average_goals_per_game', {}).get('away', 0),
                    'avg_goals_against': away_parsed.get('average_goals_conceded_per_game', {}).get('away', 0),
                    'away_wins': away_parsed.get('away_wins', {}).get('away', 0),
                    'away_draws': away_parsed.get('away_draws', {}).get('away', 0),
                    'away_losses': away_parsed.get('away_losses', {}).get('away', 0),
                    'away_goals_for': away_parsed.get('away_goals', {}).get('away', 0),
                    'away_goals_against': away_parsed.get('away_goals_conceded', {}).get('away', 0),
                    'xg_for': away_parsed.get('expected_goals', {}).get('away', 0),
                    'xg_against': away_parsed.get('expected_goals_against', {}).get('away', 0),
                    'xg_diff': away_parsed.get('expected_goals', {}).get('away', 0) - away_parsed.get('expected_goals_against', {}).get('away', 0),
                    'avg_corners_for': away_parsed.get('corner_kicks', {}).get('away', 0),
                    'avg_corners_against': away_parsed.get('corner_kicks_against', {}).get('away', 0),
                    'avg_shots_for': away_parsed.get('total_shots', {}).get('away', 0),
                    'avg_shots_on_target_for': away_parsed.get('shots_on_target', {}).get('away', 0),
                    'btts_percentage': away_parsed.get('both_teams_to_score_percentage', {}).get('away', 0),
                    'over25_percentage': away_parsed.get('over_2.5_goals_percentage', {}).get('away', 0),
                }

                match_info['away_team']['form'] = away_form
                match_info['away_team']['injuries'] = away_injuries
                match_info['away_team']['next_matches'] = away_next
                match_info['away_team']['recent_matches'] = away_last

                if away_last:
                    last_date = away_last[0].get('date')
                    match_info['away_team']['days_rest'] = self.calculate_days_rest(last_date, match_date)

                # Obtener cuotas desde SofaScore si está habilitado
                if fetch_odds:
                    self.stdout.write(f"  Obteniendo cuotas...")
                    odds_data = await sofascore.get_event_odds(event_id)
                    if odds_data:
                        odds_info = self.parse_sofascore_odds(
                            odds_data,
                            home_team_data.get('name'),
                            away_team_data.get('name')
                        )
                        if odds_info.get('h2h') or odds_info.get('totals') or odds_info.get('btts'):
                            match_info['odds'] = odds_info
                            self.stdout.write(f"  [OK] Cuotas obtenidas")
                        else:
                            self.stdout.write(f"  [WARNING] No se encontraron cuotas")
                    else:
                        self.stdout.write(f"  [WARNING] No se pudieron obtener cuotas")

                matches_data.append(match_info)

            self.stdout.write("")
            self.stdout.write("[INFO] Construyendo prompt ultra-completo para LLM...")

            # Construir prompt
            prompt = self.build_comprehensive_prompt(matches_data, competition_code, round_num, season, bankroll, markets)

            self.stdout.write(f"[OK] Prompt generado ({len(prompt)} caracteres)")
            self.stdout.write("")
            self.stdout.write("[INFO] Llamando a Groq API (esto puede tomar 60-90 segundos)...")

            try:
                # Llamar a Groq
                response_text = self.call_groq_api(prompt, model, temperature)

                # Parsear JSON
                analysis = json.loads(response_text)

                self.stdout.write("")
                self.stdout.write("="*80)
                self.stdout.write(self.style.SUCCESS('[OK] ANALISIS PROFESIONAL COMPLETADO'))
                self.stdout.write("="*80)
                self.stdout.write("")

                # Mostrar predicciones detalladas
                self.stdout.write(self.style.SUCCESS('PREDICCIONES DETALLADAS:'))
                self.stdout.write("="*80)

                for match in analysis.get('matches', []):
                    self.stdout.write(f"\n[MATCH {match['match_number']}] {match['teams']}")
                    self.stdout.write("-"*80)

                    preds = match['predictions']

                    # Resultado (solo si se analizó)
                    if 'result' in preds:
                        result = preds['result']
                        self.stdout.write(f"  Resultado: H {result['home']*100:.1f}% | D {result['draw']*100:.1f}% | A {result['away']*100:.1f}%")
                        self.stdout.write(f"  Mas probable: {result['most_likely']} (Confianza: {result.get('confidence', 5)}/10)")

                    # Goles FT (solo si se analizó)
                    if 'goals_ft' in preds:
                        goals_ft = preds['goals_ft']
                        self.stdout.write(f"  Over 2.5 FT: {goals_ft['over_25']*100:.1f}% | Over 1.5 FT: {goals_ft.get('over_15', 0)*100:.1f}%")
                        self.stdout.write(f"  BTTS: {goals_ft['btts']*100:.1f}% | Score: {goals_ft['expected_score']}")

                    # Goles 1H (solo si se analizó)
                    if 'goals_1h' in preds:
                        goals_1h = preds['goals_1h']
                        self.stdout.write(f"  1H: Over 0.5: {goals_1h.get('over_05', 0)*100:.1f}% | Over 1.5: {goals_1h.get('over_15', 0)*100:.1f}%")

                    # Corners (solo si se analizó)
                    if 'corners' in preds:
                        corners = preds['corners']
                        self.stdout.write(f"  Corners: Total {corners['total']:.1f} | O9.5: {corners['over_95']*100:.1f}% | O10.5: {corners['over_105']*100:.1f}% | O11.5: {corners.get('over_115', 0)*100:.1f}%")

                    # Shots (solo si se analizó)
                    if 'shots' in preds:
                        shots = preds['shots']
                        self.stdout.write(f"  Shots: Total {shots['total']:.1f} | O22.5: {shots.get('over_225', 0)*100:.1f}% | SoT: {shots['shots_on_target']:.1f}")

                    # Factores críticos
                    self.stdout.write(f"  Factores clave:")
                    for factor in match.get('critical_factors', []):
                        self.stdout.write(f"    - {factor}")

                    # Impactos
                    self.stdout.write(f"  Impacto lesiones: {match.get('injury_impact', 'N/A')}")
                    self.stdout.write(f"  Impacto fatiga: {match.get('fatigue_impact', 'N/A')}")

                    if match.get('value_markets'):
                        self.stdout.write(f"  Mercados con value: {', '.join(match['value_markets'])}")

                # TOP VALUE BETS
                self.stdout.write("\n" + "="*80)
                self.stdout.write(self.style.SUCCESS('TOP 5 VALUE BETS:'))
                self.stdout.write("="*80)

                for vb in analysis.get('top_value_bets', [])[:5]:
                    risk_color = {
                        'Low': self.style.SUCCESS,
                        'Medium': self.style.WARNING,
                        'High': self.style.ERROR
                    }.get(vb['risk_level'], self.style.NOTICE)

                    self.stdout.write(f"\n[#{vb['rank']}] {vb['match']} - {vb['market']}")
                    self.stdout.write(f"  Tu probabilidad: {vb['your_probability']*100:.1f}%")
                    self.stdout.write(f"  Cuota bookmaker: {vb['bookmaker_odds']:.2f} (Implied: {vb['implied_probability']*100:.1f}%)")
                    self.stdout.write(self.style.SUCCESS(f"  EDGE: +{vb['edge']*100:.1f}%"))
                    self.stdout.write(f"  Cuota justa: {vb['fair_odds']:.2f}")
                    self.stdout.write(f"  Stake: {vb['stake_percentage']:.1f}% (EUR{bankroll * vb['stake_percentage']/100:.2f})")
                    self.stdout.write(risk_color(f"  Riesgo: {vb['risk_level']} | Confianza: {vb['confidence']}/10"))
                    self.stdout.write(f"  Razon: {vb['reasoning']}")

                # ESTRATEGIA
                strategy = analysis.get('strategy', {})
                if strategy:
                    self.stdout.write("\n" + "="*80)
                    self.stdout.write(self.style.SUCCESS('ESTRATEGIA PROFESIONAL:'))
                    self.stdout.write("="*80)
                    self.stdout.write(f"\nEnfoque:\n  {strategy.get('recommended_approach', 'N/A')}")
                    self.stdout.write(f"\nGestion de riesgo:\n  {strategy.get('risk_management', 'N/A')}")
                    self.stdout.write(f"\nAsignacion de bankroll:\n  {strategy.get('bankroll_allocation', 'N/A')}")
                    self.stdout.write(f"\nMercados a evitar:\n  {strategy.get('markets_to_avoid', 'N/A')}")
                    self.stdout.write(f"\nTiming:\n  {strategy.get('timing_advice', 'N/A')}")

                self.stdout.write("\n" + "="*80)
                self.stdout.write(self.style.SUCCESS('[OK] Analisis completado'))
                self.stdout.write("="*80)

                # Output JSON for parsing by web interface
                self.stdout.write("\n\nJSON_OUTPUT_START")
                self.stdout.write(json.dumps(analysis))
                self.stdout.write("JSON_OUTPUT_END\n")

                # Guardar análisis en base de datos si se solicitó
                if save_to_db:
                    self.stdout.write("\n" + "="*80)
                    self.stdout.write("[INFO] Guardando análisis en base de datos...")
                    await self.save_analysis_to_db(
                        analysis,
                        matches_data,
                        competition_code,
                        season,
                        round_num,
                        model,
                        temperature,
                        bankroll
                    )
                else:
                    self.stdout.write("\n[INFO] Análisis NO guardado en BD (usa --save para guardar)")

            except requests.exceptions.RequestException as e:
                self.stdout.write(self.style.ERROR(f'\n[ERROR] Error API: {e}'))
                if hasattr(e, 'response') and e.response is not None:
                    self.stdout.write(f'Response: {e.response.text[:500]}')

            except json.JSONDecodeError as e:
                self.stdout.write(self.style.ERROR(f'\n[ERROR] JSON parse: {e}'))
                self.stdout.write(f'Response: {response_text[:500]}...')

            except Exception as e:
                self.stdout.write(self.style.ERROR(f'\n[ERROR] {e}'))
                import traceback
                traceback.print_exc()

        finally:
            # Always close the API client
            await sofascore.close()
