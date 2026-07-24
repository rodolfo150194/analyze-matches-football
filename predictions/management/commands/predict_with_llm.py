"""
Comando Django para analizar jornadas completas usando LLM (Groq)
Obtiene todos los datos de una jornada desde SofaScore y usa un LLM para analizar y recomendar apuestas

Uso:
  python manage.py predict_with_llm --competition PL --matchday 20 --season 2024
  python manage.py predict_with_llm --competition PL --matchday 20 --season 2024 --model llama-3.3-70b-versatile
"""

from django.core.management.base import BaseCommand
from predictions.models import Match, Team, TeamStats, HeadToHead, Competition
from django.db.models import Q
import os
import json
from datetime import datetime, timedelta
import requests


class Command(BaseCommand):
    help = 'Analiza una jornada completa usando LLM (Groq) para recomendar apuestas'

    def add_arguments(self, parser):
        parser.add_argument(
            '--competition',
            type=str,
            required=True,
            help='Codigo de competicion (ej: PL, PD, BL1)'
        )
        parser.add_argument(
            '--matchday',
            type=int,
            required=True,
            help='Numero de jornada'
        )
        parser.add_argument(
            '--season',
            type=int,
            required=True,
            help='Temporada (ej: 2024 para 2024/25)'
        )
        parser.add_argument(
            '--model',
            type=str,
            default='llama-3.3-70b-versatile',
            help='Modelo de Groq a usar (default: llama-3.3-70b-versatile)'
        )
        parser.add_argument(
            '--bankroll',
            type=float,
            default=1000,
            help='Bankroll de referencia para recomendaciones (default: 1000)'
        )
        parser.add_argument(
            '--temperature',
            type=float,
            default=0.3,
            help='Temperature para el modelo (default: 0.3 - mas determinista)'
        )

    def get_team_context(self, team, season, competition):
        """Obtiene contexto completo del equipo para el LLM"""

        # Estadisticas de temporada
        try:
            stats = TeamStats.objects.get(
                team=team,
                season=season,
                competition__code=competition
            )

            team_data = {
                'name': team.name,
                'short_name': team.short_name,
                'season_stats': {
                    'matches_played': stats.matches_played,
                    'wins': stats.wins,
                    'draws': stats.draws,
                    'losses': stats.losses,
                    'goals_for': stats.goals_for,
                    'goals_against': stats.goals_against,
                    'goal_difference': stats.goal_difference,
                    'points': stats.points,
                    'avg_goals_for': round(stats.avg_goals_for, 2) if stats.avg_goals_for else 0,
                    'avg_goals_against': round(stats.avg_goals_against, 2) if stats.avg_goals_against else 0,
                    'clean_sheets': stats.clean_sheets,
                    'btts_percentage': round((stats.btts_count / stats.matches_played * 100), 1) if stats.matches_played > 0 else 0,
                    'over_25_percentage': round((stats.over_25_count / stats.matches_played * 100), 1) if stats.matches_played > 0 else 0,
                },
                'home_stats': {
                    'matches': stats.home_matches,
                    'wins': stats.home_wins,
                    'draws': stats.home_draws,
                    'losses': stats.home_losses,
                    'goals_for': stats.home_goals_for,
                    'goals_against': stats.home_goals_against,
                } if stats.home_matches > 0 else None,
                'away_stats': {
                    'matches': stats.away_matches,
                    'wins': stats.away_wins,
                    'draws': stats.away_draws,
                    'losses': stats.away_losses,
                    'goals_for': stats.away_goals_for,
                    'goals_against': stats.away_goals_against,
                } if stats.away_matches > 0 else None,
                'form': {
                    'last_5_points': stats.form_points,
                    'last_5_goals_for': stats.form_goals_for,
                    'last_5_goals_against': stats.form_goals_against,
                }
            }

            # xG si esta disponible
            if stats.avg_xg_for:
                team_data['season_stats']['avg_xg_for'] = round(stats.avg_xg_for, 2)
                team_data['season_stats']['avg_xg_against'] = round(stats.avg_xg_against, 2)
                team_data['season_stats']['xg_overperformance'] = round(stats.xg_overperformance, 2)

            return team_data

        except TeamStats.DoesNotExist:
            return {
                'name': team.name,
                'short_name': team.short_name,
                'season_stats': None
            }

    def get_h2h_context(self, home_team, away_team):
        """Obtiene historial head-to-head"""
        try:
            h2h = HeadToHead.objects.filter(
                Q(team1=home_team, team2=away_team) | Q(team1=away_team, team2=home_team)
            ).first()

            if not h2h:
                return None

            # Parsear recent_matches si es un string JSON
            recent_matches = []
            if h2h.recent_matches:
                try:
                    if isinstance(h2h.recent_matches, str):
                        recent_matches = json.loads(h2h.recent_matches)[:5]
                    elif isinstance(h2h.recent_matches, list):
                        recent_matches = h2h.recent_matches[:5]
                except (json.JSONDecodeError, TypeError):
                    recent_matches = []

            # Determinar quien es team1 y team2
            if h2h.team1 == home_team:
                return {
                    'total_matches': h2h.total_matches,
                    'home_wins': h2h.team1_wins,
                    'away_wins': h2h.team2_wins,
                    'draws': h2h.draws,
                    'home_goals': h2h.team1_goals,
                    'away_goals': h2h.team2_goals,
                    'recent_matches': recent_matches
                }
            else:
                return {
                    'total_matches': h2h.total_matches,
                    'home_wins': h2h.team2_wins,
                    'away_wins': h2h.team1_wins,
                    'draws': h2h.draws,
                    'home_goals': h2h.team2_goals,
                    'away_goals': h2h.team1_goals,
                    'recent_matches': recent_matches
                }
        except Exception:
            return None

    def get_recent_matches(self, team, limit=5):
        """Obtiene ultimos N partidos del equipo"""
        recent = Match.objects.filter(
            Q(home_team=team) | Q(away_team=team),
            status='FINISHED'
        ).order_by('-utc_date')[:limit]

        results = []
        for match in recent:
            is_home = match.home_team == team
            result = {
                'date': match.utc_date.strftime('%Y-%m-%d'),
                'opponent': match.away_team.short_name if is_home else match.home_team.short_name,
                'venue': 'Home' if is_home else 'Away',
                'score': f"{match.home_score}-{match.away_score}",
                'goals_for': match.home_score if is_home else match.away_score,
                'goals_against': match.away_score if is_home else match.home_score,
            }

            # Determinar resultado
            if is_home:
                if match.home_score > match.away_score:
                    result['result'] = 'W'
                elif match.home_score < match.away_score:
                    result['result'] = 'L'
                else:
                    result['result'] = 'D'
            else:
                if match.away_score > match.home_score:
                    result['result'] = 'W'
                elif match.away_score < match.home_score:
                    result['result'] = 'L'
                else:
                    result['result'] = 'D'

            results.append(result)

        return results

    def build_prompt(self, matches_data, competition, matchday, season, bankroll):
        """Construye el prompt para el LLM"""

        prompt = f"""You are a professional sports betting analyst with expertise in football (soccer) predictions and value betting.

TASK: Analyze the following matchday and recommend the BEST betting opportunities based on statistical analysis.

COMPETITION: {competition}
MATCHDAY: {matchday}
SEASON: {season}/{season+1}
BANKROLL: €{bankroll}

MATCHES DATA:
"""

        for i, match_data in enumerate(matches_data, 1):
            prompt += f"\n{'='*80}\n"
            prompt += f"MATCH {i}: {match_data['home_team']['name']} vs {match_data['away_team']['name']}\n"
            prompt += f"Date: {match_data['date']}\n"
            prompt += f"{'='*80}\n\n"

            # Home Team
            prompt += f"HOME TEAM: {match_data['home_team']['name']}\n"
            if match_data['home_team']['season_stats']:
                stats = match_data['home_team']['season_stats']
                prompt += f"  Season: {stats['wins']}W {stats['draws']}D {stats['losses']}L | Points: {stats['points']}\n"
                prompt += f"  Goals: {stats['goals_for']} scored, {stats['goals_against']} conceded (Avg: {stats['avg_goals_for']}/{stats['avg_goals_against']})\n"
                prompt += f"  Clean sheets: {stats['clean_sheets']} | BTTS: {stats['btts_percentage']}% | Over 2.5: {stats['over_25_percentage']}%\n"

                if match_data['home_team']['home_stats']:
                    home_stats = match_data['home_team']['home_stats']
                    prompt += f"  AT HOME: {home_stats['wins']}W {home_stats['draws']}D {home_stats['losses']}L | "
                    prompt += f"Goals: {home_stats['goals_for']}/{home_stats['goals_against']}\n"

                if 'avg_xg_for' in stats:
                    prompt += f"  xG: {stats['avg_xg_for']} for, {stats['avg_xg_against']} against (Diff: {stats['xg_overperformance']:+.2f})\n"

                form = match_data['home_team']['form']
                prompt += f"  Form (L5): {form['last_5_points']} pts | Goals: {form['last_5_goals_for']}/{form['last_5_goals_against']}\n"

            if match_data['home_recent']:
                prompt += f"  Recent matches: {' '.join([m['result'] for m in match_data['home_recent']])}\n"

            prompt += "\n"

            # Away Team
            prompt += f"AWAY TEAM: {match_data['away_team']['name']}\n"
            if match_data['away_team']['season_stats']:
                stats = match_data['away_team']['season_stats']
                prompt += f"  Season: {stats['wins']}W {stats['draws']}D {stats['losses']}L | Points: {stats['points']}\n"
                prompt += f"  Goals: {stats['goals_for']} scored, {stats['goals_against']} conceded (Avg: {stats['avg_goals_for']}/{stats['avg_goals_against']})\n"
                prompt += f"  Clean sheets: {stats['clean_sheets']} | BTTS: {stats['btts_percentage']}% | Over 2.5: {stats['over_25_percentage']}%\n"

                if match_data['away_team']['away_stats']:
                    away_stats = match_data['away_team']['away_stats']
                    prompt += f"  AWAY: {away_stats['wins']}W {away_stats['draws']}D {away_stats['losses']}L | "
                    prompt += f"Goals: {away_stats['goals_for']}/{away_stats['goals_against']}\n"

                if 'avg_xg_for' in stats:
                    prompt += f"  xG: {stats['avg_xg_for']} for, {stats['avg_xg_against']} against (Diff: {stats['xg_overperformance']:+.2f})\n"

                form = match_data['away_team']['form']
                prompt += f"  Form (L5): {form['last_5_points']} pts | Goals: {form['last_5_goals_for']}/{form['last_5_goals_against']}\n"

            if match_data['away_recent']:
                prompt += f"  Recent matches: {' '.join([m['result'] for m in match_data['away_recent']])}\n"

            prompt += "\n"

            # Head to Head
            if match_data['h2h']:
                h2h = match_data['h2h']
                prompt += f"HEAD-TO-HEAD (Last {h2h['total_matches']} matches):\n"
                prompt += f"  {match_data['home_team']['short_name']}: {h2h['home_wins']}W | "
                prompt += f"Draws: {h2h['draws']} | "
                prompt += f"{match_data['away_team']['short_name']}: {h2h['away_wins']}W\n"
                prompt += f"  Goals: {h2h['home_goals']}-{h2h['away_goals']}\n"

                if h2h['recent_matches']:
                    prompt += f"  Recent: "
                    for rm in h2h['recent_matches']:
                        prompt += f"{rm.get('score', 'N/A')} "
                    prompt += "\n"

            prompt += "\n"

        prompt += f"\n{'='*80}\n"
        prompt += f"{'='*80}\n\n"

        prompt += """ANALYSIS REQUIREMENTS:

1. For EACH match, provide:
   - Match Result prediction (1X2) with probability estimates
   - Over/Under 2.5 goals prediction with probability
   - Both Teams To Score (BTTS) prediction with probability
   - Expected score range
   - Key factors influencing your prediction

2. Identify the TOP 3 VALUE BETS across all matches:
   - Market (e.g., "Match 1: Home Win", "Match 3: Over 2.5")
   - Your estimated probability (%)
   - Expected fair odds
   - Reasoning (max 2 sentences)
   - Recommended stake as % of bankroll (using Kelly criterion concept)
   - Risk level (Low/Medium/High)

3. Betting strategy recommendations:
   - Should bets be placed individually or in combinations?
   - Risk management advice
   - Markets to avoid and why

FORMAT YOUR RESPONSE AS JSON:
{
  "matches": [
    {
      "match_number": 1,
      "teams": "Home vs Away",
      "predictions": {
        "result": {"home": 0.XX, "draw": 0.XX, "away": 0.XX, "most_likely": "..."},
        "over_25": {"probability": 0.XX, "prediction": "Over/Under"},
        "btts": {"probability": 0.XX, "prediction": "Yes/No"},
        "expected_score": "X-X to X-X"
      },
      "key_factors": ["factor 1", "factor 2", "..."]
    }
  ],
  "top_value_bets": [
    {
      "rank": 1,
      "market": "Match X: Market Name",
      "probability": 0.XX,
      "fair_odds": X.XX,
      "reasoning": "Brief explanation",
      "stake_percentage": X.X,
      "risk_level": "Low/Medium/High"
    }
  ],
  "strategy": {
    "recommended_approach": "...",
    "risk_management": "...",
    "markets_to_avoid": "..."
  }
}

Begin your analysis:"""

        return prompt

    def call_groq_api(self, prompt, model, temperature):
        """Llama a la API de Groq"""
        api_key = os.getenv('GROQ_API_KEY')
        if not api_key:
            raise ValueError('GROQ_API_KEY no configurada en variables de entorno')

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
                    "content": "You are a professional sports betting analyst specializing in football predictions and value betting. You provide data-driven analysis and probability-based recommendations."
                },
                {
                    "role": "user",
                    "content": prompt
                }
            ],
            "temperature": temperature,
            "max_tokens": 4000,
            "response_format": {"type": "json_object"}  # Force JSON response
        }

        response = requests.post(url, headers=headers, json=payload, timeout=60)
        response.raise_for_status()

        result = response.json()
        return result['choices'][0]['message']['content']

    def handle(self, *args, **options):
        competition_code = options['competition']
        matchday = options['matchday']
        season = options['season']
        model = options['model']
        bankroll = options['bankroll']
        temperature = options['temperature']

        self.stdout.write("="*80)
        self.stdout.write(self.style.SUCCESS('ANALISIS DE JORNADA CON LLM (Groq)'))
        self.stdout.write("="*80)
        self.stdout.write(f"Competicion: {competition_code}")
        self.stdout.write(f"Jornada: {matchday}")
        self.stdout.write(f"Temporada: {season}/{season+1}")
        self.stdout.write(f"Modelo: {model}")
        self.stdout.write(f"Bankroll: EUR{bankroll:.2f}")
        self.stdout.write("")

        # Verificar API key
        if not os.getenv('GROQ_API_KEY'):
            self.stdout.write(self.style.ERROR('[ERROR] GROQ_API_KEY no configurada'))
            self.stdout.write('Configura la variable de entorno: export GROQ_API_KEY="tu_clave_aqui"')
            return

        # Obtener partidos de la jornada
        try:
            competition = Competition.objects.get(code=competition_code)
        except Competition.DoesNotExist:
            self.stdout.write(self.style.ERROR(f'[ERROR] Competicion {competition_code} no encontrada'))
            return

        matches = Match.objects.filter(
            competition=competition,
            season=season,
            matchday=matchday
        ).select_related('home_team', 'away_team', 'competition').order_by('utc_date')

        if not matches.exists():
            self.stdout.write(self.style.WARNING(f'[WARNING] No se encontraron partidos para la jornada {matchday}'))
            return

        self.stdout.write(f"[OK] {matches.count()} partidos encontrados")
        self.stdout.write("")

        # Recopilar datos de todos los partidos
        matches_data = []

        for match in matches:
            self.stdout.write(f"[INFO] Recopilando datos: {match.home_team.short_name} vs {match.away_team.short_name}")

            match_info = {
                'date': match.utc_date.strftime('%Y-%m-%d %H:%M'),
                'home_team': self.get_team_context(match.home_team, season, competition_code),
                'away_team': self.get_team_context(match.away_team, season, competition_code),
                'h2h': self.get_h2h_context(match.home_team, match.away_team),
                'home_recent': self.get_recent_matches(match.home_team, 5),
                'away_recent': self.get_recent_matches(match.away_team, 5),
            }

            matches_data.append(match_info)

        self.stdout.write("")
        self.stdout.write("[INFO] Construyendo prompt para LLM...")

        # Construir prompt
        prompt = self.build_prompt(matches_data, competition.name, matchday, season, bankroll)

        self.stdout.write(f"[INFO] Prompt generado ({len(prompt)} caracteres)")
        self.stdout.write("")
        self.stdout.write("[INFO] Llamando a Groq API...")
        self.stdout.write(f"[INFO] Esto puede tomar 30-60 segundos...")

        try:
            # Llamar a Groq
            response_text = self.call_groq_api(prompt, model, temperature)

            # Parsear respuesta JSON
            analysis = json.loads(response_text)

            self.stdout.write("")
            self.stdout.write("="*80)
            self.stdout.write(self.style.SUCCESS('[OK] ANALISIS COMPLETADO'))
            self.stdout.write("="*80)
            self.stdout.write("")

            # Mostrar predicciones por partido
            self.stdout.write(self.style.SUCCESS('PREDICCIONES POR PARTIDO:'))
            self.stdout.write("="*80)

            for match_pred in analysis.get('matches', []):
                self.stdout.write(f"\n[MATCH {match_pred['match_number']}] {match_pred['teams']}")
                self.stdout.write("-"*80)

                preds = match_pred['predictions']

                # Resultado
                result = preds['result']
                self.stdout.write(f"  Resultado: Home {result['home']*100:.1f}% | "
                                f"Draw {result['draw']*100:.1f}% | "
                                f"Away {result['away']*100:.1f}%")
                self.stdout.write(f"  Mas probable: {result['most_likely']}")

                # Over/Under
                ou = preds['over_25']
                self.stdout.write(f"  Over 2.5: {ou['probability']*100:.1f}% -> {ou['prediction']}")

                # BTTS
                btts = preds['btts']
                self.stdout.write(f"  BTTS: {btts['probability']*100:.1f}% -> {btts['prediction']}")

                # Score esperado
                self.stdout.write(f"  Score esperado: {preds['expected_score']}")

                # Factores clave
                self.stdout.write(f"  Factores clave:")
                for factor in match_pred.get('key_factors', []):
                    self.stdout.write(f"    - {factor}")

            # Top Value Bets
            self.stdout.write("\n" + "="*80)
            self.stdout.write(self.style.SUCCESS('TOP 3 VALUE BETS:'))
            self.stdout.write("="*80)

            for vb in analysis.get('top_value_bets', [])[:3]:
                risk_color = {
                    'Low': self.style.SUCCESS,
                    'Medium': self.style.WARNING,
                    'High': self.style.ERROR
                }.get(vb['risk_level'], self.style.NOTICE)

                self.stdout.write(f"\n[#{vb['rank']}] {vb['market']}")
                self.stdout.write(f"  Probabilidad estimada: {vb['probability']*100:.1f}%")
                self.stdout.write(f"  Cuota justa: {vb['fair_odds']:.2f}")
                self.stdout.write(f"  Stake recomendado: {vb['stake_percentage']:.1f}% (EUR{bankroll * vb['stake_percentage']/100:.2f})")
                self.stdout.write(risk_color(f"  Riesgo: {vb['risk_level']}"))
                self.stdout.write(f"  Razon: {vb['reasoning']}")

            # Estrategia
            strategy = analysis.get('strategy', {})
            if strategy:
                self.stdout.write("\n" + "="*80)
                self.stdout.write(self.style.SUCCESS('ESTRATEGIA DE APUESTAS:'))
                self.stdout.write("="*80)
                self.stdout.write(f"\nEnfoque recomendado:\n  {strategy.get('recommended_approach', 'N/A')}")
                self.stdout.write(f"\nGestion de riesgo:\n  {strategy.get('risk_management', 'N/A')}")
                self.stdout.write(f"\nMercados a evitar:\n  {strategy.get('markets_to_avoid', 'N/A')}")

            self.stdout.write("\n" + "="*80)
            self.stdout.write(self.style.SUCCESS('[OK] Analisis completado exitosamente'))
            self.stdout.write("="*80)

        except requests.exceptions.RequestException as e:
            self.stdout.write(self.style.ERROR(f'\n[ERROR] Error llamando a Groq API: {e}'))
            if hasattr(e, 'response') and e.response is not None:
                self.stdout.write(f'Response: {e.response.text}')

        except json.JSONDecodeError as e:
            self.stdout.write(self.style.ERROR(f'\n[ERROR] Error parseando respuesta JSON: {e}'))
            self.stdout.write(f'Respuesta recibida: {response_text[:500]}...')

        except Exception as e:
            self.stdout.write(self.style.ERROR(f'\n[ERROR] Error inesperado: {e}'))
            import traceback
            traceback.print_exc()
