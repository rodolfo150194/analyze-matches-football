"""
Domain logic for value-bet detection: grading, quarter-Kelly stake sizing,
expected value, and risk flags for 1X2 + Over/Under 2.5 markets.

`value_bets_for_matches` consumes already-fetched `Match` objects (each
expected to have a `.predictions` related manager and an `.odds_apifootball`
reverse relation) -- no ORM queries beyond reading those relations, mirroring
`api/services.compute_trends_for_matches(matches)`.

Grade thresholds mirror `Bet.bet_grade`; that property delegates to
`grade_for_edge` here instead of duplicating the table (one definition, not
two -- design decision #3).

Stake sizing is FLAT quarter-Kelly (`fraction=0.25`) capped at 5% of
bankroll -- spec's explicit resolution, NOT a per-grade fraction/max-stake
table.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Dict, List, Optional, Tuple

from django.utils import timezone

from predictions.ml import odds_utils

# ---------------------------------------------------------------------------
# Grade thresholds
# ---------------------------------------------------------------------------

GRADE_TABLE: Tuple[Tuple[float, str], ...] = (
    (0.10, 'A+'),
    (0.07, 'A'),
    (0.05, 'B'),
    (0.03, 'C'),
    (0.02, 'D'),
)

# ---------------------------------------------------------------------------
# Sizing / thresholds constants
# ---------------------------------------------------------------------------

QUARTER_KELLY_FRACTION = 0.25
MAX_STAKE_PCT = 5.0
MIN_ODDS = 1.50
STALE_ODDS_HOURS = 24
HIGH_OVERROUND_PCT = 6.0
LONG_SHOT_ODDS = 5.0

MARKETS = {
    '1x2': ('home', 'draw', 'away'),
    'over_under_25': ('over', 'under'),
}

_SELECTION_FIELDS_1X2 = {
    'home': ('pinnacle_home', 'b365_home'),
    'draw': ('pinnacle_draw', 'b365_draw'),
    'away': ('pinnacle_away', 'b365_away'),
}
_SELECTION_FIELDS_OU25 = {
    'over': ('pinnacle_over25', 'b365_over25'),
    'under': ('pinnacle_under25', 'b365_under25'),
}

_MARKET_SELECTION_FIELDS = {
    '1x2': _SELECTION_FIELDS_1X2,
    'over_under_25': _SELECTION_FIELDS_OU25,
}


def grade_for_edge(edge_value: Optional[float]) -> str:
    """Grade a betting edge A+ to F, mirroring `Bet.bet_grade`'s thresholds."""
    if edge_value is None:
        return 'N/A'
    for threshold, grade in GRADE_TABLE:
        if edge_value > threshold:
            return grade
    return 'F'


def kelly_stake_pct(
    model_prob: float,
    odds: float,
    *,
    fraction: float = QUARTER_KELLY_FRACTION,
    cap_pct: float = MAX_STAKE_PCT,
) -> float:
    """
    Flat quarter-Kelly stake as % of bankroll, capped at `cap_pct`.

    Full Kelly: f = (b*p - q) / b, where b = odds - 1, q = 1 - p.
    Returns 0.0 when odds are invalid (<=1.0) or full Kelly is non-positive.
    """
    if odds <= 1.0:
        return 0.0
    b = odds - 1.0
    full_kelly = (b * model_prob - (1.0 - model_prob)) / b
    if full_kelly <= 0.0:
        return 0.0
    return min(full_kelly * fraction * 100.0, cap_pct)


def ev_per_unit(model_prob: float, odds: float) -> float:
    """Expected value per 1 unit staked: p*(odds-1) - (1-p)."""
    return model_prob * (odds - 1.0) - (1.0 - model_prob)


def risk_flags(
    *,
    fetched_at,
    odds: float,
    is_single_bookmaker: bool,
    overround_pct: float,
    now=None,
) -> List[str]:
    """
    Risk flags for a value-bet row.

    `stale_odds` FLAGS the row -- it does NOT exclude it. Per spec's
    explicit resolution (Scenario "Stale odds flagged, not hidden"), a
    >24h-old snapshot still appears with this flag. This intentionally
    deviates from design/tasks wording of "stale exclusion" -- see PR1
    apply-progress for the reconciliation note.
    """
    now = now or timezone.now()
    flags: List[str] = []
    if now - fetched_at > timedelta(hours=STALE_ODDS_HOURS):
        flags.append('stale_odds')
    if is_single_bookmaker:
        flags.append('single_bookmaker')
    if overround_pct > HIGH_OVERROUND_PCT:
        flags.append('high_overround')
    if odds > LONG_SHOT_ODDS:
        flags.append('long_shot')
    flags.append('unvalidated_model')
    return flags


def _pick_book(*candidates: Tuple[str, Tuple[Optional[float], ...]]):
    """First (book_name, odds_tuple) where every odds value is present."""
    for book_name, odds_tuple in candidates:
        if all(o for o in odds_tuple):
            return book_name, odds_tuple
    return None, None


