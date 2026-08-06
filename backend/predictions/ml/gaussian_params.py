"""
Django-aware assembly layer for the gaussian-per-market predictions
(design: layer 2 of 3, `Match -> params_for_match() -> gaussian_markets.*`).

Design D2 hard decoupling: this module (and everything it imports) must
NEVER import `ml/predictor.py`, `ml/ensemble.py`, or `ml/model_store.py`.
Verified import graph: `predictions.models` (ORM only), `ml.poisson`
(numpy/scipy only), `ml.enhanced_features -> ml.features -> predictions.
models`. No promoted-pickle path is reachable from here --
`params_for_match()` works with zero promoted models (spec's never-refuse
policy for sparse data / missing artifacts alike).

3-tier fallback chain (design's Fallback Chains table), resolved
independently per latent `market_key`:
    1. (competition, season, market_key)       -> params_scope='competition_season'
    2. (competition, season=NULL, market_key)  -> params_scope='competition'
    3. no row                                  -> params_scope='default' (module constants)

`mu` is always derived from existing leak-fenced machinery first
(`PoissonParams` + `PoissonModel.calculate_expected_goals` for
goal_diff/goal_total; `EnhancedFeatureEngineer.get_advanced_stats` for
corners_total/shots_total). It only falls back to a calibrated/default
`mu_baseline` when that live computation is unavailable -- currently only
possible for goal_diff/goal_total, since `PoissonParams` rows can be
missing for a team; `get_advanced_stats` never raises (returns zeroed
stats when a team has no qualifying history), so corners_total/
shots_total always report `mu_source='features'` here -- there is no
missing-data path for them to fall back from. `mu_source` values:
'poisson' (goal_diff/goal_total, live-computed from PoissonParams),
'baseline' (goal_diff/goal_total, PoissonParams missing), 'features'
(corners_total/shots_total, live-computed from get_advanced_stats).
"""
from __future__ import annotations

from predictions.ml import gaussian_markets
from predictions.ml.enhanced_features import EnhancedFeatureEngineer
from predictions.ml.poisson import PoissonModel
from predictions.models import MarketDistributionParams, PoissonParams

# Matches EnsemblePredictor._predict_poisson's hardcoded value (ensemble.py:153).
_HOME_ADVANTAGE = 1.3

_TIER_RANK = {'default': 0, 'competition': 1, 'competition_season': 2}

_DEFAULT_SIGMA = {
    'goal_diff': gaussian_markets.DEFAULT_SIGMA_GOAL_DIFF,
    'goal_total': gaussian_markets.DEFAULT_SIGMA_GOAL_TOTAL,
    'corners_total': gaussian_markets.DEFAULT_SIGMA_CORNERS,
    'shots_total': gaussian_markets.DEFAULT_SIGMA_SHOTS,
    'cards_total': gaussian_markets.DEFAULT_SIGMA_CARDS,
}


def _resolve_tier(competition, season, market_key):
    """3-tier lookup for a single `market_key`. Returns `(row_or_None, params_scope)`."""
    row = MarketDistributionParams.objects.filter(
        competition=competition, season=season, market_key=market_key,
    ).first()
    if row is not None:
        return row, 'competition_season'

    row = MarketDistributionParams.objects.filter(
        competition=competition, season__isnull=True, market_key=market_key,
    ).first()
    if row is not None:
        return row, 'competition'

    return None, 'default'


def _poisson_mu(match):
    """Live mu_diff/mu_total via `PoissonParams` + `PoissonModel`, mirroring
    the same query `EnsemblePredictor._predict_poisson` uses (ensemble.py:
    137-146) but WITHOUT importing `EnsemblePredictor` itself (D2).

    Returns `(mu_diff, mu_total, found)`; `found=False` when either team's
    `PoissonParams` row is missing.
    """
    try:
        home_params = PoissonParams.objects.get(
            team=match.home_team, competition=match.competition, season=match.season,
        )
        away_params = PoissonParams.objects.get(
            team=match.away_team, competition=match.competition, season=match.season,
        )
    except PoissonParams.DoesNotExist:
        return None, None, False

    model = PoissonModel(home_advantage=_HOME_ADVANTAGE)
    lambda_home, lambda_away = model.calculate_expected_goals(
        home_attack=home_params.attack_strength,
        home_defense=home_params.defense_strength,
        away_attack=away_params.attack_strength,
        away_defense=away_params.defense_strength,
    )
    return lambda_home - lambda_away, lambda_home + lambda_away, True


