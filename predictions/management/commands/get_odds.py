"""
Comando Django para obtener cuotas de casas de apuestas con análisis de value bets
Uso: python manage.py get_odds --days 7 --competitions PL,PD
"""

from django.core.management.base import BaseCommand
from predictions.models import Match, Competition, Prediction
from django.utils import timezone
from datetime import timedelta
import requests
import os
import sys
from pathlib import Path

# Importar funciones del value_analyzer
sys.path.append(str(Path(__file__).parent.parent.parent / 'ml'))
from dataclasses import dataclass
from typing import Optional


# ============================================================================
# FUNCIONES DE VALUE BET ANALYSIS
# Uses odds_utils for proper de-vig (fair probability) instead of raw 1/odds.
# ============================================================================

from predictions.ml.odds_utils import (
    devig_proportional,
    edge as _calc_edge,
    overround as _overround,
    fair_odds as _fair_odds,
)
# devig_proportional also used directly in handle() for O/U de-vig



@dataclass
class ValueBet:
    outcome: str
    model_prob: float
    odds: float
    fair_market_prob: float   # de-vigged — margin removed
    implied_prob: float       # raw 1/odds (kept for display purposes)
    edge: float               # model_prob - fair_market_prob (correct)
    grade: str
    kelly_fraction: float
    stake: float
    ev: float
    roi: float
    is_value: bool


def calculate_margin(home_odds: float, draw_odds: float, away_odds: float) -> float:
    """Calculate bookmaker margin (overround) as a percentage."""
    return _overround([home_odds, draw_odds, away_odds])


def grade_bet(edge: float) -> str:
    """Grade bet quality by edge size."""
    if edge > 0.10:
        return "A+"
    elif edge > 0.07:
        return "A"
    elif edge > 0.05:
        return "B"
    elif edge > 0.03:
        return "C"
    elif edge > 0.02:
        return "D"
    else:
        return "F"


def kelly_stake(probability: float, odds: float, bankroll: float,
                fraction: float = 0.25, max_stake_pct: float = 0.05) -> tuple:
    """Calculate Kelly criterion stake."""
    net_edge = probability * odds - 1
    if net_edge <= 0:
        return 0, 0

    kelly_fraction = net_edge / (odds - 1)
    stake = bankroll * kelly_fraction * fraction

    # Cap at max stake
    stake = min(stake, bankroll * max_stake_pct)

    return stake, kelly_fraction


def calculate_ev(probability: float, odds: float, stake: float) -> tuple:
    """Calculate expected value and ROI."""
    win_amount = stake * (odds - 1)
    lose_amount = stake

    ev = (probability * win_amount) - ((1 - probability) * lose_amount)
    roi = ev / stake * 100 if stake > 0 else 0

    return ev, roi


def analyze_bet(model_prob: float, odds: float, bankroll: float,
                outcome: str = "unknown", kelly_fraction: float = 0.25,
                min_edge: float = 0.03,
                fair_market_prob: float = None) -> ValueBet:
    """
    Complete value bet analysis.

    Edge is calculated against the fair (de-vigged) market probability.
    If fair_market_prob is not provided, falls back to raw 1/odds (less accurate).
    """
    raw_implied = 1.0 / odds if odds > 0 else 0.0
    # Use proper de-vigged prob when available; raw as fallback for single-market calls
    fair_p = fair_market_prob if fair_market_prob is not None else raw_implied
    edge = _calc_edge(model_prob, fair_p)
    grade = grade_bet(edge)
    stake, kelly = kelly_stake(model_prob, odds, bankroll, kelly_fraction)
    ev, roi = calculate_ev(model_prob, odds, stake) if stake > 0 else (0, 0)
    is_value = edge >= min_edge

    return ValueBet(
        outcome=outcome,
        model_prob=model_prob,
        odds=odds,
        fair_market_prob=fair_p,
        implied_prob=raw_implied,
        edge=edge,
        grade=grade,
        kelly_fraction=kelly,
        stake=stake,
        ev=ev,
        roi=roi,
        is_value=is_value
    )


