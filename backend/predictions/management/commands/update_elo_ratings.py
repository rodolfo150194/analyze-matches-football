"""
Populate `EloRating` rows from FINISHED matches (elo-production-activation,
change B). `EloRating` + `ml/elo.py` are fully implemented and tested but
DEAD in production: nothing ever writes the table, so every read in
`enhanced_features.py:369-458` (`get_elo_features`) falls back to the
1500/0 defaults -- 12 constant feature columns, zero signal, since day one.

This command is the missing writer. It consumes FINISHED matches in
STRICT chronological order (`utc_date`, then `id` as tiebreak) and updates
BOTH rating variants `get_elo_features` expects:
  - persistent (season=NULL): evolves across seasons, never resets
  - season row (season=<year>): fresh 1500 start each season

Idempotency (spec, tested): the cursor is the max `last_match_date` among
the competition's EloRating rows; only matches STRICTLY after it are
processed. A re-run therefore never double-applies a match, and processing
out of order (which would corrupt ratings) is impossible by construction.
The first run with zero rows backfills from the earliest match.

Reuses `ml/elo.py` untouched -- the algorithm already exists and is tested
in `tests_ml.py`; this command only wires it to the ORM.

Usage:
    python manage.py update_elo_ratings              # backfill + incremental, all competitions
    python manage.py update_elo_ratings --competitions PL,PD
    python manage.py update_elo_ratings --season 2024
    python manage.py update_elo_ratings --dry-run
"""

import json
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from predictions.ml import elo
from predictions.models import Competition, EloRating, Match

# Number of past ratings kept for `elo_momentum` (matches
# EloRating.elo_momentum's `last_5_ratings` contract).
MOMENTUM_WINDOW = 5


class Command(BaseCommand):
    help = 'Escribe EloRating (persistente + por temporada) desde partidos FINISHED, en orden cronologico estricto'

    def add_arguments(self, parser):
        parser.add_argument(
            '--competitions',
            type=str,
            default=None,
            help='Codigos de competicion separados por coma (default: todas)',
        )
        parser.add_argument(
            '--season',
            type=int,
            default=None,
            help='Filtrar partidos por season (default: todos)',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            default=False,
            help='No escribir, solo mostrar cuantos partidos se procesarian',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']

        competitions = Competition.objects.all()
        codes = options.get('competitions')
        if codes:
            competition_codes = [c.strip() for c in codes.split(',') if c.strip()]
            competitions = competitions.filter(code__in=competition_codes)

        processed = 0
        for competition in competitions:
            processed += self._process_competition(competition, options)

        self.stdout.write(
            f"update_elo_ratings: {processed} matches processed "
            f"({'dry-run' if dry_run else 'written'})"
        )

    def _process_competition(self, competition, options):
        """Incremental pass for one competition: matches strictly after the
        cursor (`max last_match_date`), ordered chronologically."""
        dry_run = options['dry_run']
        season_filter = options.get('season')

        cursor = (
            EloRating.objects.filter(competition=competition, last_match_date__isnull=False)
            .order_by('-last_match_date')
            .values_list('last_match_date', flat=True)
            .first()
        )

        matches = Match.objects.filter(
            competition=competition,
            status='FINISHED',
            home_score__isnull=False,
            away_score__isnull=False,
        ).order_by('utc_date', 'id')
        if cursor is not None:
            matches = matches.filter(utc_date__gt=cursor)
        if season_filter is not None:
            matches = matches.filter(season=season_filter)

        processed = 0
        for match in matches.iterator(chunk_size=500):
            if dry_run:
                processed += 1
                continue
            self._apply_match(competition, match)
            processed += 1
        return processed

    @transaction.atomic
    def _apply_match(self, competition, match):
        """Apply one FINISHED match to both Elo variants (home + away).

        The expected scores are computed ONCE per variant (persistent and
        season) as `E_home = calculate_expected_score(home, away, HA)` and
        `E_away = 1 - E_home`: the home-advantage term is applied exactly
        once, and the pair always sums to 1 -- two independent computations
        would double-count the advantage and the K-updates would drift.
        """
        home_actual, away_actual = elo.get_actual_score_from_result(match.result)
        goal_diff = abs(match.home_score - match.away_score)
        goal_multiplier = elo.calculate_goal_margin_multiplier(goal_diff)
        season_progress = elo.get_season_progress(competition.code, match.matchday)
        k_factor = elo.get_k_factor(competition.code, match.matchday, season_progress)

        for season in (None, match.season):
            # Load both rows (or defaults) for THIS variant up front so the
            # expected-score pair is internally consistent.
            home_row, _ = EloRating.objects.get_or_create(
                team=match.home_team, competition=competition, season=season,
                defaults={'rating': elo.DEFAULT_INITIAL_RATING},
            )
            away_row, _ = EloRating.objects.get_or_create(
                team=match.away_team, competition=competition, season=season,
                defaults={'rating': elo.DEFAULT_INITIAL_RATING},
            )

            expected_home = elo.calculate_expected_score(
                home_row.rating, away_row.rating, elo.DEFAULT_HOME_ADVANTAGE,
            )
            expected_away = 1.0 - expected_home

            self._write_rating(
                home_row, match, expected_home, home_actual, k_factor, goal_multiplier,
            )
            self._write_rating(
                away_row, match, expected_away, away_actual, k_factor, goal_multiplier,
            )

    @staticmethod
    def _write_rating(row, match, expected, actual, k_factor, goal_multiplier):
        new_rating = elo.calculate_new_rating(
            row.rating, expected, actual, k_factor, goal_multiplier,
        )
        # Round ONCE and use that value everywhere (rating, peak/lowest,
        # momentum window) so peak_rating == max(last_5_ratings) holds --
        # otherwise the two disagree by float noise (tested).
        new_rating = round(new_rating, 2)

        ratings = []
        if row.last_5_ratings:
            try:
                ratings = json.loads(row.last_5_ratings)
            except (TypeError, json.JSONDecodeError):
                ratings = []
        ratings.append(new_rating)
        ratings = ratings[-MOMENTUM_WINDOW:]

        row.rating = new_rating
        row.matches_played = row.matches_played + 1
        row.peak_rating = max(row.peak_rating, new_rating)
        row.lowest_rating = min(row.lowest_rating, new_rating)
        row.last_5_ratings = json.dumps(ratings)
        row.last_match_date = match.utc_date
        row.save()