def _advanced_stats_mu(match):
    """mu_corners/mu_shots/mu_cards: sum of both teams' `avg_corners`/
    `avg_shots`/`avg_cards` from `EnhancedFeatureEngineer.get_advanced_stats`,
    leak-fenced via `match.utc_date` as `before_date`
    (enhanced_features.py:119-124's own `utc_date__lt=before_date` filter)."""
    engineer = EnhancedFeatureEngineer()
    home_stats = engineer.get_advanced_stats(match.home_team_id, match.utc_date)
    away_stats = engineer.get_advanced_stats(match.away_team_id, match.utc_date)
    mu_corners = home_stats['avg_corners'] + away_stats['avg_corners']
    mu_shots = home_stats['avg_shots'] + away_stats['avg_shots']
    mu_cards = home_stats['avg_cards'] + away_stats['avg_cards']
    return mu_corners, mu_shots, mu_cards


def params_for_match(match) -> dict:
    """Assemble (mu, sigma, rho) for every latent market for `match`.    Returns a dict keyed by `goal_diff`, `goal_total`, `corners_total`,
    `shots_total`, `cards_total` (each: `mu`, `sigma`, `params_scope`,
    `mu_source`, `sample_size`; `goal_diff` additionally has `rho`/
    `rho_params_scope`), plus a `btts` key whose `params_scope` is the
    WEAKEST tier among `goal_total`, `goal_diff`, and the rho tier (design
    D4/point 4)."""
    competition = match.competition
    season = match.season

    row_goal_diff, scope_goal_diff = _resolve_tier(competition, season, 'goal_diff')
    row_goal_total, scope_goal_total = _resolve_tier(competition, season, 'goal_total')
    row_corners, scope_corners = _resolve_tier(competition, season, 'corners_total')
    row_shots, scope_shots = _resolve_tier(competition, season, 'shots_total')
    row_cards, scope_cards = _resolve_tier(competition, season, 'cards_total')

    mu_diff_poisson, mu_total_poisson, poisson_found = _poisson_mu(match)
    if poisson_found:
        mu_diff, mu_total, mu_source_goals = mu_diff_poisson, mu_total_poisson, 'poisson'
    else:
        mu_diff = row_goal_diff.mu_baseline if row_goal_diff else gaussian_markets.DEFAULT_MU_GOAL_DIFF
        mu_total = row_goal_total.mu_baseline if row_goal_total else gaussian_markets.DEFAULT_MU_GOAL_TOTAL
        mu_source_goals = 'baseline'

    if row_goal_diff is not None and row_goal_diff.correlation is not None:
        rho, rho_scope = row_goal_diff.correlation, scope_goal_diff
    else:
        rho, rho_scope = gaussian_markets.DEFAULT_RHO, 'default'

    mu_corners, mu_shots, mu_cards = _advanced_stats_mu(match)

    btts_scope = min(
        (scope_goal_total, scope_goal_diff, rho_scope), key=lambda s: _TIER_RANK[s],
    )

    return {
        'goal_diff': {
            'mu': mu_diff,
            'sigma': row_goal_diff.sigma if row_goal_diff else _DEFAULT_SIGMA['goal_diff'],
            'rho': rho,
            'rho_params_scope': rho_scope,
            'params_scope': scope_goal_diff,
            'mu_source': mu_source_goals,
            'sample_size': row_goal_diff.sample_size if row_goal_diff else None,
        },
        'goal_total': {
            'mu': mu_total,
            'sigma': row_goal_total.sigma if row_goal_total else _DEFAULT_SIGMA['goal_total'],
            'params_scope': scope_goal_total,
            'mu_source': mu_source_goals,
            'sample_size': row_goal_total.sample_size if row_goal_total else None,
        },
        'corners_total': {
            'mu': mu_corners,
            'sigma': row_corners.sigma if row_corners else _DEFAULT_SIGMA['corners_total'],
            'params_scope': scope_corners,
            'mu_source': 'features',
            'sample_size': row_corners.sample_size if row_corners else None,
        },
        'shots_total': {
            'mu': mu_shots,
            'sigma': row_shots.sigma if row_shots else _DEFAULT_SIGMA['shots_total'],
            'params_scope': scope_shots,
            'mu_source': 'features',
            'sample_size': row_shots.sample_size if row_shots else None,
        },
        'cards_total': {
            'mu': mu_cards,
            'sigma': row_cards.sigma if row_cards else _DEFAULT_SIGMA['cards_total'],
            'params_scope': scope_cards,
            'mu_source': 'features',
            'sample_size': row_cards.sample_size if row_cards else None,
        },
        'btts': {
            'params_scope': btts_scope,
        },
    }
