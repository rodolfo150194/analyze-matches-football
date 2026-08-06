"""
Pure scoring math for `forecast-accuracy-tracking` (change A): outcome
resolution and Brier/log-loss/accuracy aggregation over frozen forecast
probabilities.

Zero Django imports here (mirrors `ml/odds_utils.py` -- the risky part is
the math, and it must be testable with zero DB). The `_EPS` clipping
constant reuses the exact value from `calibrate_market_params.py:43` so
the two scorers agree on how to bound log-loss probabilities -- never
redefine it.

The scorer resolves `ForecastProbability.outcome` (0|1|None) from match
facts. `None` means "void" -- the row is unresolvable (no result, or the
market needs a stat the match lacks) and is excluded from every aggregate.
`probability` is NEVER touched by this module (spec: immutable -- the
scorer works from it, the aggregators never write it back).
"""

from __future__ import annotations

import math
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

_EPS = 1e-9  # must stay in sync with calibrate_market_params._EPS


# ---------------------------------------------------------------------------
# Outcome resolution
# ---------------------------------------------------------------------------

def resolve_outcome(
    market_key: str,
    selection: str,
    line: Optional[float],
    facts: Dict,
) -> Optional[int]:
    """Resolve a single selection's outcome (1=hit, 0=miss, None=void) from
    match `facts`.

    `facts` must contain the fields the market needs:
      - `1x2`:            `result` ('H'|'D'|'A'); selections home|draw|away
      - `btts`:           `both_teams_scored` (bool); selections yes|no
      - `over_under_goals|over_under_corners|over_under_shots`:
                          `total_goals`|`total_corners`|`total_shots`;
                          selections over|under; `line` required
      - `handicap`:       `goal_diff` (home - away); selections home|away;
                          `line` required (home covers when diff > line)

    Returns `None` (void) when `facts` lacks a required field -- e.g. a
    match with no result, or an over/under market whose stat wasn't
    recorded. A selection that cannot be hit (e.g. `under` with no line)
    also resolves to `None`, never 0 -- a wrong resolution would punish the
    model for something it never claimed.
    """
    if market_key == '1x2':
        result = facts.get('result')
        if result not in ('H', 'D', 'A'):
            return None
        return 1 if selection == {'H': 'home', 'D': 'draw', 'A': 'away'}[result] else 0

    if market_key == 'btts':
        btts = facts.get('both_teams_scored')
        if btts is None:
            return None
        return 1 if (btts if selection == 'yes' else not btts) else 0

    if market_key in ('over_under_goals', 'over_under_corners', 'over_under_shots'):
        total_key = {
            'over_under_goals': 'total_goals',
            'over_under_corners': 'total_corners',
            'over_under_shots': 'total_shots',
        }[market_key]
        total = facts.get(total_key)
        if total is None or line is None:
            return None
        over = total > line
        return 1 if (over if selection == 'over' else not over) else 0

    if market_key == 'handicap':
        diff = facts.get('goal_diff')
        if diff is None or line is None:
            return None
        home_covers = diff > line
        return 1 if (home_covers if selection == 'home' else not home_covers) else 0

    return None


# ---------------------------------------------------------------------------
# Aggregates over (probability, outcome) pairs
# ---------------------------------------------------------------------------

def _valid_pairs(pairs: Sequence[Tuple[float, Optional[int]]]):
    """Yield `(p, outcome)` for pairs with a resolved outcome (0/1)."""
    for p, outcome in pairs:
        if outcome in (0, 1):
            yield p, outcome


def brier(pairs: Sequence[Tuple[float, Optional[int]]]) -> Optional[float]:
    """Mean squared error `(p - outcome)^2` over resolved pairs; `None` when none."""
    resolved = list(_valid_pairs(pairs))
    if not resolved:
        return None
    return sum((p - outcome) ** 2 for p, outcome in resolved) / len(resolved)


def logloss(pairs: Sequence[Tuple[float, Optional[int]]]) -> Optional[float]:
    """Mean binary cross-entropy over resolved pairs, clipped to `_EPS`; `None` when none."""
    resolved = list(_valid_pairs(pairs))
    if not resolved:
        return None
    total = 0.0
    for p, outcome in resolved:
        clipped = min(max(p, _EPS), 1 - _EPS)
        total += -(outcome * math.log(clipped) + (1 - outcome) * math.log(1 - clipped))
    return total / len(resolved)


def accuracy(pairs: Sequence[Tuple[float, Optional[int]]], threshold: float = 0.5) -> Optional[float]:
    """Hit-rate with `p > threshold` as the prediction; `None` when no resolved pair."""
    resolved = list(_valid_pairs(pairs))
    if not resolved:
        return None
    hits = sum(1 for p, outcome in resolved if (p > threshold) == bool(outcome))
    return hits / len(resolved)


def accuracy_argmax(
    groups: Iterable[Sequence[Tuple[str, float, Optional[int]]]],
) -> Optional[float]:
    """Accuracy over 1X2-style groups where each group contributes its
    argmax-probability selection only.

    Each group is a sequence of `(selection, probability, outcome)` triples
    (one per mutually-exclusive selection, e.g. home/draw/away). A group is
    countable only when its argmax selection has a resolved outcome.
    """
    hits = total = 0
    for group in groups:
        if not group:
            continue
        best_selection, best_prob, _ = max(group, key=lambda triple: triple[1])
        best_outcome = dict((sel, outcome) for sel, _, outcome in group)[best_selection]
        if best_outcome not in (0, 1):
            continue
        total += 1
        hits += 1 if best_outcome == 1 else 0
    return (hits / total) if total else None
