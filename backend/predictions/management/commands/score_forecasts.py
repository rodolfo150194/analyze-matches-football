"""
Resolve forecast outcomes (forecast-accuracy-tracking, change A) -- level 1
of the two-level scoring design: in-place resolution of
`ForecastProbability.outcome` from FINISHED match facts. There is no
separate per-row score table: the Brier contribution `(probability -
outcome)^2` is aggregateable in SQL and does not need materializing.

`probability` is NEVER touched (spec, tested); `outcome` is derived from
the match result, so recomputing after a data correction is correcting,
not falsifying. `--rescore` recomputes already-scored rows too (e.g. after
a score/stat fix); without it, only `pending` rows are processed.

Void rules: a row whose market can't be resolved from the match's facts
(no result, or the stat the market needs is missing) becomes
`void_no_result` / `void_missing_stat` -- it is excluded from aggregates,
never scored as a miss.

Usage:
    python manage.py score_forecasts
    python manage.py score_forecasts --competitions PL --rescore
"""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from predictions.ml.forecast_scoring import resolve_outcome
from predictions.models import ForecastProbability, ForecastSnapshot, Match

SCORE_BACKFILL_DAYS = 14  # how far back a normal tick resolves (cheap: only pending rows)


def match_facts(match: Match) -> dict:
    """The facts dict the pure scorer consumes, from a FINISHED match."""
    return {
        'result': match.result,
        'both_teams_scored': match.both_teams_scored,
        'total_goals': match.total_goals,
        'total_corners': (
            match.corners_home + match.corners_away
            if match.corners_home is not None and match.corners_away is not None
            else None
        ),
        'total_shots': (
            match.shots_home + match.shots_away
            if match.shots_home is not None and match.shots_away is not None
            else None
        ),
        'goal_diff': (
            match.home_score - match.away_score
            if match.home_score is not None and match.away_score is not None
            else None
        ),
    }


class Command(BaseCommand):
    help = 'Resuelve outcome de ForecastProbability desde partidos FINISHED (nivel 1 de scoring)'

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
            help='Filtrar snapshots por season',
        )
        parser.add_argument(
            '--rescore',
            action='store_true',
            default=False,
            help='Re-resolver filas ya resueltas (tras una correccion de datos)',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            default=False,
            help='No escribir, solo contar lo que se resolveria',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        rescore = options['rescore']

        # Resolve snapshots whose match has FINISHED within the backfill
        # window (cheap tick default) OR any FINISHED match under --rescore.
        finished_before = timezone.now() - timedelta(days=SCORE_BACKFILL_DAYS)
        snapshots = ForecastSnapshot.objects.filter(
            match__status='FINISHED',
            match__utc_date__lte=timezone.now(),
        ).select_related('match').order_by('match__utc_date')
        if not rescore:
            snapshots = snapshots.filter(match__utc_date__gte=finished_before)

        competitions = options.get('competitions')
        if competitions:
            codes = [c.strip() for c in competitions.split(',') if c.strip()]
            snapshots = snapshots.filter(match__competition__code__in=codes)

        season = options.get('season')
        if season is not None:
            snapshots = snapshots.filter(match__season=season)

        rows_qs = ForecastProbability.objects.filter(snapshot__in=snapshots)
        if not rescore:
            rows_qs = rows_qs.filter(resolution_status='pending')

        scored = 0
        voided = 0
        now = timezone.now()

        for row in rows_qs.iterator(chunk_size=500):
            facts = match_facts(row.snapshot.match)
            outcome = resolve_outcome(row.market_key, row.selection, row.line, facts)

            if outcome is None:
                status = 'void_missing_stat' if row.snapshot.match.result is not None else 'void_no_result'
            else:
                status = 'scored'

            if dry_run:
                if outcome is not None:
                    scored += 1
                else:
                    voided += 1
                continue

            row.outcome = outcome
            row.resolution_status = status
            row.resolved_at = now
            row.save(update_fields=['outcome', 'resolution_status', 'resolved_at'])

            if outcome is not None:
                scored += 1
            else:
                voided += 1

        self.stdout.write(
            f"score_forecasts: {scored} scored, {voided} voided "
            f"({'would resolve' if dry_run else 'resolved'})"
        )
