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
from typing import List, Optional, Tuple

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

# Corners-only constants (sdd/value-bets-corners-shots, design D5/D6).
# The line is DATA, not a constant like goals O/U 2.5 -- these bound how
# far a bookmaker's offered line may be approximated to a model line, and
# raise the min-edge bar for the extra noise that approximation adds.
CORNERS_MAX_LINE_DISTANCE = 1.0
CORNERS_MODEL_LINES = {9.5: 'prob_over_95_corners', 10.5: 'prob_over_105_corners'}
MARKET_MIN_EDGE_FLOOR = {'corners': 0.05}

# De-vig method selector (market-coverage-parity D): Shin (1993) is more
# accurate than proportional when one outcome is heavily favoured (odds
# books inflate long-shot margins), but proportional stays the DEFAULT to
# keep existing behavior/backtests stable -- the evaluation runs both and
# compares (the `devig` value is recorded on every row).
DEVIG_METHODS = ('proportional', 'shin')

MARKETS = {
    '1x2': ('home', 'draw', 'away'),
    'over_under_25': ('over', 'under'),
    'corners': ('over', 'under'),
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
_SELECTION_FIELDS_CORNERS = {
    'over': ('pinnacle_corners_over', 'b365_corners_over'),
    'under': ('pinnacle_corners_under', 'b365_corners_under'),
}

_MARKET_SELECTION_FIELDS = {
    '1x2': _SELECTION_FIELDS_1X2,
    'over_under_25': _SELECTION_FIELDS_OU25,
    'corners': _SELECTION_FIELDS_CORNERS,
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
    line_approximated: bool = False,
) -> List[str]:
    """
    Risk flags for a value-bet row.

    `stale_odds` FLAGS the row -- it does NOT exclude it. Per spec's
    explicit resolution (Scenario "Stale odds flagged, not hidden"), a
    >24h-old snapshot still appears with this flag. This intentionally
    deviates from design/tasks wording of "stale exclusion" -- see PR1
    apply-progress for the reconciliation note.

    `line_approximated` (corners only, design D5): True whenever the
    bookmaker's actual line differs from the model line used to grade it.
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
    if line_approximated:
        flags.append('line_approximated')
    flags.append('unvalidated_model')
    return flags


def _pick_book(*candidates: Tuple[str, Tuple[Optional[float], ...]]):
    """First (book_name, odds_tuple) where every odds value is present."""
    for book_name, odds_tuple in candidates:
        if all(o for o in odds_tuple):
            return book_name, odds_tuple
    return None, None


def _market_1x2(odds_row, devig_fn):
    """Fair probs for 1X2.

    Default (`devig_fn is None`): the model's own de-vig property (design
    decision #4), which prefers closing Pinnacle odds. With an explicit
    `devig_fn` (e.g. `devig_shin`) the fair probs are recomputed from the
    picked pre-match book so the method under evaluation is what's graded.
    Overround always comes from whichever book the probs came from.
    """
    meta = {'line': None, 'model_line': None, 'allowed_selections': MARKETS['1x2']}
    if devig_fn is None:
        fair = odds_row.fair_probs_1x2
        if fair is None:
            return None, 0.0, meta
        _, book_odds = _pick_book(
            ('pinnacle', (odds_row.pinnacle_home, odds_row.pinnacle_draw, odds_row.pinnacle_away)),
            ('b365', (odds_row.b365_home, odds_row.b365_draw, odds_row.b365_away)),
        )
        overround_pct = odds_utils.overround(list(book_odds)) if book_odds else 0.0
        return fair, overround_pct, meta

    _, book_odds = _pick_book(
        ('pinnacle', (odds_row.pinnacle_home, odds_row.pinnacle_draw, odds_row.pinnacle_away)),
        ('b365', (odds_row.b365_home, odds_row.b365_draw, odds_row.b365_away)),
    )
    if book_odds is None:
        return None, 0.0, meta
    fair = devig_fn(list(book_odds))
    if not fair:
        return None, 0.0, meta
    return (
        {'home': fair[0], 'draw': fair[1], 'away': fair[2]},
        odds_utils.overround(list(book_odds)),
        meta,
    )


def _market_over_under_25(odds_row, devig_fn):
    """Fair probs computed fresh here (design decision #5 -- accepted
    asymmetry vs. reusing a model property, since none exists for O/U)."""
    meta = {'line': None, 'model_line': None, 'allowed_selections': MARKETS['over_under_25']}
    _, book_odds = _pick_book(
        ('pinnacle', (odds_row.pinnacle_over25, odds_row.pinnacle_under25)),
        ('b365', (odds_row.b365_over25, odds_row.b365_under25)),
    )
    if book_odds is None:
        return None, 0.0, meta
    devig_fn = devig_fn or odds_utils.devig_proportional
    over_p, under_p = devig_fn(list(book_odds))
    return {'over': over_p, 'under': under_p}, odds_utils.overround(list(book_odds)), meta


def _market_corners(odds_row, devig_fn):
    """Both-book gate (design D4) + bounded nearest-line approximation with
    a conservative side guard (design D5): approximation error must always
    work AGAINST emitting a bet, never manufacture a false-positive edge.

    Fair prob is the arithmetic mean of each book's independently
    de-vigged 'over' probability (D4); overround is the max of the two
    books (conservative `high_overround` flagging).
    """
    empty_meta = {'line': None, 'model_line': None, 'allowed_selections': ()}
    corners_line = odds_row.corners_line
    if corners_line is None:
        return None, 0.0, empty_meta

    b365_odds = (odds_row.b365_corners_over, odds_row.b365_corners_under)
    pinnacle_odds = (odds_row.pinnacle_corners_over, odds_row.pinnacle_corners_under)
    if not all(o is not None and o > 1.0 for o in b365_odds):
        return None, 0.0, empty_meta
    if not all(o is not None and o > 1.0 for o in pinnacle_odds):
        return None, 0.0, empty_meta

    devig_fn = devig_fn or odds_utils.devig_proportional
    b365_fair = devig_fn(list(b365_odds))
    pinnacle_fair = devig_fn(list(pinnacle_odds))
    if not b365_fair or not pinnacle_fair:
        return None, 0.0, empty_meta

    fair_over = (b365_fair[0] + pinnacle_fair[0]) / 2.0
    fair_probs = {'over': fair_over, 'under': 1.0 - fair_over}
    overround_pct = max(
        odds_utils.overround(list(b365_odds)),
        odds_utils.overround(list(pinnacle_odds)),
    )

    # Nearest model line, tie-broken toward the lower line (9.5) -- mirrors
    # the parser's own tie-break (design D2).
    model_line = min(CORNERS_MODEL_LINES, key=lambda line: (abs(corners_line - line), line))
    if abs(corners_line - model_line) > CORNERS_MAX_LINE_DISTANCE:
        return None, 0.0, empty_meta

    if corners_line == model_line:
        allowed_selections = ('over', 'under')
    elif model_line > corners_line:
        allowed_selections = ('over',)
    else:
        allowed_selections = ('under',)

    meta = {'line': corners_line, 'model_line': model_line, 'allowed_selections': allowed_selections}
    return fair_probs, overround_pct, meta


_MARKET_RESOLVERS = {
    '1x2': _market_1x2,
    'over_under_25': _market_over_under_25,
    'corners': _market_corners,
}

_DEVIG_FNS = {
    'proportional': None,  # None -> legacy behavior (model property for 1X2)
    'shin': odds_utils.devig_shin,
}


def _model_probs_1x2(prediction, meta):
    return {
        'home': prediction.prob_home,
        'draw': prediction.prob_draw,
        'away': prediction.prob_away,
    }


def _model_probs_over_under_25(prediction, meta):
    if prediction.prob_over_25 is None:
        return None
    return {'over': prediction.prob_over_25, 'under': 1.0 - prediction.prob_over_25}


def _model_probs_corners(prediction, meta):
    """Picks `prob_over_95_corners` vs `prob_over_105_corners` AFTER the
    line is known (design D8) -- the pre-built dict the other markets use
    can't express this, since it depends on the odds row."""
    model_line = meta.get('model_line')
    field_name = CORNERS_MODEL_LINES.get(model_line)
    if field_name is None:
        return None
    prob_over = getattr(prediction, field_name, None)
    if prob_over is None:
        return None
    return {'over': prob_over, 'under': 1.0 - prob_over}


_MARKET_MODEL_PROBS = {
    '1x2': _model_probs_1x2,
    'over_under_25': _model_probs_over_under_25,
    'corners': _model_probs_corners,
}


def _selection_label(market, selection, match, meta):
    if market == '1x2':
        return {'home': match.home_team.name, 'draw': 'Draw', 'away': match.away_team.name}[selection]
    if market == 'over_under_25':
        return 'Over 2.5' if selection == 'over' else 'Under 2.5'
    if market == 'corners':
        return f"{selection.capitalize()} {meta.get('line')}"
    return selection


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


def value_bets_for_matches(matches, *, min_edge: float = 0.03, devig: str = 'proportional', now=None) -> List[dict]:
    """
    Compute ranked value bets (1X2 + Over/Under 2.5 + Corners Over/Under)
    for `matches`, sorted by edge descending.

    `devig` selects the fair-probability method (`DEVIG_METHODS`); every
    emitted row records which method produced its `fair_prob` so the two
    can be evaluated against each other (market-coverage-parity D).

    Silently skips fixtures missing a `Prediction` or `MatchOddsApiFootball`
    row, and skips a market when its model probability is missing (e.g.
    `prob_over_25 is None`) or neither book has a complete line for it.
    Skips individual selections below `min_edge` (or the market's own
    `MARKET_MIN_EDGE_FLOOR`, whichever is higher -- design D6) or priced
    under `MIN_ODDS`.
    """
    now = now or timezone.now()
    if devig not in _DEVIG_FNS:
        raise ValueError(f"devig must be one of {DEVIG_METHODS}, got {devig!r}")
    devig_fn = _DEVIG_FNS[devig]
    rows: List[dict] = []

    for match in matches:
        prediction = match.predictions.order_by('-created_at').first()
        if prediction is None:
            continue
        odds_row = getattr(match, 'odds_apifootball', None)
        if odds_row is None:
            continue

        for market in MARKETS:
            fair_probs, overround_pct, meta = _MARKET_RESOLVERS[market](odds_row, devig_fn)
            if fair_probs is None:
                continue

            model_probs = _MARKET_MODEL_PROBS[market](prediction, meta)
            if model_probs is None:
                continue

            fields = _MARKET_SELECTION_FIELDS[market]
            allowed_selections = meta.get('allowed_selections') or MARKETS[market]
            effective_min_edge = max(min_edge, MARKET_MIN_EDGE_FLOOR.get(market, 0.0))
            line_approximated = meta.get('line') is not None and meta.get('line') != meta.get('model_line')

            for selection in allowed_selections:
                model_prob = model_probs.get(selection)
                if model_prob is None:
                    continue

                fair_prob = fair_probs[selection]
                edge_value = odds_utils.edge(model_prob, fair_prob)
                if edge_value < effective_min_edge:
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
                    'selection_label': _selection_label(market, selection, match, meta),
                    'model_prob': model_prob,
                    'fair_prob': fair_prob,
                    'edge': edge_value,
                    'odds': price,
                    'bookmaker': bookmaker,
                    'devig': devig,
                    'grade': grade_for_edge(edge_value),
                    'kelly_fraction': QUARTER_KELLY_FRACTION,
                    'stake_pct': kelly_stake_pct(model_prob, price),
                    'ev_per_unit': ev_per_unit(model_prob, price),
                    'overround_pct': overround_pct,
                    'odds_fetched_at': odds_row.fetched_at,
                    'line': meta.get('line'),
                    'model_line': meta.get('model_line'),
                    'risk_flags': risk_flags(
                        fetched_at=odds_row.fetched_at,
                        odds=price,
                        is_single_bookmaker=is_single,
                        overround_pct=overround_pct,
                        now=now,
                        line_approximated=line_approximated,
                    ),
                })

    rows.sort(key=lambda r: r['edge'], reverse=True)
    return rows
