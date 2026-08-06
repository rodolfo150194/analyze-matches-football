"""
Projection layer for `forecast-accuracy-tracking` (change A): turns a
`Match` (plus its frozen odds/ensemble rows) into the exact
`ForecastProbability` rows a snapshot will persist, per engine.

Design rules honored:
  - Design D2 hard decoupling (same rule as `gaussian_params.py`): this
    module must NEVER import `ml/predictor.py`, `ml/ensemble.py`, or
    `ml/model_store.py`. Reading `Prediction`/`MatchOddsApiFootball` by ORM
    is fine -- the promoted-pickle path is not reachable from here.
  - Anti-drift (change A spec): `gaussian_rows(match)` must produce the
    SAME probabilities as `GaussianPredictionViewSet._build_row` for the
    same match, because a score that measures something other than what
    the API serves is not measuring the served predictions. The test
    suite asserts this equivalence against the view's fixed default lines.
  - The line sets are FIXED (spec `SNAPSHOT_LINES`) -- unlike the API view,
    which appends an optional `*_line` param, the snapshot freezes the
    defaults so a score across snapshots is comparable over time.

Row shape: `{'market_key', 'line', 'selection', 'probability'}` -- exactly
the fields `ForecastProbability` persists. `line` is None for 1x2/btts.
"""

from __future__ import annotations

from typing import List

from predictions.ml import gaussian_markets, gaussian_params
from predictions.ml.odds_utils import devig_proportional
from predictions.models import Match, MatchOddsApiFootball, Prediction

# Fixed line sets per market (spec's SNAPSHOT_LINES). Handicap only the
# middle lines (spec cut): `handicap_probabilities` emits no push key and an
# integer-goal draw at a whole line would punish the model for something it
# never claimed (design: lines ±0.5/±1.5 only).
SNAPSHOT_LINES = {
    'over_under_goals': (1.5, 2.5, 3.5),
    'over_under_corners': (8.5, 9.5, 10.5),
    'over_under_shots': (22.5, 24.5),
    'over_under_cards': (2.5, 3.5, 4.5),
    'handicap': (-1.5, -0.5, 0.5, 1.5),
}

# Must mirror `GaussianPredictionViewSet.DEFAULT_*` so the anti-drift test
# can compare like-for-like (the view has no `match`-level line list, so we
# keep the canonical lists here and the view's defaults are asserted equal
# in the test).
VIEW_DEFAULT_HANDICAP_LINES = (-1.5, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5)
VIEW_DEFAULT_GOALS_LINES = (1.5, 2.5, 3.5)
VIEW_DEFAULT_CORNERS_LINES = (8.5, 9.5, 10.5)
VIEW_DEFAULT_SHOTS_LINES = (22.5, 24.5)


def _over_under(market_key: str, line: float, mu: float, sigma: float) -> List[dict]:
    over = gaussian_markets.over_probability(line, mu, sigma)
    return [
        {'market_key': market_key, 'line': line, 'selection': 'over', 'probability': over},
        {'market_key': market_key, 'line': line, 'selection': 'under', 'probability': 1.0 - over},
    ]


def gaussian_rows(match: Match) -> List[dict]:
    """The 35 frozen gaussian rows for `match` (29 original + 6 from the
    `over_under_cards` lines added by market-coverage-parity D).

    Reuses `gaussian_params.params_for_match` + `gaussian_markets.*` -- the
    exact same assembly the API view serves, so the anti-drift test holds.
    """
    params = gaussian_params.params_for_match(match)
    goal_diff = params['goal_diff']
    goal_total = params['goal_total']
    corners = params['corners_total']
    shots = params['shots_total']
    cards = params['cards_total']

    rows: List[dict] = []

    three_way = gaussian_markets.three_way_probabilities(
        goal_diff['mu'], goal_diff['sigma'],
    )
    for selection in ('home', 'draw', 'away'):
        rows.append({
            'market_key': '1x2', 'line': None,
            'selection': selection, 'probability': three_way[selection],
        })

    for line in SNAPSHOT_LINES['over_under_goals']:
        rows.extend(_over_under('over_under_goals', line, goal_total['mu'], goal_total['sigma']))
    for line in SNAPSHOT_LINES['over_under_corners']:
        rows.extend(_over_under('over_under_corners', line, corners['mu'], corners['sigma']))
    for line in SNAPSHOT_LINES['over_under_shots']:
        rows.extend(_over_under('over_under_shots', line, shots['mu'], shots['sigma']))
    for line in SNAPSHOT_LINES['over_under_cards']:
        rows.extend(_over_under('over_under_cards', line, cards['mu'], cards['sigma']))

    btts_prob = gaussian_markets.btts_probability(
        goal_total['mu'], goal_diff['mu'],
        goal_total['sigma'], goal_diff['sigma'], goal_diff['rho'],
    )
    rows.append({'market_key': 'btts', 'line': None, 'selection': 'yes', 'probability': btts_prob})
    rows.append({'market_key': 'btts', 'line': None, 'selection': 'no', 'probability': 1.0 - btts_prob})

    for line in SNAPSHOT_LINES['handicap']:
        handicap = gaussian_markets.handicap_probabilities(
            line, goal_diff['mu'], goal_diff['sigma'],
        )
        rows.append({'market_key': 'handicap', 'line': line, 'selection': 'home', 'probability': handicap['home']})
        rows.append({'market_key': 'handicap', 'line': line, 'selection': 'away', 'probability': handicap['away']})

    return rows


