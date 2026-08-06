"""
Pure discrete-count math for per-market probabilities (Fase 1, "motor de
mercados discreto").

No Django import here (same pure-math boundary as ml/gaussian_markets.py):
this module (and anything it imports) must never import ml/predictor.py,
ml/ensemble.py, or ml/model_store.py.

Every count is modelled as Poisson(mu) or, when `dispersion` is supplied,
Negative Binomial with `var = mu + mu**2/dispersion` (the NB2 parameterization).
The Dixon-Coles score matrix applies the standard low-score tau correction and
THEN renormalizes to sum to 1.0 -- ml/poisson.py's DixonColesModel (see
`predict_score_probability`/`tau_correction`, lines 198-265) multiplies by tau
per-cell and never renormalizes the resulting matrix, which leaves the total
probability mass off 1.0. That omission is a known bug there; do not copy
it back into this module.
"""
from __future__ import annotations

import math

import numpy as np
from scipy.stats import nbinom, poisson

# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _validate_mu(mu: float) -> None:
    if mu < 0:
        raise ValueError(f'mu must be non-negative, got {mu!r}')


def _validate_dispersion(dispersion: float | None) -> None:
    if dispersion is not None and dispersion <= 0:
        raise ValueError(f'dispersion must be positive, got {dispersion!r}')


# ---------------------------------------------------------------------------
# Count pmf: Poisson (dispersion=None) or Negative Binomial
# ---------------------------------------------------------------------------

def count_pmf_vector(mu: float, dispersion: float | None = None, max_k: int | None = None) -> np.ndarray:
    """
    Normalized pmf vector for a count latent, indexed 0..max_k.

    `dispersion=None` -> Poisson(mu). `dispersion=k` -> Negative Binomial
    with `var = mu + mu**2/k` (NB2). Truncating at `max_k` loses a sliver of
    tail probability, so the vector is renormalized after truncation.
    """
    _validate_mu(mu)
    _validate_dispersion(dispersion)

    if max_k is None:
        max_k = math.ceil(mu + 10 * math.sqrt(mu))
    ks = np.arange(max_k + 1)

    if dispersion is None:
        pmf = poisson.pmf(ks, mu)
    else:
        n = dispersion
        p = n / (n + mu)
        pmf = nbinom.pmf(ks, n, p)

    return pmf / pmf.sum()


# ---------------------------------------------------------------------------
# Over/Under (+ push) from a 1D pmf
# ---------------------------------------------------------------------------

def over_under_from_pmf(pmf: np.ndarray, line: float) -> dict:
    """
    {'over': P(X > line), 'under': P(X < line), 'push': P(X == line)}.

    `push` is non-zero only for a whole-integer line (e.g. 3.0); a
    half-integer line (e.g. 2.5) can never push, so push=0.0 there.
    """
    ks = np.arange(len(pmf))
    is_whole = float(line).is_integer()

    over = float(pmf[ks > line].sum())
    under = float(pmf[ks < line].sum())
    push = float(pmf[ks == line].sum()) if is_whole else 0.0

    return {'over': over, 'under': under, 'push': push}


# ---------------------------------------------------------------------------
# Dixon-Coles score matrix
# ---------------------------------------------------------------------------

def score_matrix(lambda_home: float, lambda_away: float, rho: float = 0.0, max_goals: int = 10) -> np.ndarray:
    """
    Joint scoreline matrix: independent Poisson home/away pmfs, adjusted by
    the Dixon-Coles low-score tau correction, renormalized to sum to 1.0.
    """
    home_pmf = count_pmf_vector(lambda_home, max_k=max_goals)
    away_pmf = count_pmf_vector(lambda_away, max_k=max_goals)
    matrix = np.outer(home_pmf, away_pmf)

    matrix[0, 0] *= 1 - lambda_home * lambda_away * rho
    matrix[0, 1] *= 1 + lambda_home * rho
    matrix[1, 0] *= 1 + lambda_away * rho
    matrix[1, 1] *= 1 - rho

    return matrix / matrix.sum()


# ---------------------------------------------------------------------------
# 1X2 from a score matrix
# ---------------------------------------------------------------------------

def outcome_probabilities(matrix: np.ndarray) -> dict:
    """{'home': ..., 'draw': ..., 'away': ...} partitioning the matrix by
    row (home goals) vs column (away goals)."""
    return {
        'home': float(np.sum(np.tril(matrix, -1))),
        'draw': float(np.trace(matrix)),
        'away': float(np.sum(np.triu(matrix, 1))),
    }


# ---------------------------------------------------------------------------
# Total-goals pmf from a score matrix
# ---------------------------------------------------------------------------

def total_pmf(matrix: np.ndarray) -> np.ndarray:
    """pmf of home+away goals, by summing anti-diagonals of the matrix."""
    n = matrix.shape[0]
    total = np.zeros(2 * n - 1)
    for i in range(n):
        for j in range(n):
            total[i + j] += matrix[i, j]
    return total


# ---------------------------------------------------------------------------
# BTTS from a score matrix
# ---------------------------------------------------------------------------

def btts_probability(matrix: np.ndarray) -> float:
    """P(home>=1 AND away>=1) via inclusion-exclusion."""
    row0 = float(matrix[0, :].sum())
    col0 = float(matrix[:, 0].sum())
    return float(1.0 - row0 - col0 + matrix[0, 0])


# ---------------------------------------------------------------------------
# Asian handicap from a score matrix
# ---------------------------------------------------------------------------

def _handicap_by_diff(matrix: np.ndarray, line: float) -> dict:
    """Shared whole/half-line path: home covers when (home-away)+line > 0.
    A half-integer line can never hit the `== 0` cell, so push falls out to
    0.0 automatically -- no separate half-line branch needed."""
    n = matrix.shape[0]
    diffs = np.arange(n)[:, None] - np.arange(n)[None, :] + line
    return {
        'home': float(matrix[diffs > 0].sum()),
        'away': float(matrix[diffs < 0].sum()),
        'push': float(matrix[diffs == 0].sum()),
    }


def asian_handicap_probabilities(matrix: np.ndarray, line: float) -> dict:
    """
    {'home': ..., 'away': ..., 'push': ...} on the home team's goal
    difference `+line`. Quarter lines (.25/.75) are NOT computed directly
    from the matrix -- they're the average of the two neighboring
    .0/.5 lines (standard quarter-line half-stake settlement).
    """
    quarter_units = round(line * 4)
    if quarter_units % 2 == 0:
        return _handicap_by_diff(matrix, line)

    lower = (quarter_units - 1) / 4.0
    upper = (quarter_units + 1) / 4.0
    lower_probs = asian_handicap_probabilities(matrix, lower)
    upper_probs = asian_handicap_probabilities(matrix, upper)
    return {
        key: (lower_probs[key] + upper_probs[key]) / 2.0
        for key in ('home', 'away', 'push')
    }
