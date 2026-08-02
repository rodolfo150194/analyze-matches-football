"""
Internal command to run the complete data-update flow for an ImportJob.

Orchestrates, in a single tracked job (design ADR-3 of sdd/data-sync-button):

    sync_scheduled --season <s>   for each season in job.seasons (CSV)
    complement_sofascore --seasons <csv>
    calculate_stats

`sync_scheduled` itself runs fixtures/detail/standings/odds/injuries plus the
normalizers and `_refresh_trends`, so this covers the same ground as
`backend/sync_up_to_date_worker.ps1` (the canonical "full flow") plus the
TeamStats calculation the frontend team/table pages read.

Progress is phase-based (ADR-4): each season's `sync_scheduled` is one phase,
then complement_sofascore, then calculate_stats. Logs stream into the job via
`LogCapturingStringIO` (reused from run_import_job.py). Cancel is honored
between phases only. A phase exception is logged and the flow continues; the
command itself never raises (the job ends `failed` with `error_message` only on
unexpected orchestration errors).

Run manually on the server (e.g. via SSH) with no `--job-id` to update
everything: the command creates its own `ImportJob` using the default
sync seasons. Pass `--job-id` only to resume/track a job created elsewhere
(e.g. manage.py shell).
"""

import contextlib
import traceback

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone

from predictions.management.commands.run_import_job import LogCapturingStringIO
from predictions.models import ImportJob


def _default_sync_seasons():
    """Seasons for a fresh full-sync job (secure-sync-endpoint, ADR-4).

    Mirrors `sync_up_to_date_worker.ps1`: `settings.SYNC_SEASON` may be a
    comma-separated list (e.g. "2025,2026"), and the current year is always
    included when it differs, so "update everything" actually covers every
    season the sync supports -- not just the configured one. Falls back to
    the current year when SYNC_SEASON is unset/invalid.
    """
    now_year = timezone.now().year
    seasons = []
    configured = getattr(settings, 'SYNC_SEASON', None)
    if configured:
        for chunk in str(configured).split(','):
            chunk = chunk.strip()
            try:
                season = int(chunk)
            except (TypeError, ValueError):
                continue
            if season not in seasons:
                seasons.append(season)
    if now_year not in seasons:
        seasons.append(now_year)
    return sorted(seasons)


class Command(BaseCommand):
    help = 'Internal: run the complete data-update flow for an ImportJob (sync_scheduled + complement_sofascore + calculate_stats)'

    def add_arguments(self, parser):
        parser.add_argument('--job-id', type=int, required=False, default=None)

    def _resolve_seasons(self, job):
        """Seasons stored on the job as CSV, deduplicated, ascending."""
        seen, out = set(), []
        for chunk in (job.seasons or '').split(','):
            chunk = chunk.strip()
            if not chunk:
                continue
            try:
                season = int(chunk)
            except (TypeError, ValueError):
                continue
            if season not in seen:
                seen.add(season)
                out.append(season)
        return sorted(out)

    def _build_phases(self, seasons):
        """[(label, callable), ...] — one sync_scheduled per season, then
        complement_sofascore, then calculate_stats (ADR-3)."""
        phases = []
        for season in seasons:
            phases.append((
                f'sync_scheduled --season {season}',
                lambda s=season: call_command('sync_scheduled', season=s),
            ))
        if seasons:
            csv = ','.join(str(s) for s in seasons)
            phases.append((
                f'complement_sofascore --seasons {csv}',
                lambda c=csv: call_command('complement_sofascore', seasons=c),
            ))
            phases.append((
                'calculate_stats',
                lambda c=csv: call_command('calculate_stats', seasons=c),
            ))
        return phases

    def handle(self, *args, **options):
        job_id = options['job_id']
        if job_id is None:
            seasons = _default_sync_seasons()
            job = ImportJob.objects.create(
                competitions='',
                seasons=','.join(str(s) for s in seasons),
            )
        else:
            job = ImportJob.objects.get(pk=job_id)

        job.status = 'running'
        job.started_at = timezone.now()
        job.error_message = None
        job.save(update_fields=['status', 'started_at', 'error_message'])

        captured = LogCapturingStringIO(job_id)
        try:
            with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured):
                seasons = self._resolve_seasons(job)
                phases = self._build_phases(seasons)
                total = len(phases)
                cancelled = False
                percent = 0

                if total == 0:
                    # No resolvable seasons: nothing to run. Fail loudly rather
                    # than vacuously "completing" at 100%.
                    raise ValueError(
                        'No seasons resolvable from job.seasons - refusing to run empty flow'
                    )

                for index, (label, run) in enumerate(phases, start=1):
                    if ImportJob.objects.filter(pk=job.pk, cancel_requested=True).exists():
                        cancelled = True
                        break

                    percent = int(((index - 1) / total) * 100) if total else 0
                    job.update_progress(percent, label)
                    captured.write(f"\n=== {label} ===\n")
                    try:
                        run()
                    except Exception:
                        captured.write(
                            f"[FASE FALLIDA] {label}\n{traceback.format_exc()}\n"
                        )

                if cancelled:
                    # Keep the progress reached so far (do not reset to 0): the
                    # dock shows where the flow stopped, not a fake 0%.
                    job.update_progress(percent, 'Cancelado por el usuario')
                    job.status = 'cancelled'
                    captured.write('\n=== Cancelado por el usuario ===\n')
                else:
                    job.update_progress(100, 'Completado')
                    job.status = 'completed'
                    captured.write('\n=== Flujo completo finalizado ===\n')
        except Exception as exc:
            job.status = 'failed'
            job.error_message = str(exc)
            captured.write(f"\n[ERROR GLOBAL] {traceback.format_exc()}\n")
        finally:
            captured.close()
            job.completed_at = timezone.now()
            job.save(update_fields=['status', 'completed_at', 'error_message'])