def ensemble_rows(prediction: Prediction) -> List[dict]:
    """The 11 frozen ensemble rows copied from a `Prediction` row.

    Values are COPIED (not FK'd): `Prediction` is not immutable
    (`generate_historical_predictions --overwrite` rewrites rows for
    FINISHED matches), so a FK would be contamination by construction --
    the snapshot must freeze the value, not a pointer to a mutable row.
    """
    rows: List[dict] = []
    for selection, prob in (
        ('home', prediction.prob_home),
        ('draw', prediction.prob_draw),
        ('away', prediction.prob_away),
    ):
        rows.append({'market_key': '1x2', 'line': None, 'selection': selection, 'probability': prob})

    if prediction.prob_over_25 is not None:
        rows.append({'market_key': 'over_under_goals', 'line': 2.5, 'selection': 'over', 'probability': prediction.prob_over_25})
        rows.append({'market_key': 'over_under_goals', 'line': 2.5, 'selection': 'under', 'probability': 1.0 - prediction.prob_over_25})

    if prediction.prob_btts is not None:
        rows.append({'market_key': 'btts', 'line': None, 'selection': 'yes', 'probability': prediction.prob_btts})
        rows.append({'market_key': 'btts', 'line': None, 'selection': 'no', 'probability': 1.0 - prediction.prob_btts})

    for line, field in ((9.5, 'prob_over_95_corners'), (10.5, 'prob_over_105_corners')):
        value = getattr(prediction, field)
        if value is not None:
            rows.append({'market_key': 'over_under_corners', 'line': line, 'selection': 'over', 'probability': value})
            rows.append({'market_key': 'over_under_corners', 'line': line, 'selection': 'under', 'probability': 1.0 - value})

    return rows


def _pick_1x2_odds(odds: MatchOddsApiFootball):
    """Preference order: Pinnacle then Bet365 (same as the model's
    `fair_probs_1x2` property) -- returns `(home, draw, away)` or None."""
    for triple in (
        (odds.pinnacle_home, odds.pinnacle_draw, odds.pinnacle_away),
        (odds.b365_home, odds.b365_draw, odds.b365_away),
    ):
        if all(o is not None and o > 1.0 for o in triple):
            return triple
    return None


def market_rows(odds: MatchOddsApiFootball) -> List[dict]:
    """The 7 frozen market rows: de-vigged odds as a synthetic engine.

    This is the mandatory baseline of change A -- without a frozen market
    probability, a Brier of 0.21 means nothing (no benchmark to beat).
    De-vig is proportional by default (same as `fair_probs_1x2`); a later
    change (market-coverage-parity D) can swap in `devig_shin`.
    """
    rows: List[dict] = []

    fair_1x2 = _pick_1x2_odds(odds)
    if fair_1x2 is not None:
        home, draw, away = devig_proportional(list(fair_1x2))
        rows.append({'market_key': '1x2', 'line': None, 'selection': 'home', 'probability': home})
        rows.append({'market_key': '1x2', 'line': None, 'selection': 'draw', 'probability': draw})
        rows.append({'market_key': '1x2', 'line': None, 'selection': 'away', 'probability': away})

    for book in ('pinnacle', 'b365'):
        over = getattr(odds, f'{book}_over25')
        under = getattr(odds, f'{book}_under25')
        if over is not None and under is not None and over > 1.0 and under > 1.0:
            fair_over, fair_under = devig_proportional([over, under])
            rows.append({'market_key': 'over_under_goals', 'line': 2.5, 'selection': 'over', 'probability': fair_over})
            rows.append({'market_key': 'over_under_goals', 'line': 2.5, 'selection': 'under', 'probability': fair_under})
            break  # one book is enough for the snapshot

    return rows
