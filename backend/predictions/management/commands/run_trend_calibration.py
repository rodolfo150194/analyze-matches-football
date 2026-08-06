"""
Internal command to run the trend-calibration backtest for an ImportJob.

Wraps `backtest_trends` (walk-forward lift report + optional confidence-level
sweep) as a single tracked background job, reusing `ImportJob` +
`LogCapturingStringIO` — the same pattern as `run_full_sync.py`
(sdd/data-sync-button). Calibration parameters come from `job.params` (JSON),
set by the authenticated web trigger (sdd/trend-calibration-web):

    start_date    required, YYYY-MM-DD
    end_date      required, YYYY-MM-DD
    competitions  optional CSV (default: all)
    markets       optional CSV (default: all)
    threshold     optional float (default: TREND_THRESHOLD)
    min_events    optional int
    levels        optional CSV of confidence-level candidates
    min_matches   optional int
    persist       optional bool — when true passes BOTH --persist and
                  --confirm so TrendCalibrationParams is upserted; report-only
                  otherwise (the dry-run guard in backtest_trends requires both).

Progress is a single phase (0 → 100); cancel is honored only before the phase
starts (a running backtest is one indivisible phase, same "cancel between
phases" semantics as run_full_sync). The command never raises: unexpected
errors end the job `failed` with `error_message`; per-phase failures are
reported as `[FASE FALLIDA]` log lines and the flow continues.
"""

import contextlib
import json
import traceback

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone

from predictions.management.commands.run_import_job import LogCapturingStringIO
from predictions.models import ImportJob

_PASS_THROUGH_CSV = ('competitions', 'markets', 'levels')
_PASS_THROUGH_NUMERIC = ('threshold', 'min_events', 'min_matches')


def _backtest_kwargs(params):
    """Map stored JSON params onto `backtest_trends` call_command kwargs.

    Only present values are forwarded so `backtest_trends`'s own defaults
    apply; `competitions`/`markets`/`levels` pass through as CSV strings (the
    command splits them). `persist` gates both --persist and --confirm.
    """
    kwargs = {
        'start_date': params['start_date'],
        'end_date': params['end_date'],
        'json': True,
    }
    for key in _PASS_THROUGH_CSV:
        if params.get(key):
            kwargs[key] = params[key]
    for key in _PASS_THROUGH_NUMERIC:
        if params.get(key) is not None:
            kwargs[key] = params[key]
    if params.get('persist'):
        kwargs['persist'] = True
        kwargs['confirm'] = True
    return kwargs


def _extract_json_report(captured_output):
    """Pulls the JSON line out of captured stdout; `None` if absent (e.g. `call_command` mocked in tests)."""
    for line in captured_output.splitlines():
        line = line.strip()
        if not line.startswith('{'):
            continue
        try:
            json.loads(line)
        except ValueError:
            continue
        return line
    return None


class Command(BaseCommand):
    help = 'Internal: run the trend-calibration backtest for an ImportJob (web trigger)'

    def add_arguments(self, parser):
        parser.add_argument('--job-id', type=int, required=True)

    def handle(self, *args, **options):
        job_id = options['job_id']
        job = ImportJob.objects.get(pk=job_id)

        job.status = 'running'
        job.started_at = timezone.now()
        job.error_message = None
        job.save(update_fields=['status', 'started_at', 'error_message'])

        captured = LogCapturingStringIO(job_id)
        try:
            params = job.params or {}
            missing = [k for k in ('start_date', 'end_date') if not params.get(k)]
            if missing:
                raise ValueError(
                    f'Faltan parámetros requeridos en job.params: {", ".join(missing)}'
                )

            if ImportJob.objects.filter(pk=job.pk, cancel_requested=True).exists():
                job.update_progress(0, 'Cancelado por el usuario')
                job.status = 'cancelled'
                captured.write('\n=== Cancelado por el usuario ===\n')
            else:
                job.update_progress(50, 'Ejecutando backtest_trends…')
                captured.write('\n=== backtest_trends ===\n')
                with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured):
                    call_command('backtest_trends', **_backtest_kwargs(params))
                job.result_counts = _extract_json_report(captured.getvalue())
                job.update_progress(100, 'Completado')
                job.status = 'completed'
                captured.write('\n=== Calibración completada ===\n')
        except Exception as exc:
            job.status = 'failed'
            job.error_message = str(exc)
            captured.write(f'\n[ERROR GLOBAL] {traceback.format_exc()}\n')
        finally:
            captured.close()
            job.completed_at = timezone.now()
            job.save(update_fields=['status', 'completed_at', 'error_message', 'result_counts'])