def analyze_match(home_prob: float, draw_prob: float, away_prob: float,
                  home_odds: float, draw_odds: float, away_odds: float,
                  bankroll: float = 1000, kelly_fraction: float = 0.25,
                  min_edge: float = 0.03) -> dict:
    """
    Analyze all 1X2 outcomes for a match.

    De-vigs the three odds together before calculating edge per outcome.
    This ensures the bookmaker margin is removed proportionally, not just
    halved by ignoring it.
    """
    margin = calculate_margin(home_odds, draw_odds, away_odds)

    # De-vig: get fair probabilities from the three outcomes together
    fair_probs = devig_proportional([home_odds, draw_odds, away_odds])
    fair_home = fair_probs[0] if fair_probs else None
    fair_draw = fair_probs[1] if fair_probs else None
    fair_away = fair_probs[2] if fair_probs else None

    analyses = {
        "home": analyze_bet(home_prob, home_odds, bankroll, "Home Win",
                            kelly_fraction, min_edge, fair_home),
        "draw": analyze_bet(draw_prob, draw_odds, bankroll, "Draw",
                            kelly_fraction, min_edge, fair_draw),
        "away": analyze_bet(away_prob, away_odds, bankroll, "Away Win",
                            kelly_fraction, min_edge, fair_away),
    }

    value_bets = [k for k, v in analyses.items() if v.is_value]
    best_value = max(analyses.items(), key=lambda x: x[1].edge)

    return {
        "margin": margin,
        "analyses": analyses,
        "value_bets": value_bets,
        "best_value": best_value[0] if best_value[1].is_value else None,
    }


# ============================================================================
# COMANDO DJANGO
# ============================================================================

