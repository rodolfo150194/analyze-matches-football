"""
Calibrates `MarketDistributionParams.sigma` from RESIDUAL dispersion --
`actual_latent - mu`, using the SAME live mu computation
`predictions.ml.gaussian_params` uses at request time (`_poisson_mu`,
`_advanced_stats_mu`, both already leak-fenced via `utc_date__lt` -- reused
here rather than duplicated). This is the whole point of calibration: the
spec explicitly rejects the raw league-wide std-dev shortcut.

`--season` omitted -> writes the tier-2 competition-wide row (`season=NULL`),
using every FINISHED match for the competition, across all seasons.
`--season <year>` -> writes the tier-1 row for that season only.

Each `market_key` (goal_diff, goal_total, corners_total, shots_total) is
calibrated independently: a group with fewer than `--min-sample` qualifying
matches gets NO row written -- this is what makes `gaussian_params.py`'s
tier-3 fallback meaningful (spec: never refuse to answer, but never
calibrate on too little data either).

After fitting, prints a Brier score / log-loss summary comparing the
newly-calibrated Gaussian `goal_total` model against the existing Poisson
baseline (`ml/poisson.py`'s `PoissonModel`) on the same over/under-at-the-
league-average-line binary outcome, over the same qualifying match set.
Also appends a `MarketCalibrationRun` row with the same values -- an
append-only history table (design D-4), never upserted, so every run is
kept for audit.

Usage:
    python manage.py calibrate_market_params --competition PL --season 2024
    python manage.py calibrate_market_params --competition PL --min-sample 30
"""
import math

import numpy as np
from django.core.management.base import BaseCommand, CommandError
from scipy.stats import poisson as poisson_dist

from predictions.ml.gaussian_markets import over_probability
from predictions.ml.gaussian_params import _advanced_stats_mu, _poisson_mu
from predictions.models import (
    Competition, MarketCalibrationRun, MarketDistributionParams, Match,
)

_EPS = 1e-9


