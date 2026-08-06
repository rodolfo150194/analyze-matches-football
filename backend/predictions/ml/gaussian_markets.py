"""
Pure latent-Gaussian math for per-market probabilities.

No Django import here (design D1: mirrors ml/odds_utils.py -- the risky
part is the math, and it must be testable with zero DB). Design D2's hard
decoupling rule applies: this module (and anything it imports) must never
import ml/predictor.py, ml/ensemble.py, or ml/model_store.py.

PR1 defined the tier-3 fallback DEFAULT_SIGMA_* seed constants used when no
calibrated MarketDistributionParams row exists yet (design's Fallback
Chains table, tier 3 "default"). PR2 (this batch) adds the public
probability functions: three_way_probabilities, handicap_probabilities,
over_probability, btts_probability.

Every latent is modelled as `~ N(mu, sigma^2)`. Design D7: `sigma <= 0`
raises `ValueError` once, at each public function's entry point -- no
defensive re-checks downstream.
"""
from __future__ import annotations

import math

from scipy.stats import multivariate_normal, norm

# ---------------------------------------------------------------------------
# Tier-3 fallback sigma constants
# ---------------------------------------------------------------------------
# goal_diff: reuse the existing precedent already used for Asian handicap
# math -- predictor.py:696-703's `goal_diff_to_handicap_probs(std_dev=1.4)`:
# "Historical data shows std_dev ~1.4 goals for football matches." Do not
# let this drift independently of that precedent.
DEFAULT_SIGMA_GOAL_DIFF = 1.4

# corners_total / shots_total: no existing std-dev precedent in the
# codebase, so derive with the same Poisson variance-approximately-equals-
# mean assumption goals already use above (Var(X) ~ E[X] for a Poisson-ish
# count => sigma ~ sqrt(mean)). Typical per-team match averages come from
# EnhancedFeatureEngineer.get_advanced_stats' avg_corners/avg_shots
# (enhanced_features.py:163-164); doubled here for a rough home+away
# match total.
_TYPICAL_MATCH_CORNERS_TOTAL = 10.5  # ~2x a per-team avg_corners of ~5.25
_TYPICAL_MATCH_SHOTS_TOTAL = 25.0    # ~2x a per-team avg_shots of ~12.5
_TYPICAL_MATCH_CARDS_TOTAL = 4.5     # ~2x a per-team avg_cards of ~2.25

DEFAULT_SIGMA_CORNERS = math.sqrt(_TYPICAL_MATCH_CORNERS_TOTAL)  # ~3.2
DEFAULT_SIGMA_SHOTS = math.sqrt(_TYPICAL_MATCH_SHOTS_TOTAL)      # ~5.0
DEFAULT_SIGMA_CARDS = math.sqrt(_TYPICAL_MATCH_CARDS_TOTAL)      # ~2.1

# goal_total: same Poisson variance-approximately-equals-mean derivation,
# applied to the codebase's own existing total-goals precedent --
# predictor.py:182/633's `self.stats['avg_total_goals'] = 2.7` (default,
# then overwritten by the real training mean).
_TYPICAL_MATCH_GOALS_TOTAL = 2.7
DEFAULT_SIGMA_GOAL_TOTAL = math.sqrt(_TYPICAL_MATCH_GOALS_TOTAL)  # ~1.643

# PR3 (ml/gaussian_params.py) tier-3 fallback mu/rho: only reached when
# BOTH the calibration table has no row for a market AND (for goal_diff/
# goal_total) PoissonParams is missing for one of the two teams -- the
# spec's never-refuse policy requires SOME value even in that double-miss
# case. No existing precedent for a "no prior favorite" goal-difference
# mean, so 0.0 (no team assumed stronger) is the only defensible neutral
# default. goal_total reuses the same 2.7 precedent as its sigma above.
# rho=0.0 is the independence assumption -- always keeps the BTTS
# covariance matrix positive-definite regardless of sigma values.
DEFAULT_MU_GOAL_DIFF = 0.0
DEFAULT_MU_GOAL_TOTAL = _TYPICAL_MATCH_GOALS_TOTAL
DEFAULT_RHO = 0.0


def _validate_sigma(sigma: float) -> None:
    """Design D7: the single sigma<=0 validation boundary. Called once per
    public function below -- never re-checked downstream."""
    if sigma <= 0:
        raise ValueError(f'sigma must be positive, got {sigma!r}')