class Command(BaseCommand):
    help = 'Obtiene cuotas de casas de apuestas para partidos próximos'

    def add_arguments(self, parser):
        parser.add_argument(
            '--days',
            type=int,
            default=7,
            help='Número de días hacia adelante'
        )
        parser.add_argument(
            '--competitions',
            type=str,
            default='PL,PD',
            help='Códigos de competiciones'
        )
        parser.add_argument(
            '--bankroll',
            type=float,
            default=1000,
            help='Bankroll para cálculo de stakes (default: 1000)'
        )
        parser.add_argument(
            '--kelly',
            type=float,
            default=0.25,
            help='Kelly fraction (default: 0.25 = quarter Kelly)'
        )
        parser.add_argument(
            '--min-edge',
            type=float,
            default=0.03,
            help='Minimum edge threshold for value (default: 0.03 = 3%)'
        )

    def format_table_header(self):
        """Formato de header para la tabla de análisis"""
        header = f"\n{'':2}{'PARTIDO':<40}{'MERCADO':<15}{'CUOTA':>7}{'MODEL':>7}{'IMPL':>7}{'EDGE':>7}{'GRADE':>7}{'STAKE':>10}{'EV':>10}{'ROI':>7}"
        separator = "=" * 125
        return f"{separator}\n{header}\n{separator}"

    def format_match_row(self, home_team, away_team, market, analysis, currency="euro"):
        """Formato de fila para cada mercado analizado - WINDOWS COMPATIBLE"""
        status = "[OK]" if analysis.is_value else "[--]"
        match_name = f"{home_team} vs {away_team}"

        # Show fair_market_prob (de-vigged) in the IMPL column, not raw 1/odds
        return (f"{status:5}{match_name:<40}{market:<15}"
                f"{analysis.odds:>7.2f}{analysis.model_prob*100:>6.1f}%"
                f"{analysis.fair_market_prob*100:>6.1f}%{analysis.edge*100:>6.1f}%"
                f"{analysis.grade:>7}{currency}{analysis.stake:>9.2f}"
                f"{currency}{analysis.ev:>9.2f}{analysis.roi:>6.1f}%")

    def handle(self, *args, **options):
        days = options['days']
        competitions = options['competitions'].split(',')
        bankroll = options['bankroll']
        kelly_fraction = options['kelly']
        min_edge = options['min_edge']

        # API Key de The Odds API
        api_key = os.getenv('API_KEY_ODDS')
        if not api_key:
            self.stdout.write(self.style.ERROR('ERROR: API_KEY_ODDS no configurada'))
            self.stdout.write('Configura la variable de entorno API_KEY_ODDS')
            return

        self.stdout.write("="*120)
        self.stdout.write(self.style.SUCCESS('ANÁLISIS DE VALUE BETS - CUOTAS vs MODELO'))
        self.stdout.write("="*120)
        self.stdout.write(f"Próximos {days} días | Bankroll: €{bankroll:.2f} | Kelly: {kelly_fraction:.2f} | Min Edge: {min_edge*100:.1f}%")
        self.stdout.write(f"Competiciones: {', '.join(competitions)}")

        # Mapeo de competiciones a sport keys de The Odds API
        SPORT_KEYS = {
            'PL': 'soccer_epl',
            'PD': 'soccer_spain_la_liga',
            'BL1': 'soccer_germany_bundesliga',
            'SA': 'soccer_italy_serie_a',
            'FL1': 'soccer_france_ligue_one',
            'CL': 'soccer_uefa_champs_league',
        }

        base_url = "https://api.the-odds-api.com/v4/sports"

        total_matches = 0
        total_value_bets = 0
        total_ev = 0

        for comp_code in competitions:
            if comp_code not in SPORT_KEYS:
                self.stdout.write(self.style.WARNING(f'\n{comp_code}: No soportada'))
                continue

            sport_key = SPORT_KEYS[comp_code]

            try:
                # Obtener odds de la API
                url = f"{base_url}/{sport_key}/odds"
                params = {
                    'apiKey': api_key,
                    'regions': 'eu,us',
                    'markets': 'h2h,totals',  # Only valid markets for soccer (btts may not be available)
                    'oddsFormat': 'decimal'
                }

                response = requests.get(url, params=params, timeout=30)

                # Handle API errors gracefully
                if response.status_code == 422:
                    self.stdout.write(self.style.WARNING(
                        f"{comp_code} [WARNING]: Invalid market parameters for this competition. "
                        f"Skipping... (API only supports h2h and totals markets for soccer)"
                    ))
                    continue

                response.raise_for_status()
                events = response.json()

                if not events:
                    self.stdout.write(f"\n{comp_code}: Sin partidos próximos")
                    continue

                # Mostrar header de tabla
                self.stdout.write(f"\n{comp_code} - {len(events)} partidos encontrados")
                self.stdout.write(self.format_table_header())

                # Analizar cada partido
                for event in events:
                    home_team_name = event.get('home_team')
                    away_team_name = event.get('away_team')

                    # Extraer todos los mercados disponibles
                    bookmakers = event.get('bookmakers', [])
                    if not bookmakers:
                        continue

                    markets = bookmakers[0].get('markets', [])

                    # Buscar predicción del modelo en la base de datos
                    try:
                        # Buscar partido por nombres de equipos
                        match = Match.objects.filter(
                            home_team__name__icontains=home_team_name.split()[-1],
                            away_team__name__icontains=away_team_name.split()[-1],
                            status='SCHEDULED',
                            utc_date__gte=timezone.now(),
                            utc_date__lte=timezone.now() + timedelta(days=days)
                        ).select_related('home_team', 'away_team').first()

                        if not match:
                            continue

                        # Buscar predicción
                        prediction = Prediction.objects.filter(match=match).first()

                        if not prediction:
                            continue

                        # 1. ANALIZAR MERCADO H2H (1X2)
                        h2h_market = next((m for m in markets if m['key'] == 'h2h'), None)
                        if h2h_market:
                            outcomes = h2h_market.get('outcomes', [])
                            if len(outcomes) >= 3:
                                odds_map = {o['name']: o['price'] for o in outcomes}
                                home_odds = odds_map.get(home_team_name)
                                away_odds = odds_map.get(away_team_name)

                                # Encontrar cuota de empate
                                draw_odds = None
                                for name, odds in odds_map.items():
                                    if name.lower() in ['draw', 'tie', 'empate']:
                                        draw_odds = odds
                                        break
                                if draw_odds is None and len(odds_map) == 3:
                                    draw_odds = [v for k, v in odds_map.items()
                                                if k not in [home_team_name, away_team_name]][0]

                                if all([home_odds, draw_odds, away_odds]):
                                    # analyze_match handles de-vig internally
                                    analysis = analyze_match(
                                        prediction.prob_home,
                                        prediction.prob_draw,
                                        prediction.prob_away,
                                        home_odds,
                                        draw_odds,
                                        away_odds,
                                        bankroll,
                                        kelly_fraction,
                                        min_edge
                                    )

                                    for market_name, market_key in [('Home Win', 'home'),
                                                                     ('Draw', 'draw'),
                                                                     ('Away Win', 'away')]:
                                        bet = analysis['analyses'][market_key]
                                        row = self.format_match_row(
                                            match.home_team.short_name,
                                            match.away_team.short_name,
                                            market_name,
                                            bet
                                        )

                                        if bet.is_value:
                                            self.stdout.write(self.style.SUCCESS(row))
                                            total_value_bets += 1
                                            total_ev += bet.ev
                                        else:
                                            self.stdout.write(row)

                        # 2. ANALIZAR MERCADO TOTALS (Over/Under 2.5)
                        totals_market = next((m for m in markets if m['key'] == 'totals'), None)
                        if totals_market and prediction.prob_over_25:
                            outcomes = totals_market.get('outcomes', [])
                            # Collect both sides for proper de-vig
                            over_odds = None
                            under_odds = None
                            for outcome in outcomes:
                                if outcome.get('point') == 2.5:
                                    if outcome['name'] == 'Over':
                                        over_odds = outcome['price']
                                    elif outcome['name'] == 'Under':
                                        under_odds = outcome['price']

                            if over_odds and under_odds:
                                # De-vig both sides together
                                fair_ou = devig_proportional([over_odds, under_odds])
                                fair_over = fair_ou[0] if fair_ou else None
                                fair_under = fair_ou[1] if fair_ou else None

                                bet_over = analyze_bet(
                                    prediction.prob_over_25,
                                    over_odds,
                                    bankroll,
                                    'Over 2.5',
                                    kelly_fraction,
                                    min_edge,
                                    fair_over
                                )
                                row = self.format_match_row(
                                    match.home_team.short_name,
                                    match.away_team.short_name,
                                    'Over 2.5',
                                    bet_over
                                )
                                if bet_over.is_value:
                                    self.stdout.write(self.style.SUCCESS(row))
                                    total_value_bets += 1
                                    total_ev += bet_over.ev
                                else:
                                    self.stdout.write(row)

                                bet_under = analyze_bet(
                                    1 - prediction.prob_over_25,
                                    under_odds,
                                    bankroll,
                                    'Under 2.5',
                                    kelly_fraction,
                                    min_edge,
                                    fair_under
                                )
                                row = self.format_match_row(
                                    match.home_team.short_name,
                                    match.away_team.short_name,
                                    'Under 2.5',
                                    bet_under
                                )
                                if bet_under.is_value:
                                    self.stdout.write(self.style.SUCCESS(row))
                                    total_value_bets += 1
                                    total_ev += bet_under.ev
                                else:
                                    self.stdout.write(row)

                        # 3. ANALIZAR MERCADO BTTS (Both Teams To Score)
                        btts_market = next((m for m in markets if m['key'] == 'btts'), None)
                        if btts_market and prediction.prob_btts:
                            outcomes = btts_market.get('outcomes', [])
                            for outcome in outcomes:
                                if outcome['name'].lower() in ['yes', 'both teams to score']:
                                    btts_yes_odds = outcome['price']
                                    bet = analyze_bet(
                                        prediction.prob_btts,
                                        btts_yes_odds,
                                        bankroll,
                                        'BTTS Yes',
                                        kelly_fraction,
                                        min_edge
                                    )
                                    row = self.format_match_row(
                                        match.home_team.short_name,
                                        match.away_team.short_name,
                                        'BTTS Yes',
                                        bet
                                    )
                                    if bet.is_value:
                                        self.stdout.write(self.style.SUCCESS(row))
                                        total_value_bets += 1
                                        total_ev += bet.ev
                                    else:
                                        self.stdout.write(row)

                                elif outcome['name'].lower() in ['no', 'neither team to score']:
                                    btts_no_odds = outcome['price']
                                    bet = analyze_bet(
                                        1 - prediction.prob_btts,
                                        btts_no_odds,
                                        bankroll,
                                        'BTTS No',
                                        kelly_fraction,
                                        min_edge
                                    )
                                    row = self.format_match_row(
                                        match.home_team.short_name,
                                        match.away_team.short_name,
                                        'BTTS No',
                                        bet
                                    )
                                    if bet.is_value:
                                        self.stdout.write(self.style.SUCCESS(row))
                                        total_value_bets += 1
                                        total_ev += bet.ev
                                    else:
                                        self.stdout.write(row)

                        # 4. ANALIZAR MERCADO CORNERS (si disponibles en predicción)
                        # Nota: The Odds API no suele tener corners, pero si los tuviera:
                        if prediction.prob_over_105_corners:
                            # Buscar mercado de corners en la API si existe
                            corners_market = next((m for m in markets if 'corner' in m['key'].lower()), None)
                            if corners_market:
                                # Procesar si existe
                                pass

                        total_matches += 1

                    except Exception as e:
                        self.stdout.write(f"  Error analizando {home_team_name} vs {away_team_name}: {e}")
                        import traceback
                        traceback.print_exc()
                        continue

                # Mostrar uso de API
                remaining = response.headers.get('x-requests-remaining')
                if remaining:
                    self.stdout.write(f"\n  API Requests restantes: {remaining}")

            except Exception as e:
                self.stdout.write(self.style.ERROR(f"\n{comp_code} [ERROR]: {e}"))

        # Resumen final
        self.stdout.write("\n" + "="*120)
        self.stdout.write(self.style.SUCCESS(f'RESUMEN: {total_matches} partidos analizados | {total_value_bets} value bets encontradas | EV Total: €{total_ev:.2f}'))
        self.stdout.write("="*120)