class Command(BaseCommand):
    help = (
        'Calibrates MarketDistributionParams sigma/mu_baseline/correlation '
        'from per-match residual dispersion (never the raw league-wide std dev).'
    )

    def add_arguments(self, parser):
        parser.add_argument('--competition', type=str, required=True,
                             help='Competition code (e.g. PL)')
        parser.add_argument('--season', type=int, default=None,
                             help='Season year. Omit to write the competition-wide '
                                  '(tier 2) row using every season.')
        parser.add_argument('--min-sample', type=int, default=50,
                             help='Minimum qualifying matches per market to write a '
                                  'row (default: 50)')

    def handle(self, *args, **options):
        competition = Competition.objects.filter(code=options['competition']).first()
        if competition is None:
            raise CommandError(f"Competition '{options['competition']}' not found")

        season = options['season']
        min_sample = options['min_sample']

        matches_qs = Match.objects.filter(
            competition=competition, status='FINISHED',
            home_score__isnull=False, away_score__isnull=False,
        ).select_related('home_team', 'away_team').order_by('utc_date')
        if season is not None:
            matches_qs = matches_qs.filter(season=season)

        goal_diff_actual, goal_diff_residual = [], []
        goal_total_actual, goal_total_residual, goal_total_mu = [], [], []
        home_goals, away_goals = [], []
        corners_actual, corners_residual = [], []
        shots_actual, shots_residual = [], []
        cards_actual, cards_residual = [], []

        for match in matches_qs:
            mu_diff, mu_total, found = _poisson_mu(match)
            if found:
                actual_diff = match.home_score - match.away_score
                actual_total = match.home_score + match.away_score
                goal_diff_actual.append(actual_diff)
                goal_diff_residual.append(actual_diff - mu_diff)
                goal_total_actual.append(actual_total)
                goal_total_residual.append(actual_total - mu_total)
                goal_total_mu.append(mu_total)
                home_goals.append(match.home_score)
                away_goals.append(match.away_score)

            has_corners = match.corners_home is not None and match.corners_away is not None
            has_shots = match.shots_home is not None and match.shots_away is not None
            # Same gate as EnhancedFeatureEngineer.get_advanced_stats' cards
            # collection (a team contributes cards only when yellow is
            # recorded; red defaults to 0) so mu and residual stay consistent.
            has_cards = (
                match.yellow_cards_home is not None and match.yellow_cards_away is not None
            )
            if has_corners or has_shots or has_cards:
                mu_corners, mu_shots, mu_cards = _advanced_stats_mu(match)
                if has_corners:
                    actual_corners = match.corners_home + match.corners_away
                    corners_actual.append(actual_corners)
                    corners_residual.append(actual_corners - mu_corners)
                if has_shots:
                    actual_shots = match.shots_home + match.shots_away
                    shots_actual.append(actual_shots)
                    shots_residual.append(actual_shots - mu_shots)
                if has_cards:
                    actual_cards = (match.yellow_cards_home or 0) + (match.red_cards_home or 0) \
                        + (match.yellow_cards_away or 0) + (match.red_cards_away or 0)
                    cards_actual.append(actual_cards)
                    cards_residual.append(actual_cards - mu_cards)

        scope = season if season is not None else 'ALL (tier 2, competition-wide)'
        self.stdout.write(f"Competition: {competition.name} ({competition.code}) season={scope}")

        self._write_market_row(
            competition, season, 'goal_diff', goal_diff_actual, goal_diff_residual,
            min_sample, correlation=self._correlation(home_goals, away_goals),
        )
        goal_total_row = self._write_market_row(
            competition, season, 'goal_total', goal_total_actual, goal_total_residual,
            min_sample,
        )
        self._write_market_row(
            competition, season, 'corners_total', corners_actual, corners_residual,
            min_sample,
        )
        self._write_market_row(
            competition, season, 'shots_total', shots_actual, shots_residual, min_sample,
        )
        self._write_market_row(
            competition, season, 'cards_total', cards_actual, cards_residual, min_sample,
        )

        if goal_total_row is not None:
            self._report_brier_logloss(goal_total_row, goal_total_actual, goal_total_mu)
        else:
            self.stdout.write('Brier/log-loss summary: skipped (goal_total below --min-sample)')

    @staticmethod
    def _correlation(xs, ys):
        """Empirical corr(home_goals, away_goals) over the goal_diff qualifying
        set. `None` when undefined (fewer than 2 points, or either side is
        constant -- zero variance makes Pearson correlation undefined)."""
        if len(xs) < 2 or np.std(xs) == 0 or np.std(ys) == 0:
            return None
        return float(np.corrcoef(xs, ys)[0, 1])

    def _write_market_row(self, competition, season, market_key, actual_values,
                           residuals, min_sample, correlation=None):
        n = len(actual_values)
        if n < min_sample:
            self.stdout.write(f"  {market_key}: {n} qualifying matches (< {min_sample}) -- SKIPPED")
            return None

        mu_baseline = float(np.mean(actual_values))
        sigma = float(np.std(residuals))
        defaults = {'mu_baseline': mu_baseline, 'sigma': sigma, 'sample_size': n}
        if correlation is not None:
            defaults['correlation'] = correlation

        row, created = MarketDistributionParams.objects.update_or_create(
            competition=competition, season=season, market_key=market_key,
            defaults=defaults,
        )
        self.stdout.write(
            f"  {market_key}: n={n} mu_baseline={mu_baseline:.3f} sigma={sigma:.3f} "
            f"({'created' if created else 'updated'})"
        )
        return row

    def _report_brier_logloss(self, goal_total_row, actual_totals, predicted_mus):
        """Binary over/under at `floor(mu_baseline) + 0.5` (the calibrated
        league-average line), comparing the just-fit Gaussian model against
        the existing Poisson baseline, over the same qualifying matches."""
        sigma = goal_total_row.sigma
        line = math.floor(goal_total_row.mu_baseline) + 0.5
        n = len(actual_totals)

        brier_gaussian = brier_poisson = 0.0
        logloss_gaussian = logloss_poisson = 0.0

        for actual_total, mu in zip(actual_totals, predicted_mus):
            y = 1.0 if actual_total > line else 0.0

            p_gaussian = over_probability(line, mu, sigma)
            p_poisson = 1.0 - poisson_dist.cdf(math.floor(line), mu)

            p_gaussian_c = min(max(p_gaussian, _EPS), 1 - _EPS)
            p_poisson_c = min(max(p_poisson, _EPS), 1 - _EPS)

            brier_gaussian += (p_gaussian - y) ** 2
            brier_poisson += (p_poisson - y) ** 2
            logloss_gaussian += -(y * math.log(p_gaussian_c) + (1 - y) * math.log(1 - p_gaussian_c))
            logloss_poisson += -(y * math.log(p_poisson_c) + (1 - y) * math.log(1 - p_poisson_c))

        self.stdout.write("")
        self.stdout.write(f"Brier/log-loss summary (goal_total over/under at line {line}, n={n}):")
        self.stdout.write(f"  Brier score (Gaussian): {brier_gaussian / n:.4f}")
        self.stdout.write(f"  Brier score (Poisson):  {brier_poisson / n:.4f}")
        self.stdout.write(f"  Log-loss (Gaussian): {logloss_gaussian / n:.4f}")
        self.stdout.write(f"  Log-loss (Poisson):  {logloss_poisson / n:.4f}")

        MarketCalibrationRun.objects.create(
            competition=goal_total_row.competition,
            season=goal_total_row.season,
            market_key=goal_total_row.market_key,
            line=line,
            sample_size=n,
            brier_gaussian=brier_gaussian / n,
            brier_poisson=brier_poisson / n,
            logloss_gaussian=logloss_gaussian / n,
            logloss_poisson=logloss_poisson / n,
        )
