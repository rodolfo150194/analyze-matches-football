"""
Daily maintenance cadence (prediction-pipeline-automation, change C): the
commands that should run on a slower rhythm than `sync_scheduled`'s 15-min
tick, each isolated so one failure never blocks the rest.

Cadence matrix (plan change C -- the human gates stay MANUAL by design):

| Command | Automated | Note |
|---|---|---|
| `predict` | YES | `model_store.live_model_path()` fails closed without a promoted model |
| `calculate_poisson_params` | YES | only reads FINISHED matches; `--force` stays opt-in |
| `update_elo_ratings` (change B) | YES | incremental after each new FINISHED |
| `calculate_team_stats` | YES | today only runs inside manual `run_full_sync` |
| `calibrate_market_params` | YES, weekly | idempotent, `--min-sample` gate |
| `report_forecast_accuracy --persist` | YES, weekly | append-only ForecastScoreRun (change A) |
| `train_models` | NO | no automated gate yet |
| `promote_model` / `compare_models` | NEVER | intentional human gate (`--forced`+reason) |
| `backtest_trends --persist` | NEVER | `--confirm` explicit is design, not accident |

`--weekly` (or the WDAY gate when run from cron) also runs the weekly
commands. Runs `predict` for the current SYNC_SEASON's competitions and
every FINISHED-driven recompute for ALL competitions present in the DB --
a competition without `ApiFootballSyncState` still gets poisson/elo/stats
if it has matches.

Usage (docker-compose `scheduler-daily` service):
    python manage.py scheduler_daily
    python manage.py scheduler_daily --weekly
"""

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import connection

from predictions.models import Competition


class Command(BaseCommand):
    help = 'Cadencia diaria: predict + poisson + elo + team_stats; --weekly agrega calibrate/report'

    def add_arguments(self, parser):
        parser.add_argument(
            '--weekly',
            action='store_true',
            default=False,
            help='Ademas correr los pasos semanales (calibrate_market_params + report_forecast_accuracy --persist)',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            default=False,
            help='No escribir: solo predecir que se correria',
        )

    def handle(self, *args, **options):
        weekly = options['weekly']
        dry_run = options['dry_run']

        competition_codes = list(
            Competition.objects.exclude(api_football_id__isnull=True)
            .values_list('code', flat=True)
        )
        if not competition_codes:
            self.stdout.write('scheduler_daily: no competitions; nothing to do')
            return

        comps = ','.join(competition_codes)

        # Daily cadence. Each in its own try/except -- one failure must not
        # block the rest (same isolation rule as sync_scheduled).
        self._run('predict', dry_run=dry_run, competitions=comps)
        self._run('calculate_poisson_params', dry_run=dry_run, competitions=comps)
        self._run('update_elo_ratings', dry_run=dry_run)
        self._run('calculate_team_stats', dry_run=dry_run, competitions=comps)

        if weekly:
            # calibrate_market_params takes a SINGLE --competition (required)
            # and has no --dry-run; run it per competition, idempotent with
            # its --min-sample gate. report_forecast_accuracy --persist is
            # append-only (change A) -- a weekly run keeps history clean.
            for code in competition_codes:
                self._run('calibrate_market_params', dry_run=dry_run, competition=code)
            self._run('report_forecast_accuracy', dry_run=dry_run, persist=not dry_run)

    def _run(self, name, dry_run, **kwargs):
        """call_command aislado: una excepcion no aborta la cadencia.

        Commands without a `--dry-run` flag (e.g. calibrate_market_params)
        are skipped entirely under --dry-run -- never invoked with an
        unknown kwarg."""
        if dry_run:
            self.stdout.write(f"scheduler_daily: [dry-run] would run {name} {kwargs}")
            return
        try:
            call_command(name, **kwargs)
        except Exception:
            import traceback
            self.stderr.write(self.style.ERROR(
                f"scheduler_daily: '{name}' raised an unexpected exception, continuing"
            ))
            self.stderr.write(traceback.format_exc())
