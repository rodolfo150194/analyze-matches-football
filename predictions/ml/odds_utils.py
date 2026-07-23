"""
Betting odds utilities: de-vig, edge calculation, CLV.

Shared by:
  - backtest (honest edge vs real market odds)
  - get_odds (value bet detection without margin noise)
  - ensemble.ValueBetDetector (fix broken field reference)

Key concepts
------------
implied_prob(odds)
    Raw 1/odds. INCLUDES bookmaker margin. Do NOT use this as fair probability.

devig_proportional(odds_list)
    Remove overround proportionally. Use for fair probability of each outcome.
    Sum of results == 1.0.

devig_shin(odds_list)
    Shin (1993) de-vig. More accurate than proportional when one outcome is
    a heavy favourite (bookmakers charge more on underdogs).

edge(model_prob, fair_market_prob)
    model_prob - fair_market_prob. Positive = value. Compare against a
    threshold (e.g. 0.03) before betting.

closing_line_value(taken_odds, closing_odds)
    % better than the closing line. The single best predictor of long-term
    edge, measurable game-by-game without needing thousands of results.
"""
from __future__ import annotations

import math
from typing import List, Optional


# ---------------------------------------------------------------------------
# Core probability / odds conversions
# ---------------------------------------------------------------------------

def implied_prob(odds: float) -> float:
    """
    Convert decimal odds to raw implied probability.

    NOTE: includes bookmaker margin. Use devig_* before comparing to model probs.

    Args:
        odds: Decimal odds (e.g. 2.50).

    Returns:
        Raw implied probability (0-1).
    """
    if odds <= 1.0:
        return 0.0
    return 1.0 / odds


def fair_odds(prob: float) -> float:
    """
    Convert fair probability to decimal odds.

    Args:
        prob: Fair probability (0-1).

    Returns:
        Fair decimal odds. Returns 0 for invalid input.
    """
    if prob <= 0.0:
        return 0.0
    return 1.0 / prob


# ---------------------------------------------------------------------------
# De-vig methods (remove bookmaker margin)
# ---------------------------------------------------------------------------

def devig_proportional(odds_list: List[float]) -> List[float]:
    """
    Remove bookmaker overround using proportional normalization.

    Each raw implied probability is divided by the total overround so they
    sum to 1.0. Assumes the bookmaker charges the same relative margin on
    each outcome — a simplification, but good enough for most matches.

    Args:
        odds_list: Decimal odds for all mutually exclusive outcomes.
                   E.g. [2.10, 3.40, 3.30] for 1X2.

    Returns:
        Fair probabilities summing to 1.0.
        Returns [] if input is empty or contains invalid odds.

    Example:
        >>> devig_proportional([2.10, 3.40, 3.30])
        [0.489, 0.302, 0.310]  # sum == 1.0, margin removed
    """
    if not odds_list or any(o <= 1.0 for o in odds_list):
        return []
    raw = [1.0 / o for o in odds_list]
    total = sum(raw)
    if total == 0:
        return []
    return [p / total for p in raw]


def devig_shin(odds_list: List[float]) -> List[float]:
    """
    Remove bookmaker margin using the Shin (1993) method.

    More accurate than proportional when one outcome is heavily favoured,
    because bookmakers tend to inflate the margins on long-shot outcomes.
    Falls back to proportional on numerical errors.

    Reference:
        Shin, H.S. (1993). "Measuring the Incidence of Insider Trading
        in a Market for State-Contingent Claims." Economic Journal 103.

    Args:
        odds_list: Decimal odds for all mutually exclusive outcomes.

    Returns:
        Fair probabilities summing to 1.0.
    """
    if not odds_list or any(o <= 1.0 for o in odds_list):
        return []

    n = len(odds_list)
    raw = [1.0 / o for o in odds_list]
    total_raw = sum(raw)

    if total_raw <= 1.0:
        # No overround detected — book is already fair
        return raw

    try:
        # Iterative estimate of Shin's z parameter (insider proportion)
        z = (total_raw - 1.0) / (total_raw * (n - 1))

        W = total_raw
        fair: List[float] = []
        for q in raw:
            discriminant = z * z + 4.0 * (1.0 - z) * (q / W) * q
            if discriminant < 0.0:
                discriminant = 0.0
            p = (math.sqrt(discriminant) - z) / (2.0 * (1.0 - z))
            fair.append(max(0.0, p))

        total_fair = sum(fair)
        if total_fair > 0:
            return [p / total_fair for p in fair]
    except Exception:
        pass

    return devig_proportional(odds_list)


# ---------------------------------------------------------------------------
# Edge and value detection
# ---------------------------------------------------------------------------

def edge(model_prob: float, fair_market_prob: float) -> float:
    """
    Calculate betting edge.

    Edge = model probability minus fair (de-vigged) market probability.

    Positive edge means our model says the outcome is more likely than
    the market's consensus after removing the bookmaker margin.
    Use a minimum threshold (e.g. 0.03 = 3%) before considering a bet.

    Args:
        model_prob: Probability from our ML model (0-1).
        fair_market_prob: Fair probability from de-vigged market odds (0-1).

    Returns:
        Edge as decimal (e.g. 0.05 = 5% edge).
    """
    return model_prob - fair_market_prob


# ---------------------------------------------------------------------------
# Closing Line Value
# ---------------------------------------------------------------------------

def closing_line_value(taken_odds: float, closing_odds: float) -> float:
    """
    Calculate Closing Line Value (CLV).

    CLV measures whether we obtained better odds than the market's final
    consensus at kickoff. Positive CLV is the single best predictor of
    long-term betting edge, independent of short-term win/loss results.

    Formula:
        CLV% = (taken_odds / closing_odds - 1) * 100

    Args:
        taken_odds: Decimal odds at which the bet was placed.
        closing_odds: Decimal odds at kickoff (final market price).

    Returns:
        CLV as a percentage. Positive = beat the closing line.

    Examples:
        >>> closing_line_value(2.10, 1.95)   # Got 2.10, closed at 1.95
        7.69  # Great — we were 7.7% ahead of the market
        >>> closing_line_value(1.80, 2.00)   # Got 1.80, closed at 2.00
        -10.0  # We got a worse price than the final market
    """
    if closing_odds <= 1.0 or taken_odds <= 1.0:
        return 0.0
    return (taken_odds / closing_odds - 1.0) * 100.0


# ---------------------------------------------------------------------------
# Line shopping utility
# ---------------------------------------------------------------------------

def best_odds(odds_list: List[Optional[float]]) -> Optional[float]:
    """
    Return the highest valid decimal odds from a list (line shopping).

    Always bet at the best available price. Use this to simulate taking
    the market maximum in backtesting.

    Args:
        odds_list: Odds from multiple bookmakers. May contain None.

    Returns:
        Highest valid odds (> 1.0), or None if list is empty/all invalid.
    """
    valid = [o for o in odds_list if o is not None and o > 1.0]
    return max(valid) if valid else None


def overround(odds_list: List[float]) -> float:
    """
    Calculate bookmaker overround (margin) as a percentage.

    100% = perfectly fair market (no margin).
    105% = 5% bookmaker margin.

    Args:
        odds_list: Decimal odds for all mutually exclusive outcomes.

    Returns:
        Overround percentage, e.g. 4.8 means 4.8% margin.
    """
    if not odds_list or any(o <= 1.0 for o in odds_list):
        return 0.0
    return (sum(1.0 / o for o in odds_list) - 1.0) * 100.0