def _market_1x2(odds_row):
    """Fair probs via the model's own de-vig property (design decision #4);
    overround recomputed from whichever book the property preferred."""
    fair = odds_row.fair_probs_1x2
    if fair is None:
        return None, 0.0
    _, book_odds = _pick_book(
        ('pinnacle', (odds_row.pinnacle_home, odds_row.pinnacle_draw, odds_row.pinnacle_away)),
        ('b365', (odds_row.b365_home, odds_row.b365_draw, odds_row.b365_away)),
    )
    overround_pct = odds_utils.overround(list(book_odds)) if book_odds else 0.0
    return fair, overround_pct


def _market_over_under_25(odds_row):
    """Fair probs computed fresh here (design decision #5 -- accepted
    asymmetry vs. reusing a model property, since none exists for O/U)."""
    _, book_odds = _pick_book(
        ('pinnacle', (odds_row.pinnacle_over25, odds_row.pinnacle_under25)),
        ('b365', (odds_row.b365_over25, odds_row.b365_under25)),
    )
    if book_odds is None:
        return None, 0.0
    over_p, under_p = odds_utils.devig_proportional(list(book_odds))
    return {'over': over_p, 'under': under_p}, odds_utils.overround(list(book_odds))


_MARKET_RESOLVERS = {
    '1x2': _market_1x2,
    'over_under_25': _market_over_under_25,
}


def _best_price(pinnacle_val: Optional[float], b365_val: Optional[float]):
    """Best (highest) price across books for one selection -- line shopping,
    independent of which book was used to de-vig the fair probability."""
    price = odds_utils.best_odds([pinnacle_val, b365_val])
    is_single = not (
        pinnacle_val is not None and pinnacle_val > 1.0
        and b365_val is not None and b365_val > 1.0
    )
    bookmaker = None
    if price is not None:
        bookmaker = 'pinnacle' if pinnacle_val == price else 'b365'
    return price, bookmaker, is_single


def value_bets_for_matches(matches, *, min_edge: float = 0.03, now=None) -> List[dict]:
    """
    Compute ranked value bets (1X2 + Over/Under 2.5) for `matches`, sorted
    by edge descending.

    Silently skips fixtures missing a `Prediction` or `MatchOddsApiFootball`
    row, and skips a market when its model probability is missing (e.g.
    `prob_over_25 is None`) or neither book has a complete line for it.
    Skips individual selections below `min_edge` or priced under `MIN_ODDS`.
    """
    now = now or timezone.now()
    rows: List[dict] = []

    for match in matches:
        prediction = match.predictions.order_by('-created_at').first()
        if prediction is None:
            continue
        odds_row = getattr(match, 'odds_apifootball', None)
        if odds_row is None:
            continue

        market_model_probs: Dict[str, Dict[str, float]] = {
            '1x2': {
                'home': prediction.prob_home,
                'draw': prediction.prob_draw,
                'away': prediction.prob_away,
            },
        }
        if prediction.prob_over_25 is not None:
            market_model_probs['over_under_25'] = {
                'over': prediction.prob_over_25,
                'under': 1.0 - prediction.prob_over_25,
            }

        selection_labels = {
            'home': match.home_team.name,
            'draw': 'Draw',
            'away': match.away_team.name,
            'over': 'Over 2.5',
            'under': 'Under 2.5',
        }

        for market, model_probs in market_model_probs.items():
            fair_probs, overround_pct = _MARKET_RESOLVERS[market](odds_row)
            if fair_probs is None:
                continue

            fields = _MARKET_SELECTION_FIELDS[market]
            for selection, model_prob in model_probs.items():
                fair_prob = fair_probs[selection]
                edge_value = odds_utils.edge(model_prob, fair_prob)
                if edge_value < min_edge:
                    continue

                pinnacle_field, b365_field = fields[selection]
                price, bookmaker, is_single = _best_price(
                    getattr(odds_row, pinnacle_field), getattr(odds_row, b365_field)
                )
                if price is None or price < MIN_ODDS:
                    continue

                rows.append({
                    'match': match,
                    'market': market,
                    'selection': selection,
                    'selection_label': selection_labels[selection],
                    'model_prob': model_prob,
                    'fair_prob': fair_prob,
                    'edge': edge_value,
                    'odds': price,
                    'bookmaker': bookmaker,
                    'grade': grade_for_edge(edge_value),
                    'kelly_fraction': QUARTER_KELLY_FRACTION,
                    'stake_pct': kelly_stake_pct(model_prob, price),
                    'ev_per_unit': ev_per_unit(model_prob, price),
                    'overround_pct': overround_pct,
                    'odds_fetched_at': odds_row.fetched_at,
                    'risk_flags': risk_flags(
                        fetched_at=odds_row.fetched_at,
                        odds=price,
                        is_single_bookmaker=is_single,
                        overround_pct=overround_pct,
                        now=now,
                    ),
                })

    rows.sort(key=lambda r: r['edge'], reverse=True)
    return rows
