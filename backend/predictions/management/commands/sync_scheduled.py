"""
Comando Django que orquesta, en cada corrida, las cuatro acciones "gated"
de sync_apifootball (fixtures/detail/standings/odds) para el season/
competitions resueltos automaticamente, sin intervencion humana
(sdd/live-match-sync). Pensado para correr en loop desde el servicio
`scheduler` de docker-compose (ver design ADR-1..ADR-4).

Despues de 'odds' corre normalize_match_odds para las mismas competitions,
asi Match.odds_data (JSON crudo) queda normalizado en MatchOddsApiFootball
en el mismo tick -- si no, el endpoint de detalle nunca ve cuotas para
partidos SCHEDULED (get_odds/get_bookmaker_odds leen de ahi, no del JSON
crudo).

Despues de eso corre sync_pre_match_lineups para el mismo season, asi los
partidos SCHEDULED proximos a arrancar reciben la alineacion confirmada de
API-Football (ver ese comando para la ventana de tiempo usada) antes del
kickoff, sin depender de una corrida manual.

Uso:
    python manage.py sync_scheduled
    python manage.py sync_scheduled --season 2024
    python manage.py sync_scheduled --dry-run
"""

import traceback

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand

from predictions.api_football import APIFootball
from predictions.management.commands.sync_apifootball import Command as SyncApifootballCommand
from predictions.models import ApiFootballSyncState

# Allowlist cerrado de acciones que sync_scheduled corre en cada tick, en
# este orden exacto (spec: "Fixed Action Allowlist and Order"). NUNCA
# agregar team_stats/coachs/venue/headtohead/players/topstats/full aca --
# no son quota-safe para correr sin supervision cada SYNC_INTERVAL_SECONDS.
SCHEDULED_ACTIONS = ('fixtures', 'detail', 'standings', 'odds')


class Command(BaseCommand):
    help = "Corre fixtures/detail/standings/odds en orden para el season/competitions resueltos (design ADR-1..ADR-3)"

    def add_arguments(self, parser):
        parser.add_argument(
            '--season',
            type=int,
            default=None,
            help='Override de settings.SYNC_SEASON para esta corrida',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            default=False,
            help='Forwarded a cada accion (no escribe en la base de datos)',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']

        season = self._resolve_season(options.get('season'))
        if season is None:
            self.stderr.write(self.style.ERROR(
                "SYNC_SEASON is not set (and --season was not provided, or "
                "neither is a valid integer); skipping this tick."
            ))
            return

        competitions = self._resolve_competitions(season)
        if not competitions:
            self.stderr.write(self.style.ERROR(
                f"No competitions resolved for season {season} "
                f"(ApiFootballSyncState phase='fixtures'); skipping this tick."
            ))
            return

        self.stdout.write(f"sync_scheduled: season={season} competitions={competitions}")

        cmd = SyncApifootballCommand()
        cmd.api = APIFootball()

        seasons = [season]
        for action in SCHEDULED_ACTIONS:
            run_action = getattr(cmd, f'run_{action}')
            try:
                run_action(
                    competitions=competitions, seasons=seasons,
                    resume=False, dry_run=dry_run, matchday=None,
                )
            except Exception:
                self.stderr.write(self.style.ERROR(
                    f"sync_scheduled: '{action}' raised an unexpected "
                    f"exception, continuing to the next action"
                ))
                self.stderr.write(traceback.format_exc())

        try:
            call_command(
                'normalize_match_odds',
                competitions=','.join(competitions),
                dry_run=dry_run,
            )
        except Exception:
            self.stderr.write(self.style.ERROR(
                "sync_scheduled: 'normalize_match_odds' raised an unexpected "
                "exception, continuing"
            ))
            self.stderr.write(traceback.format_exc())

        try:
            call_command(
                'sync_pre_match_lineups',
                competitions=','.join(competitions),
                season=season,
                dry_run=dry_run,
            )
        except Exception:
            self.stderr.write(self.style.ERROR(
                "sync_scheduled: 'sync_pre_match_lineups' raised an unexpected "
                "exception, continuing"
            ))
            self.stderr.write(traceback.format_exc())

        if not dry_run:
            cmd._refresh_trends(competitions, seasons)

    def _resolve_season(self, season_override):
        if season_override is not None:
            return season_override

        raw = settings.SYNC_SEASON
        if raw is None:
            return None
        try:
            return int(raw)
        except (TypeError, ValueError):
            return None

    def _resolve_competitions(self, season):
        """Competitions with an ApiFootballSyncState(phase='fixtures') row
        for this season -- deliberately NOT filtered by `coverage_ok`/
        `status` (design ADR-1: fixtures/standings/odds still work without
        statistics coverage, and halted_budget/not_started are exactly the
        pairs to retry)."""
        codes = ApiFootballSyncState.objects.filter(
            phase='fixtures', season=season,
        ).select_related('competition').values_list('competition__code', flat=True).distinct()
        return sorted(codes)