# ---------------------------------------------------------------------------
# 1X2 via goal-difference latent
# ---------------------------------------------------------------------------

def three_way_probabilities(mu: float, sigma: float, *, push_threshold: float = 0.5) -> dict:
    """
    1X2 probabilities from the goal-difference latent `D ~ N(mu, sigma^2)`.

    `push_threshold` is the FIXED (not calibrated) draw band: a draw is
    modelled as `-push_threshold <= D <= push_threshold`. Mirrors the CDF
    pattern already used by `EnhancedPredictor.goal_diff_to_handicap_probs`
    (predictor.py:696-770), generalized to a plain 1X2 split.

    Returns:
        {'home': float, 'draw': float, 'away': float} summing to 1.0.
    """
    _validate_sigma(sigma)
    cdf_upper = norm.cdf(push_threshold, mu, sigma)
    cdf_lower = norm.cdf(-push_threshold, mu, sigma)
    return {
        'home': float(1.0 - cdf_upper),
        'draw': float(cdf_upper - cdf_lower),
        'away': float(cdf_lower),
    }


# ---------------------------------------------------------------------------
# Over/Under at an arbitrary line (goals, corners, shots -- same formula)
# ---------------------------------------------------------------------------

def over_probability(line: float, mu: float, sigma: float) -> float:
    """
    P(latent > line) for any totals latent `~ N(mu, sigma^2)` (goals,
    corners, or shots -- the caller picks mu/sigma for the market).
    """
    _validate_sigma(sigma)
    return float(1.0 - norm.cdf(line, mu, sigma))


# ---------------------------------------------------------------------------
# Asian handicap at an arbitrary line
# ---------------------------------------------------------------------------

def handicap_probabilities(line: float, mu: float, sigma: float) -> dict:
    """
    Handicap cover probabilities on the goal-difference latent
    `D ~ N(mu, sigma^2)` at an arbitrary float `line`.

    No 'draw'/push key: the latent is continuous, so `P(D == line) == 0`
    for any line -- home and away always sum to 1.0.

    Returns:
        {'home': float, 'away': float} summing to 1.0.
    """
    _validate_sigma(sigma)
    away = norm.cdf(line, mu, sigma)
    return {
        'home': float(1.0 - away),
        'away': float(away),
    }


# ---------------------------------------------------------------------------
# BTTS via genuine bivariate normal (never approximated from a univariate)
# ---------------------------------------------------------------------------

def btts_probability(
    mu_total: float, mu_diff: float,
    sigma_total: float, sigma_diff: float, rho: float,
) -> float:
    """
    BTTS-yes as the orthant probability `P(home > 0.5, away > 0.5)` under a
    genuine bivariate normal `(home_goals, away_goals)` (design: MUST NOT
    approximate BTTS from a univariate normal).

    home_goals = (total + diff) / 2, away_goals = (total - diff) / 2, so
    mu_home/mu_away and sigma_home/sigma_away are derived from the same
    total/diff latents used elsewhere. `sigma_home == sigma_away` under
    the T-D independence assumption documented in design D4; `rho` is the
    separately calibrated empirical `corr(home_goals, away_goals)`, clamped
    to keep the 2x2 covariance matrix positive-definite.

    Computed via inclusion-exclusion on the joint CDF:
        P(H>0.5, A>0.5) = 1 - F_H(0.5) - F_A(0.5) + F_joint(0.5, 0.5)
    """
    _validate_sigma(sigma_total)
    _validate_sigma(sigma_diff)

    mu_home = (mu_total + mu_diff) / 2.0
    mu_away = (mu_total - mu_diff) / 2.0
    sigma_home = sigma_away = math.sqrt((sigma_total ** 2 + sigma_diff ** 2) / 4.0)

    rho_clamped = max(-0.999, min(0.999, rho))  # |rho| < 1 for positive definiteness
    covariance = rho_clamped * sigma_home * sigma_away
    cov_matrix = [
        [sigma_home ** 2, covariance],
        [covariance, sigma_away ** 2],
    ]

    joint_cdf = multivariate_normal(mean=[mu_home, mu_away], cov=cov_matrix).cdf([0.5, 0.5])
    f_home = norm.cdf(0.5, mu_home, sigma_home)
    f_away = norm.cdf(0.5, mu_away, sigma_away)

    return float(1.0 - f_home - f_away + joint_cdf)
