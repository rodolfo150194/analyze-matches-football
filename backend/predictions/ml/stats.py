"""Pure statistical primitives shared by trend detection (B), the backtest
sweep (A/G), and the mirrored TS port in `frontend/src/features/partido/wilson.ts`
(F). No Django imports -- see design's Technical Approach.
"""
from __future__ import annotations

from scipy.stats import norm

# Tier-3 default confidence for trend counter-trend badges (design D-2):
# 95% makes the CI-non-overlap badge effectively dead, 80% fires on
# genuinely opposed samples while staying neutral on ambiguous ones.
DEFAULT_TREND_CONFIDENCE = 0.80
Z_80 = 1.2816


def z_for_confidence(confidence):
    """Two-sided normal quantile (z-score) for `confidence` (e.g. 0.80 -> 1.2816)."""
    return float(norm.ppf(1 - (1 - confidence) / 2))


def wilson_interval(hits, n, z):
    """Wilson score interval `(lower, upper)` for `hits`/`n` at z-score `z`.

    Returns `(None, None)` when `n == 0`. Bounds are clamped to `[0, 1]` to
    guard against floating-point overshoot at the extremes (e.g. `hits == n`).
    """
    if n == 0:
        return None, None

    p = hits / n
    z2 = z ** 2
    denominator = 1 + z2 / n
    center = p + z2 / (2 * n)
    margin = z * ((p * (1 - p) / n + z2 / (4 * n ** 2)) ** 0.5)

    lower = (center - margin) / denominator
    upper = (center + margin) / denominator
    return max(0.0, lower), min(1.0, upper)
