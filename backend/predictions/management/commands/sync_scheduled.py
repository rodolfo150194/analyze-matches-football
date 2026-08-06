"""
Comando Django que orquesta, en cada corrida, las acciones "gated" de
sync_apifootball (fixtures/detail/standings/odds/injuries) para el season/
competitions resueltos automaticamente, sin intervencion humana
(sdd/live-match-sync; 'injuries' sumado por sdd/match-injuries-panel).
Pensado para correr en loop desde el servicio `scheduler` de docker-compose
(ver design ADR-1..ADR-4).

Despues de 'odds' corre, en orden, normalize_match_odds -> normalize_match_
events -> normalize_match_lineups -> normalize_match_players para las
mismas competitions (sdd/player-stat-sync-coverage). El orden es
obligatorio: lineups necesita los MatchIncident que crea events, y players
solo ACTUALIZA las filas de MatchPlayerStats que crea lineups. Cada
comando corre aislado (una excepcion no aborta el tick ni bloquea a los
demas ni a _refresh_trends). normalize_match_players recibe ademas
--since-days=settings.NORMALIZE_PLAYERS_LOOKBACK_DAYS para acotar la
ventana en la corrida recurrente (el backfill manual no pasa este flag,
ver BACKFILL_RUNBOOK.md).

Despues de eso corre sync_pre_match_lineups para el mismo season, asi los
partidos SCHEDULED proximos a arrancar reciben la alineacion confirmada de
API-Football (ver ese comando para la ventana de tiempo usada) antes del
kickoff, sin depender de una corrida manual.

Por ultimo corren snapshot_forecasts + score_forecasts (forecast-accuracy-
tracking, change A): congelar las probabilidades pre-kickoff de los
partidos proximos a arrancar y resolver el outcome de los ya terminados.
NO son acciones del allowlist `SCHEDULED_ACTIONS` (linea 49) a proposito:
esa lista gobierna acciones consumidoras de cuota de API-Football, mientras
que el snapshot/scoring es DB+CPU puro (params_for_match ~12 queries por
partido + get_advanced_stats que escanea historia). Van aca, junto a
sync_pre_match_lineups y _refresh_trends, aislados por try/except via
`_run_normalizer`, para que una excepcion no aborte el tick.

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
# 'injuries' entra porque su queryset esta acotado por
# INJURIES_LOOKAHEAD_DAYS + INJURIES_REFRESH_TTL_HOURS (~1 req por fixture
# cercano a kickoff por TTL, sdd/match-injuries-panel design D4), no porque
# la lista de acciones permitidas se haya abierto.
SCHEDULED_ACTIONS = ('fixtures', 'detail', 'standings', 'odds', 'injuries')


class Command(BaseCommand):
    help = "Corre fixtures/detail/standings/odds/injuries en orden para el season/competitions resueltos (design ADR-1..ADR-3)"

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

        comps = ','.join(competitions)
        self._run_normalizer('normalize_match_odds', competitions=comps, dry_run=dry_run)
        # normalize_match_injuries no depende de MatchIncident (a diferencia
        # de events/lineups/players), asi que va aca sin afectar el bloque
        # de orden obligatorio de abajo (sdd/match-injuries-panel design D4).
        self._run_normalizer('normalize_match_injuries', competitions=comps, dry_run=dry_run)
        # Orden obligatorio: lineups necesita los MatchIncident que crea
        # events, y players solo ACTUALIZA las filas que crea lineups.
        self._run_normalizer('normalize_match_events', competitions=comps, dry_run=dry_run)
        self._run_normalizer('normalize_match_lineups', competitions=comps, dry_run=dry_run)
        self._run_normalizer(
            'normalize_match_players', competitions=comps, dry_run=dry_run,
            since_days=settings.NORMALIZE_PLAYERS_LOOKBACK_DAYS,
        )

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
            # DB+CPU pure (no API-Football quota): freeze pre-kickoff forecasts
            # and resolve finished outcomes every tick (change A). They run
            # inside the `if not dry_run` block on purpose -- dry-run must
            # not write snapshots, and the chain kwargs invariant holds
            # (every call receives dry_run, see SyncScheduledNormalizerChainTest).
            self._run_normalizer(
                'snapshot_forecasts', competitions=','.join(competitions),
                season=season, dry_run=dry_run,
            )
            self._run_normalizer(
                'score_forecasts', competitions=','.join(competitions),
                season=season, dry_run=dry_run,
            )

    def _run_normalizer(self, name, **kwargs):
        """call_command aislado: una excepcion no aborta el tick."""
        try:
            call_command(name, **kwargs)
        except Exception:
            self.stderr.write(self.style.ERROR(
                f"sync_scheduled: '{name}' raised an unexpected exception, continuing"
            ))
            self.stderr.write(traceback.format_exc())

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
