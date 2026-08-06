"""
Freeze pre-kickoff forecasts (forecast-accuracy-tracking, change A): one
`ForecastSnapshot` per (match, engine) for SCHEDULED matches about to
kick off, with the exact probability rows the scorer will later resolve.

Window semantics follow `sync_pre_match_lineups.py` (lookahead in minutes,
freeze once): candidates are `status='SCHEDULED'` with
`now < utc_date <= now + SNAPSHOT_LOOKAHEAD_MINUTES`. There is NO lookback:
a match that already started is NEVER frozen (a score built on post-kickoff
probabilities is not measuring a prediction anyone could have acted on).

Leakage fence (spec, tested): the queryset window is checked a second time
inside the write loop, right before persisting -- if kickoff passed between
the query and the write (long-running prior matches), the snapshot is
skipped, not written late. The `(match, engine)` unique constraint is the
idempotency: a re-run skips engines that already have a snapshot, and the
first tick inside the window wins.

`--force` deletes and recreates the snapshot for `(match, engine)` pairs
BUT ONLY while `utc_date > now` (never recreates a snapshot for an
already-started match, even with --force).

Engine availability:
  - gaussian: always (computed at request time, zero dependencies)
  - ensemble: only when the match has a `Prediction` row (copy values;
    `Prediction` is not immutable, so we copy, not FK)
  - market:   only when the match has a `MatchOddsApiFootball` row

Usage:
    python manage.py snapshot_forecasts
    python manage.py snapshot_forecasts --competitions PL,PD --season 2024
    python manage.py snapshot_forecasts --engines gaussian,market --dry-run
"""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from predictions.ml.forecast_snapshot import ensemble_rows, gaussian_rows, market_rows
from predictions.models import (
    ForecastProbability, ForecastSnapshot, Match, Prediction,
)

SNAPSHOT_LOOKAHEAD_MINUTES = 75  # mirrors sync_pre_match_lineups.LOOKAHEAD_MINUTES


class Command(BaseCommand):
    help = 'Congela probabilidades pre-kickoff (gaussian/ensemble/market) por partido en la ventana de arranque'

    def add_arguments(self, parser):
        parser.add_argument(
            '--lookahead-minutes',
            type=int,
            default=SNAPSHOT_LOOKAHEAD_MINUTES,
            help='Ventana hacia adelante desde now (default: 75)',
        )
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
            help='Filtrar por season',
        )
        parser.add_argument(
            '--engines',
            type=str,
            default='gaussian,ensemble,market',
            help='Motores a congelar (default: los tres)',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            default=False,
            help='No escribir, solo mostrar lo que se haria',
        )
        parser.add_argument(
            '--force',
            action='store_true',
            default=False,
            help='Borrar y recrear snapshots existentes (solo mientras utc_date > now)',
        )

    def handle(self, *args, **options):
        now = timezone.now()
        lookahead = options['lookahead_minutes']
        engines = [e.strip() for e in options['engines'].split(',') if e.strip()]
        dry_run = options['dry_run']
        force = options['force']

        queryset = Match.objects.filter(
            status='SCHEDULED',
            utc_date__gt=now,
            utc_date__lte=now + timedelta(minutes=lookahead),
        ).select_related('competition', 'home_team', 'away_team').order_by('utc_date')

        competitions = options.get('competitions')
        if competitions:
            codes = [c.strip() for c in competitions.split(',') if c.strip()]
            queryset = queryset.filter(competition__code__in=codes)

        season = options.get('season')
        if season is not None:
            queryset = queryset.filter(season=season)

        existing = set(
            ForecastSnapshot.objects.filter(match__in=queryset)
            .values_list('match_id', 'engine')
        )

        created_snapshots = 0
        created_rows = 0
        skipped_started = 0
        skipped_exists = 0

        for match in queryset:
            # LEAKAGE FENCE (spec): re-verify inside the loop, right before
            # writing -- kickoff may have passed while earlier matches ran.
            if match.utc_date <= timezone.now():
                skipped_started += 1
                continue

            for engine in engines:
                if not force and (match.id, engine) in existing:
                    skipped_exists += 1
                    continue

                rows = self._rows_for_engine(engine, match)
                if not rows:
                    continue

                if dry_run:
                    created_snapshots += 1
                    created_rows += len(rows)
                    continue

                # Delete-and-recreate under --force (still gated by the
                # fence above: utc_date > now is always true here).
                if force:
                    ForecastSnapshot.objects.filter(match=match, engine=engine).delete()

                minutes_to_kickoff = max(0, int((match.utc_date - timezone.now()).total_seconds() // 60))
                snapshot = ForecastSnapshot.objects.create(
                    match=match,
                    engine=engine,
                    minutes_to_kickoff=minutes_to_kickoff,
                    engine_version=self._engine_version(engine, match),
                    source_prediction=self._source_prediction(engine, match),
                    context=self._context(engine, match),
                )
                ForecastProbability.objects.bulk_create([
                    ForecastProbability(snapshot=snapshot, **row) for row in rows
                ])
                created_snapshots += 1
                created_rows += len(rows)

        self.stdout.write(
            f"snapshot_forecasts: {created_snapshots} snapshots / {created_rows} rows "
            f"({'would create' if dry_run else 'created'}), "
            f"{skipped_started} skipped (kickoff passed), {skipped_exists} skipped (already frozen)"
        )

    def _rows_for_engine(self, engine, match):
        if engine == 'gaussian':
            return gaussian_rows(match)
        if engine == 'ensemble':
            prediction = (
                Prediction.objects.filter(match=match).order_by('-created_at').first()
            )
            return ensemble_rows(prediction) if prediction is not None else []
        if engine == 'market':
            odds = getattr(match, 'odds_apifootball', None)
            return market_rows(odds) if odds is not None else []
        return []

    @staticmethod
    def _engine_version(engine, match):
        if engine == 'ensemble':
            prediction = Prediction.objects.filter(match=match).order_by('-created_at').first()
            return prediction.model_version if prediction is not None else None
        return None

    @staticmethod
    def _source_prediction(engine, match):
        if engine == 'ensemble':
            return Prediction.objects.filter(match=match).order_by('-created_at').first()
        return None

    def _context(self, engine, match):
        """Snapshot header context: the params_scope provenance the gaussian
        rows were assembled from (design D6: params_scope in the context so a
        score can be sliced by scope tier without schema changes)."""
        if engine == 'gaussian':
            from predictions.ml import gaussian_params

            params = gaussian_params.params_for_match(match)
            return {
                'latents': {
                    key: {
                        'params_scope': params[key]['params_scope'],
                        'mu_source': params[key].get('mu_source'),
                        'sample_size': params[key].get('sample_size'),
                    }
                    for key in ('goal_diff', 'goal_total', 'corners_total', 'shots_total')
                },
                'btts_params_scope': params['btts']['params_scope'],
            }
        if engine == 'market':
            odds = getattr(match, 'odds_apifootball', None)
            if odds is not None:
                return {'fetched_at': odds.fetched_at.isoformat() if odds.fetched_at else None}
        return {}
