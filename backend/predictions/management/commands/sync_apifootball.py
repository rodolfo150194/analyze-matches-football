"""
Comando Django para sincronizar los datos base desde API-Football (rebuild
descrito en apifootball-base-restructure, design ADR-4).

Uso:
    python manage.py sync_apifootball leagues --seasons 2023,2024
    python manage.py sync_apifootball fixtures --seasons 2023,2024 --resume
    python manage.py sync_apifootball detail --seasons 2024
    python manage.py sync_apifootball standings --seasons 2024
    python manage.py sync_apifootball players --seasons 2024
    python manage.py sync_apifootball topstats --seasons 2024
    python manage.py sync_apifootball team_stats --seasons 2024
    python manage.py sync_apifootball odds --seasons 2024
    python manage.py sync_apifootball coachs --seasons 2024
    python manage.py sync_apifootball venue --seasons 2024
    python manage.py sync_apifootball headtohead --seasons 2024
    python manage.py sync_apifootball full --seasons 2024

`leagues` (PR3a), `fixtures` (upsert de Match/Team, PR3b), `detail` (stats/
eventos/lineups, PR4a/b), `standings` (clasificacion oficial), `players`
(identidad + stats de temporada, reemplaza la dependencia de Transfermarkt/
FBRef/SofaScore para Player/PlayerStats), `topstats` (rankings top-20 de
goleadores/asistencias/amarillas/rojas via /players/top*, mismo upsert de
Player/PlayerStats que `players` pero sin paginar, ver run_topstats),
`team_stats` (agregados W/D/L/
goles/clean-sheets desde /teams/statistics, directo de la API en vez de
recalculados localmente desde Match), `odds` (cuotas pre-partido crudas
via /odds, roadmap gap #5 -- guardadas sin normalizar en Match.odds_data,
ver docstring de run_odds), `coachs` (cuerpo tecnico via /coachs, roadmap
gap #7 -- un Coach row por equipo con `tenure_start_date`, el dato que
habilita a futuro una feature de "new manager bounce" / rebote de
rendimiento tras cambio de DT; ver docstring de run_coachs), `venue`
(roadmap gap #6 -- estadio home de cada equipo via /teams (no /venues,
ver docstring de get_team_venue), guardado en los campos `venue_*` de
Team: address/city/capacity/surface/image, habilita una feature de
ventaja de local mas fina que el string `Match.venue`), `headtohead`
(historial COMPLETO de enfrentamientos directos via /fixtures/headtohead,
pedido a la API en vez de calculado localmente desde Match -- ver
docstring de run_headtohead sobre por que: el ya eliminado
calculate_head_to_head.py solo veia lo que esta DB ya habia importado,
esta accion trae el historial oficial completo aunque abarque
temporadas/competiciones nunca sincronizadas aca) y `full`
(PR4d, composicion secuencial de las once fases anteriores en ese mismo
orden -- las primeras ocho en el orden original, `coachs`/`venue`/
`headtohead` agregadas al final 2026-07-23, ver run_full) ya estan
disponibles; `--resume`/`--dry-run` reales para
`detail` (incluyendo manejo de `DailyQuotaExhausted` a mitad de loop) ya
estan implementados (PR4c, ver docstring de run_detail); `--resume`/
`--dry-run` para `fixtures` quedan para PR3c.

`team_stats` solo llena el subconjunto de TeamStats que /teams/statistics
reporta (ver APIFootball.parse_team_statistics). xG, form_points/
form_goals_for/form_goals_against y btts_count/over_25_count siguen sin
tocarse acá -- son responsabilidad de `calculate_team_stats` (comando
separado, calcula esos campos desde los Match guardados localmente). Correr
`calculate_team_stats --force` después de `team_stats` PISA los campos que
`team_stats` acaba de escribir (recalcula todo desde cero); si querés
combinar ambas fuentes, corré `team_stats` DESPUÉS de `calculate_team_stats`.
"""

import json
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone

from predictions.api.services import refresh_team_trends
from predictions.api_football import APIFootball, DailyQuotaExhausted
from predictions.models import ApiFootballSyncState, Coach, Competition, HeadToHead, Match, Player, PlayerStats, Standing, Team, TeamStats


# `/odds` (confirmado con el usuario 2026-07-23) solo devuelve cuotas
# PRE-partido -- los bookmakers dejan de listar el evento apenas arranca, asi
# que no hay retencion historica: pedir odds para un FINISHED viejo devuelve
# 0 bookmakers de forma consistente (visto en vivo en CL 2024, temporada ya
# cerrada) y quema quota diaria sin ninguna chance real de dato util. Un
# FINISHED muy reciente todavia puede tener el snapshot pre-partido si el
# sync lo alcanza a pedir dentro de esta ventana.
ODDS_FINISHED_LOOKBACK_DAYS = 3

# Bookmakers publican cuotas cerca del kickoff, no meses antes: el primer
# intento de odds para un SCHEDULED lejano suele volver vacio (odds_data
# None) y, sin retry, ese partido queda marcado "sincronizado" para siempre
# sin cuotas reales (visto en produccion 2026-08-02: 3958/3960 SCHEDULED
# con odds_synced_at pero solo 44 con odds_data). Mismo patron TTL que
# INJURIES_LOOKAHEAD_DAYS/INJURIES_REFRESH_TTL_HOURS: reintentar solo
# dentro de esta ventana antes del kickoff, para no quemar quota en
# fixtures lejanos que todavia no tienen chance real de tener cuotas.
ODDS_LOOKAHEAD_DAYS = 3
ODDS_REFRESH_TTL_HOURS = 6

# `injuries` (sdd/match-injuries-panel design D2): unlike `odds`, FINISHED
# matches are already covered by `run_detail`'s per-match
# get_fixture_injuries call, so this action is scoped to SCHEDULED fixtures
# only. An unbounded SCHEDULED backlog is ~4000 fixtures months out where
# the endpoint provably returns nothing yet, so the pending queryset is
# bounded to a lookahead window and re-fetched on a TTL inside that window
# (absences change daily pre-kickoff).
INJURIES_LOOKAHEAD_DAYS = 3
INJURIES_REFRESH_TTL_HOURS = 6

# API-Football fixture status short codes (`fixture.status.short`) mapped
# onto Match.STATUS_CHOICES (tasks 3.7/3.8, PR3b). No existing mapping was
# found anywhere in the codebase before this batch (checked futbol_predictions/
# and onesitestats/). Codes not present here fall back to 'SCHEDULED' with
# a logged warning -- the command must never crash on an unrecognized status.
FIXTURE_STATUS_MAP = {
    'TBD': 'SCHEDULED',
    'NS': 'SCHEDULED',
    '1H': 'IN_PLAY',
    'HT': 'IN_PLAY',
    '2H': 'IN_PLAY',
    'ET': 'IN_PLAY',
    'BT': 'IN_PLAY',
    'P': 'IN_PLAY',
    'SUSP': 'IN_PLAY',
    'INT': 'IN_PLAY',
    'LIVE': 'IN_PLAY',
    'FT': 'FINISHED',
    'AET': 'FINISHED',
    'PEN': 'FINISHED',
    'AWD': 'FINISHED',
    'WO': 'FINISHED',
    'PST': 'POSTPONED',
    'CANC': 'CANCELLED',
    'ABD': 'CANCELLED',
}


class Command(BaseCommand):
    help = 'Sincroniza datos base desde API-Football (leagues/fixtures/detail/full)'

    def add_arguments(self, parser):
        parser.add_argument(
            'action',
            choices=['leagues', 'fixtures', 'detail', 'standings', 'players', 'topstats', 'team_stats', 'odds', 'coachs', 'venue', 'headtohead', 'injuries', 'full'],
            help='Accion a ejecutar',
        )
        parser.add_argument(
            '--competitions',
            type=str,
            default=None,
            help='Codigos de competicion separados por coma (default: todos los de LEAGUE_MAP)',
        )
        parser.add_argument(
            '--seasons',
            type=str,
            default=None,
            help='Temporadas separadas por coma (ej: 2023,2024). Requerido para leagues/fixtures.',
        )
        parser.add_argument(
            '--resume',
            action='store_true',
            default=False,
            help='Omitir pares competicion+temporada ya completados segun checkpoint',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            default=False,
            help='No escribir en la base de datos, solo mostrar lo que se haria',
        )
        parser.add_argument(
            '--matchday',
            type=int,
            default=None,
            help='Restringe a una fecha/jornada puntual (solo usado por `detail`, util para probar en chico)',
        )

    def handle(self, *args, **options):
        action = options['action']

        seasons = self._parse_seasons(options.get('seasons'))
        if not seasons:
            raise CommandError(f"--seasons is required for action '{action}'")

        self.api = APIFootball()
        competitions = self._parse_competitions(options.get('competitions'))
        resume = options['resume']
        dry_run = options['dry_run']
        matchday = options.get('matchday')

        dispatch = {
            'leagues': self.run_leagues,
            'fixtures': self.run_fixtures,
            'detail': self.run_detail,
            'standings': self.run_standings,
            'players': self.run_players,
            'topstats': self.run_topstats,
            'team_stats': self.run_team_stats,
            'odds': self.run_odds,
            'coachs': self.run_coachs,
            'venue': self.run_venue,
            'headtohead': self.run_headtohead,
            'injuries': self.run_injuries,
            'full': self.run_full,
        }
        dispatch[action](competitions=competitions, seasons=seasons, resume=resume, dry_run=dry_run, matchday=matchday)

        if not dry_run:
            self._refresh_trends(competitions, seasons)

    def _refresh_trends(self, competitions, seasons):
        """Refresh TeamTrend cache for teams in competitions/seasons.
        Extracted from handle() (PR1, sdd/live-match-sync) so
        sync_scheduled can call it once per tick instead of duplicating
        this loop."""
        competition_codes = [code for code, _ in self._iter_competitions(competitions)]
        team_ids = list(
            Team.objects.filter(
                Q(home_matches__competition__code__in=competition_codes, home_matches__season__in=seasons) |
                Q(away_matches__competition__code__in=competition_codes, away_matches__season__in=seasons)
            ).distinct().values_list('id', flat=True)
        )
        refresh_team_trends(team_ids)

    def _parse_competitions(self, raw):
        if not raw:
            return list(self.api.LEAGUE_MAP.keys())
        return [code.strip() for code in raw.split(',') if code.strip()]

    def _parse_seasons(self, raw):
        if not raw:
            return []
        seasons = []
        for chunk in raw.split(','):
            chunk = chunk.strip()
            if not chunk:
                continue
            try:
                seasons.append(int(chunk))
            except ValueError:
                raise CommandError(
                    f"Invalid --seasons value: '{chunk}' is not an integer"
                )
        return seasons

    def _iter_competitions(self, competitions):
        """Yields (code, competition) for each code in `competitions` that
        is in LEAGUE_MAP and already has a Competition row. Every action
        from `detail` onward requires an existing Competition row (unlike
        `leagues`/`fixtures`, which CREATE it if missing -- different
        behavior, not covered by this helper). Codes failing either check
        are warned and skipped, never yielded.
        """
        for code in competitions:
            if code not in self.api.LEAGUE_MAP:
                self.stdout.write(self.style.WARNING(
                    f"Competition code '{code}' not found in LEAGUE_MAP, skipping"
                ))
                continue

            competition = Competition.objects.filter(code=code).first()
            if competition is None:
                self.stdout.write(self.style.WARNING(
                    f"No Competition row for '{code}' yet (run 'leagues'/"
                    f"'fixtures' first), skipping"
                ))
                continue

            yield code, competition

    def _teams_in(self, competition, season):
        """Teams with at least one Match row in this competition+season --
        the team-selection query shared by `run_team_stats`/`run_coachs`/
        `run_venue`/`run_headtohead`."""
        return Team.objects.filter(
            Q(home_matches__competition=competition, home_matches__season=season) |
            Q(away_matches__competition=competition, away_matches__season=season)
        ).distinct()

    def run_full(self, competitions=None, seasons=None, resume=False, dry_run=False, matchday=None):
        """`full` action (PR4d, extended 2026-07-23 to include `coachs`/
        `venue`/`headtohead`): runs the complete pipeline for the given
        competitions/seasons by calling `run_leagues`, `run_fixtures`,
        `run_detail`, `run_standings`, `run_players`, `run_topstats`,
        `run_team_stats`, `run_odds`, `run_coachs`, `run_venue` and
        `run_headtohead` in that order (the first eight match the module
        docstring and the `Workflow Recommendations -> Initial Setup` steps
        in CLAUDE.md; the last three were appended at the end rather than
        interleaved so `full`'s existing behavior for the original eight
        phases is unchanged for anyone already relying on it). Each phase
        already loops internally over the full
        `competitions` x `seasons` cross product and is independently
        idempotent (re-running a completed phase is a cheap no-op or a
        pure skip, see each run_*'s own docstring) -- `full` is therefore
        a thin sequential composition with no new checkpoint state of its
        own, phase-major (all competitions/seasons for `leagues`, then all
        for `fixtures`, etc.) rather than pair-major, matching how a
        standalone re-run of any single action already behaves.

        `--resume`/`--dry-run`/`--matchday` are forwarded unchanged to
        every phase; only the phases that actually use them today (see
        each run_*'s own docstring) are affected, forwarding to the rest
        is harmless.

        DailyQuotaExhausted: every phase, including `run_detail` (PR4c),
        catches it internally and returns cleanly, leaving an
        `ApiFootballSyncState` checkpoint with `status=STATUS_HALTED_BUDGET`
        for the pair that was mid-flight when the quota ran out. Note that
        unlike the other phases (which halt only that phase and let `full`
        proceed to the next one), `run_detail`'s `except DailyQuotaExhausted`
        does a bare `return` out of the whole method -- since budget
        exhaustion is a global condition, this also stops `full` there,
        identical to what happens running `detail` standalone.
        """
        phases = (
            ('leagues', self.run_leagues),
            ('fixtures', self.run_fixtures),
            ('detail', self.run_detail),
            ('standings', self.run_standings),
            ('players', self.run_players),
            ('topstats', self.run_topstats),
            ('team_stats', self.run_team_stats),
            ('odds', self.run_odds),
            ('coachs', self.run_coachs),
            ('venue', self.run_venue),
            ('headtohead', self.run_headtohead),
            ('injuries', self.run_injuries),
        )
        for name, phase in phases:
            self.stdout.write(self.style.MIGRATE_HEADING(f"=== full: {name} ==="))
            phase(competitions=competitions, seasons=seasons, resume=resume, dry_run=dry_run, matchday=matchday)

    def run_leagues(self, competitions=None, seasons=None, resume=False, dry_run=False, matchday=None):
        """`leagues` action (tasks 3.4/3.6, review fix-pass): upsert
        Competition rows from LEAGUE_MAP (id) + get_league_info (name/
        country/type/logo, fetched live from /leagues?id=X, see
        APIFootball.get_league_info), then probe coverage per (competition,
        season) and seed/update an
        ApiFootballSyncState(phase='fixtures') checkpoint row with the result
        (design ADR-4, tasks pre-implementation decision: full season
        auto-discovery is deferred, iterate the user-supplied --seasons list
        instead).

        Match key fix (review finding #1): pre-existing Competition rows were
        seeded by the OLD football-data.org importer (import_leagues.py)
        using a DIFFERENT numbering scheme for `api_id` (e.g. PL=17) than
        API-Football's own ids (e.g. PL=39). Matching on `api_id=league_id`
        therefore never found the existing row and created a duplicate
        Competition per league. `code` (PL/PD/BL1/...) is the one identifier
        shared by both providers for the same real-world competitions, so it
        is now the match key; the new `api_football_id` field (additive
        migration 0015) carries API-Football's id without touching the
        legacy `api_id` column.

        `--dry-run` (review finding #2): when set, no Competition or
        ApiFootballSyncState rows are written; coverage is still probed (so
        the dry-run report reflects real API state) and logged instead of
        persisted.

        `--resume`: this action had NO resume support at all until now --
        every run re-fetched `/leagues?id=X` for every competition AND
        re-probed `/leagues` coverage for every (competition, season) pair,
        unconditionally, even though both are effectively static (a
        competition's name/logo/country and a season's stats coverage flag
        do not change once set). That made `full --resume` not actually
        resumable end-to-end: the `leagues` phase always ran in full even
        when only `detail`/`fixtures` needed to continue. With `--resume`:
        league info is skipped when the `Competition` row already has
        `api_football_id` set (reused as-is, mirrors how `run_fixtures`
        already reuses an existing `Competition`), and the coverage probe is
        skipped per (competition, season) pair when an
        `ApiFootballSyncState(phase='fixtures')` row already exists for it.
        """
        for code in competitions:
            if code not in self.api.LEAGUE_MAP:
                self.stdout.write(self.style.WARNING(
                    f"Competition code '{code}' not found in LEAGUE_MAP, skipping"
                ))
                continue

            league_id = self.api.LEAGUE_MAP[code]

            competition = None
            if resume:
                competition = Competition.objects.filter(
                    code=code, api_football_id__isnull=False,
                ).first()

            if competition is not None:
                self.stdout.write(
                    f"[resume] Skipping league info for {code}: already seeded"
                )
            else:
                try:
                    info = self.api.get_league_info(league_id) or {}
                except DailyQuotaExhausted:
                    self.stdout.write(self.style.WARNING(
                        f"Daily quota exhausted while fetching league info for "
                        f"{code}; halting 'leagues' sync for this run."
                    ))
                    # Same "budget exhaustion is global" pattern as the coverage
                    # check below: no season/competition context exists yet at
                    # this point to attach a checkpoint to, so a clean return is
                    # the whole story here.
                    return

                if dry_run:
                    competition = Competition.objects.filter(code=code).first()
                    self.stdout.write(
                        f"[dry-run] Would upsert Competition "
                        f"{info.get('name') or code} ({code}) -> api_football_id={league_id}"
                    )
                else:
                    competition, created = Competition.objects.update_or_create(
                        code=code,
                        defaults={
                            'api_football_id': league_id,
                            'name': info.get('name') or code,
                            'country': info.get('country_name') or '',
                            'country_code': info.get('country_code'),
                            'country_flag': info.get('country_flag'),
                            'league_type': info.get('type'),
                            'logo_url': info.get('logo'),
                        },
                    )
                    verb = 'Created' if created else 'Updated'
                    self.stdout.write(self.style.SUCCESS(f"{verb} Competition {competition.name} ({code})"))

            for season in seasons:
                if resume and ApiFootballSyncState.objects.filter(
                    competition=competition, season=season, phase='fixtures',
                ).exists():
                    self.stdout.write(
                        f"[resume] Skipping {code} {season}: coverage already probed"
                    )
                    continue

                try:
                    coverage_ok = self.api.get_league_coverage(league_id, season)
                except DailyQuotaExhausted:
                    self.stdout.write(self.style.WARNING(
                        f"Daily quota exhausted while checking coverage for "
                        f"{code} {season}; halting 'leagues' sync for this run."
                    ))
                    if not dry_run and competition is not None:
                        ApiFootballSyncState.objects.update_or_create(
                            competition=competition,
                            season=season,
                            phase='fixtures',
                            defaults={'status': ApiFootballSyncState.STATUS_HALTED_BUDGET},
                        )
                    # Budget exhaustion is a global (not per-competition)
                    # condition: any further request would fail identically,
                    # so stop the whole run cleanly (design ADR-3a/spec
                    # "Clean stop on budget exhaustion") rather than crash.
                    return

                if dry_run:
                    self.stdout.write(
                        f"[dry-run] Would check coverage for {code} {season}: coverage_ok={coverage_ok}"
                    )
                else:
                    ApiFootballSyncState.objects.update_or_create(
                        competition=competition,
                        season=season,
                        phase='fixtures',
                        defaults={'coverage_ok': coverage_ok},
                    )
                    self.stdout.write(f"  {code} {season}: coverage_ok={coverage_ok}")

    def run_fixtures(self, competitions=None, seasons=None, resume=False, dry_run=False, matchday=None):
        """`fixtures` action (tasks 3.7-3.12): for each (competition, season)
        pair, fetch fixtures via `get_fixtures_by_league_season` and upsert
        `Team` + `Match` rows, then write an
        `ApiFootballSyncState(phase='fixtures')` checkpoint.

        Match key convention: unlike `Competition` (which survives the DB
        wipe and was seeded by a different, pre-existing importer under a
        different numbering scheme -- see `run_leagues` and the PR3a
        fix-pass), `Team`/`Match` are wiped and rebuilt from API-Football as
        the base source (design ADR-1: "api_id IS the API-Football id from
        row zero"). There is no legacy-numbering collision risk for these
        two models, so `update_or_create(api_id=...)` is the correct and
        sufficient match key -- confirmed directly against
        `predictions/models.py` before writing this, not assumed.

        `fixtures` does not hard-depend on `leagues` having run first: the
        `Competition` row (needed as Match's FK) is seeded here from
        `get_league_info` if missing (one extra API request the first time
        only -- an existing row, e.g. from `leagues`, is reused as-is with
        no API call), and the `ApiFootballSyncState` checkpoint is seeded
        via `update_or_create` if missing.
        """
        for code in competitions:
            if code not in self.api.LEAGUE_MAP:
                self.stdout.write(self.style.WARNING(
                    f"Competition code '{code}' not found in LEAGUE_MAP, skipping"
                ))
                continue

            league_id = self.api.LEAGUE_MAP[code]
            competition = Competition.objects.filter(code=code).first()
            if competition is None:
                # Only hit /leagues when there is no Competition row yet --
                # `leagues` already populated it in the common case, so a
                # bare `fixtures` run shouldn't spend an extra API request
                # per invocation just to re-derive metadata it already has.
                try:
                    info = self.api.get_league_info(league_id) or {}
                except DailyQuotaExhausted:
                    self.stdout.write(self.style.WARNING(
                        f"Daily quota exhausted while fetching league info for "
                        f"{code}; halting 'fixtures' sync for this run."
                    ))
                    return

                competition = Competition.objects.create(
                    code=code,
                    api_football_id=league_id,
                    name=info.get('name') or code,
                    country=info.get('country_name') or '',
                    country_code=info.get('country_code'),
                    country_flag=info.get('country_flag'),
                    league_type=info.get('type'),
                    logo_url=info.get('logo'),
                )

            for season in seasons:
                if resume:
                    existing_state = ApiFootballSyncState.objects.filter(
                        competition=competition, season=season, phase='fixtures',
                    ).first()
                    if existing_state and existing_state.status == ApiFootballSyncState.STATUS_COMPLETED:
                        self.stdout.write(
                            f"[resume] Skipping {code} {season}: already COMPLETED"
                        )
                        continue

                fixtures = self.api.get_fixtures_by_league_season(code, season)

                if dry_run:
                    self.stdout.write(
                        f"[dry-run] Would upsert {len(fixtures)} fixtures for {code} {season}"
                    )
                    continue

                for entry in fixtures:
                    self._upsert_fixture(entry, competition, season)

                ApiFootballSyncState.objects.update_or_create(
                    competition=competition,
                    season=season,
                    phase='fixtures',
                    defaults={
                        'total_fixtures': len(fixtures),
                        'processed_fixtures': len(fixtures),
                        'status': ApiFootballSyncState.STATUS_COMPLETED,
                    },
                )

    def run_detail(self, competitions=None, seasons=None, resume=False, dry_run=False, matchday=None):
        """`detail` action (tasks 4.1-4.10, PR4a): for each (competition,
        season) pair, fetch and persist per-Match statistics for FINISHED
        matches lacking `stats_synced_at`, then write an
        `ApiFootballSyncState(phase='detail')` checkpoint (design ADR-4).

        Coverage check (tasks 4.3/4.4): reads `coverage_ok` from the
        EXISTING `ApiFootballSyncState(phase='fixtures')` row -- already set
        by `leagues` -- instead of re-probing `/leagues` (design ADR-2:
        "coverage_ok persists the coverage probe result so we do not re-hit
        /leagues on every resume"). If no such row exists yet (leagues never
        ran for this pair), defaults to covered=True (permissive fallback,
        matches ApiFootballSyncState.coverage_ok's own model default).

        Idempotency (tasks 4.7/4.8): the pending queryset filters on
        `status='FINISHED', stats_synced_at__isnull=True` -- already-synced
        matches are never re-fetched, unconditionally satisfying spec's
        "Re-run detail skips synced matches" scenario (same idempotent-by-
        construction pattern as `fixtures`'s update_or_create).

        Events/lineups/players/injuries: fetched via `get_fixture_events`/
        `get_fixture_lineups`/`get_fixture_players`/`get_fixture_injuries`
        in the SAME per-match pass as the statistics fetch, storing the raw
        payloads onto `Match.events_data`/`Match.lineups_data`/
        `Match.players_data`/`Match.injuries_data` BEFORE `stats_synced_at`
        is set -- this closes the gap between the sentinel's docstring
        ("estadisticas detalladas stats/eventos/lineups") and PR4a's
        statistics-only scope. A missing payload (client returns None) is
        stored as None and never blocks the sentinel from being set.
        `players_data`/`injuries_data` are normalized separately by
        `normalize_match_players`/`normalize_match_injuries` (mirrors how
        `lineups_data` is normalized by `normalize_match_lineups`), not
        inline here.

        `players_data`/`injuries_data` backfill: both fields were added
        AFTER most matches already had `stats_synced_at` set (synced before
        /fixtures/players and /fixtures/injuries existed in this client).
        Those matches would otherwise never get either field -- the main
        `pending` queryset below only catches unsynced matches. Two backfill
        passes (`players_backfill`, `injuries_backfill`) target already-
        synced matches missing each field and call ONLY the corresponding
        single endpoint (not re-fetching statistics/events/lineups, which
        are already correct) -- one API request per match per pass instead
        of re-running the full detail fetch.

        `--matchday`: optional, restricts ALL passes to a single
        `Match.matchday` value within the given competition+season. Meant
        for controlled rollouts/smoke-testing before running a full season
        (each match here costs up to 5 API requests in the main pass).

        `--resume` (PR4c): checked once per (competition, season) pair,
        right after the coverage check and before building the `pending`
        queryset. If an `ApiFootballSyncState(phase='detail')` row already
        exists for the pair with `status=STATUS_COMPLETED`, the ENTIRE pair
        is skipped -- both the main statistics/events/lineups/players/
        injuries pass AND the two backfill passes below. This means
        `--resume` will NOT pick up a fresh `players_data`/`injuries_data`
        backfill for a pair whose main pass already finished; run without
        `--resume` (or target that pair specifically) if you need to
        re-check backfill on an already-COMPLETED pair.

        `--dry-run` (PR4c): when set, the main pass performs NO API calls
        and NO writes -- it only reports how many matches would be
        fetched. The two backfill passes already had their own correct
        `--dry-run` handling before this and are unchanged.

        `DailyQuotaExhausted` (PR4c): any of the 5 per-match calls
        (statistics/events/lineups/players/injuries) can raise it, since
        `_make_request` checks the daily budget before every request. It
        is now caught around the main loop: matches already saved before
        the failing call keep their `stats_synced_at`, an
        `ApiFootballSyncState(phase='detail')` checkpoint is written with
        `status=STATUS_HALTED_BUDGET` and `processed_fixtures`/
        `last_fixture_id` reflecting only what was actually persisted, and
        the whole run (not just this pair) stops cleanly via `return` --
        same "budget exhaustion is global" pattern already used by
        `run_leagues`/`run_odds`/`run_standings`/`run_players`/
        `run_team_stats`. The backfill passes are unaffected by this
        try/except (they run after it, only reached if the main loop for
        that pair completed without exhausting the quota).
        """
        for code, competition in self._iter_competitions(competitions):
            for season in seasons:
                fixtures_state = ApiFootballSyncState.objects.filter(
                    competition=competition, season=season, phase='fixtures',
                ).first()
                coverage_ok = fixtures_state.coverage_ok if fixtures_state else True
                if not coverage_ok:
                    self.stdout.write(
                        f"[detail] Skipping {code} {season}: no statistics coverage"
                    )
                    continue

                if resume:
                    existing_state = ApiFootballSyncState.objects.filter(
                        competition=competition, season=season, phase='detail',
                    ).first()
                    if existing_state and existing_state.status == ApiFootballSyncState.STATUS_COMPLETED:
                        self.stdout.write(
                            f"[resume] Skipping {code} {season}: detail already COMPLETED"
                        )
                        continue

                pending = Match.objects.filter(
                    competition=competition, season=season,
                    status='FINISHED', stats_synced_at__isnull=True,
                ).select_related('home_team', 'away_team').order_by('api_id')
                if matchday is not None:
                    pending = pending.filter(matchday=matchday)

                total = pending.count()

                if dry_run:
                    self.stdout.write(
                        f"[dry-run] Would fetch detail (statistics/events/lineups/"
                        f"players/injuries) for {total} matches in {code} {season}"
                    )
                else:
                    processed = 0
                    last_fixture_id = None
                    quota_exhausted = False

                    for match in pending:
                        try:
                            statistics = self.api.get_fixture_statistics(match.api_id)
                            mapped = self.api.map_statistics_to_match_fields(statistics) or {}
                            for field, value in mapped.items():
                                setattr(match, field, value)

                            xg = self.api.extract_xg_from_statistics(statistics)
                            match.xg_home = xg.get('home_xg')
                            match.xg_away = xg.get('away_xg')

                            match.events_data = self.api.get_fixture_events(match.api_id)
                            match.lineups_data = self.api.get_fixture_lineups(match.api_id)
                            match.players_data = self.api.get_fixture_players(match.api_id)
                            match.injuries_data = self.api.get_fixture_injuries(match.api_id)
                        except DailyQuotaExhausted:
                            self.stdout.write(self.style.WARNING(
                                f"Daily quota exhausted while fetching detail for "
                                f"{code} {season}; halting 'detail' sync for this run "
                                f"({processed}/{total} matches synced this pair)."
                            ))
                            quota_exhausted = True
                            break

                        match.stats_synced_at = timezone.now()
                        match.save()

                        processed += 1
                        last_fixture_id = match.api_id

                        self.stdout.write(
                            f"  [{processed}/{total}] {code} {season} #{match.api_id}: "
                            f"{match.home_team.name} {match.home_score}-{match.away_score} "
                            f"{match.away_team.name} | shots {mapped.get('shots_home')}-"
                            f"{mapped.get('shots_away')} corners {mapped.get('corners_home')}-"
                            f"{mapped.get('corners_away')} xG {match.xg_home}-{match.xg_away}"
                        )

                    if quota_exhausted:
                        ApiFootballSyncState.objects.update_or_create(
                            competition=competition,
                            season=season,
                            phase='detail',
                            defaults={
                                'total_fixtures': total,
                                'processed_fixtures': processed,
                                'last_fixture_id': last_fixture_id,
                                'status': ApiFootballSyncState.STATUS_HALTED_BUDGET,
                            },
                        )
                        return

                    ApiFootballSyncState.objects.update_or_create(
                        competition=competition,
                        season=season,
                        phase='detail',
                        defaults={
                            'total_fixtures': total,
                            'processed_fixtures': processed,
                            'last_fixture_id': last_fixture_id,
                            'status': ApiFootballSyncState.STATUS_COMPLETED,
                        },
                    )

                players_backfill = Match.objects.filter(
                    competition=competition, season=season,
                    status='FINISHED', stats_synced_at__isnull=False,
                    players_data__isnull=True,
                ).order_by('api_id')
                if matchday is not None:
                    players_backfill = players_backfill.filter(matchday=matchday)

                injuries_backfill = Match.objects.filter(
                    competition=competition, season=season,
                    status='FINISHED', stats_synced_at__isnull=False,
                    injuries_data__isnull=True,
                ).order_by('api_id')
                if matchday is not None:
                    injuries_backfill = injuries_backfill.filter(matchday=matchday)

                backfill_total = players_backfill.count()
                injuries_backfill_total = injuries_backfill.count()
                if dry_run:
                    if backfill_total:
                        self.stdout.write(
                            f"[dry-run] Would backfill players_data for "
                            f"{backfill_total} already-synced matches in {code} {season}"
                        )
                    if injuries_backfill_total:
                        self.stdout.write(
                            f"[dry-run] Would backfill injuries_data for "
                            f"{injuries_backfill_total} already-synced matches in {code} {season}"
                        )
                    continue

                backfilled = 0
                for match in players_backfill:
                    match.players_data = self.api.get_fixture_players(match.api_id)
                    match.save(update_fields=['players_data'])
                    backfilled += 1

                if backfilled:
                    self.stdout.write(
                        f"  {code} {season}: backfilled players_data for "
                        f"{backfilled}/{backfill_total} already-synced matches"
                    )

                injuries_backfilled = 0
                for match in injuries_backfill:
                    match.injuries_data = self.api.get_fixture_injuries(match.api_id)
                    match.save(update_fields=['injuries_data'])
                    injuries_backfilled += 1

                if injuries_backfilled:
                    self.stdout.write(
                        f"  {code} {season}: backfilled injuries_data for "
                        f"{injuries_backfilled}/{injuries_backfill_total} already-synced matches"
                    )

    def run_odds(self, competitions=None, seasons=None, resume=False, dry_run=False, matchday=None):
        """`odds` action (roadmap gap #5, architecture/roadmap-api-football-
        endpoints): for each (competition, season) pair, fetch `/odds` for
        every Match lacking `odds_synced_at` and store the raw response on
        `Match.odds_data`.

        Deliberately NOT normalized into MatchOdds or a new structured model
        in this pass: `/odds` returns a variable set of bookmakers/markets
        per fixture and the exact bookmaker/market names could not be
        verified against API-Football's documentation (fetch blocked, see
        get_fixture_odds docstring). Raw storage first, structured
        normalization later once a real payload can be inspected -- same
        staged approach already used for events_data/lineups_data/
        players_data/injuries_data (raw on Match, normalized separately by
        normalize_match_*.py) before this action existed.

        Status filter (revised 2026-07-23, see ODDS_FINISHED_LOOKBACK_DAYS):
        unlike `detail` (FINISHED only, for ML training features), odds are
        useful for SCHEDULED/TIMED matches (value betting) and for FINISHED
        ones too, but only if fetched while the pre-match snapshot is still
        around -- confirmed live that a FINISHED match from a closed season
        (CL 2024) comes back with 0 bookmakers every time, since `/odds` is
        pre-match-only and bookmakers drop the listing once the event starts.
        So FINISHED matches older than `ODDS_FINISHED_LOOKBACK_DAYS` are
        skipped entirely to stop burning daily quota on requests that cannot
        return data; SCHEDULED/TIMED/IN_PLAY and recently-FINISHED matches
        are unaffected.

        A never-synced match is always attempted regardless of distance to
        kickoff (unchanged). But bookmakers only publish odds close to
        kickoff, so that first attempt often comes back empty
        (`odds_data=None`) while the match is still months out -- without a
        retry, it stays marked "synced" forever with no real odds. So a
        SCHEDULED/IN_PLAY match whose last attempt was empty is retried on
        an `ODDS_REFRESH_TTL_HOURS` cadence, but only once it's within
        `ODDS_LOOKAHEAD_DAYS` of kickoff (same bounded-retry shape as
        `run_injuries`), so far-future fixtures aren't re-attempted every
        tick for no chance of new data.

        DailyQuotaExhausted is caught per-match (one request per match, same
        risk profile as `team_stats`) and stops the whole run cleanly,
        leaving `odds_synced_at` set only on matches actually persisted --
        safe to re-run, already-synced matches are skipped via the same
        sentinel/TTL filter.
        """
        for code, competition in self._iter_competitions(competitions):
            for season in seasons:
                now = timezone.now()
                stale_cutoff = now - timedelta(days=ODDS_FINISHED_LOOKBACK_DAYS)
                lookahead_cutoff = now + timedelta(days=ODDS_LOOKAHEAD_DAYS)
                retry_cutoff = now - timedelta(hours=ODDS_REFRESH_TTL_HOURS)
                pending = Match.objects.filter(
                    competition=competition, season=season,
                ).exclude(
                    status='FINISHED', utc_date__lt=stale_cutoff,
                ).filter(
                    Q(odds_synced_at__isnull=True)
                    | Q(
                        odds_data__isnull=True,
                        odds_synced_at__lt=retry_cutoff,
                        status__in=['SCHEDULED', 'IN_PLAY'],
                        utc_date__lte=lookahead_cutoff,
                    )
                ).order_by('api_id')
                if matchday is not None:
                    pending = pending.filter(matchday=matchday)

                total = pending.count()
                if dry_run:
                    self.stdout.write(
                        f"[dry-run] Would fetch odds for {total} matches in {code} {season}"
                    )
                    continue

                processed = 0
                for match in pending:
                    try:
                        odds = self.api.get_fixture_odds(match.api_id)
                    except DailyQuotaExhausted:
                        self.stdout.write(self.style.WARNING(
                            f"Daily quota exhausted while fetching odds for "
                            f"{code} {season}; halting 'odds' sync for this run "
                            f"({processed}/{total} matches synced this pair)."
                        ))
                        return

                    match.odds_data = odds
                    match.odds_synced_at = timezone.now()
                    match.save(update_fields=['odds_data', 'odds_synced_at'])
                    processed += 1

                    bookmakers = len((odds[0].get('bookmakers') or [])) if odds else 0
                    self.stdout.write(
                        f"  [{processed}/{total}] {code} {season} #{match.api_id}: "
                        f"{bookmakers} bookmakers"
                    )

                self.stdout.write(
                    f"  {code} {season}: synced odds for {processed}/{total} matches"
                )

    def run_injuries(self, competitions=None, seasons=None, resume=False, dry_run=False, matchday=None):
        """`injuries` action (design D1/D2, sdd/match-injuries-panel): for
        each (competition, season) pair, fetch `/injuries` for every
        SCHEDULED Match inside INJURIES_LOOKAHEAD_DAYS whose
        `injuries_synced_at` is null or older than
        INJURIES_REFRESH_TTL_HOURS, storing the raw response on
        `Match.injuries_data` and stamping `injuries_synced_at`.

        Scoped to `status='SCHEDULED'` outright (design D1), unlike
        `run_odds`'s status-agnostic + stale-FINISHED exclusion: FINISHED
        matches are already covered by `run_detail`'s per-match
        get_fixture_injuries call, so a status-agnostic pass here would
        re-fetch what `detail` covers. `injuries_synced_at` means exactly
        "last `run_injuries` refresh of this SCHEDULED fixture" --
        `run_detail` never sets it.

        DailyQuotaExhausted is caught per-match (one request per match, same
        risk profile as `odds`) and stops the whole run cleanly, leaving
        `injuries_synced_at` set only on matches actually persisted -- safe
        to re-run, already-synced matches are skipped via the same TTL
        filter.
        """
        for code, competition in self._iter_competitions(competitions):
            for season in seasons:
                now = timezone.now()
                pending = Match.objects.filter(
                    competition=competition, season=season, status='SCHEDULED',
                    utc_date__gte=now, utc_date__lte=now + timedelta(days=INJURIES_LOOKAHEAD_DAYS),
                ).filter(
                    Q(injuries_synced_at__isnull=True)
                    | Q(injuries_synced_at__lt=now - timedelta(hours=INJURIES_REFRESH_TTL_HOURS))
                ).order_by('api_id')
                if matchday is not None:
                    pending = pending.filter(matchday=matchday)

                total = pending.count()
                if dry_run:
                    self.stdout.write(
                        f"[dry-run] Would fetch injuries for {total} matches in {code} {season}"
                    )
                    continue

                processed = 0
                for match in pending:
                    try:
                        injuries = self.api.get_fixture_injuries(match.api_id)
                    except DailyQuotaExhausted:
                        self.stdout.write(self.style.WARNING(
                            f"Daily quota exhausted while fetching injuries for "
                            f"{code} {season}; halting 'injuries' sync for this run "
                            f"({processed}/{total} matches synced this pair)."
                        ))
                        return

                    match.injuries_data = injuries if injuries is not None else []
                    match.injuries_synced_at = timezone.now()
                    match.save(update_fields=['injuries_data', 'injuries_synced_at'])
                    processed += 1

                    self.stdout.write(
                        f"  [{processed}/{total}] {code} {season} #{match.api_id}: "
                        f"{len(injuries) if injuries else 0} injuries"
                    )

                self.stdout.write(
                    f"  {code} {season}: synced injuries for {processed}/{total} matches"
                )

    def run_standings(self, competitions=None, seasons=None, resume=False, dry_run=False, matchday=None):
        """`standings` action: for each (competition, season) pair, fetch
        `/standings` and upsert one `Standing` row per team (rank, points,
        form, group, home/away splits). Unlike `fixtures`/`detail`, this is
        a single cheap request per (competition, season) pair, so no
        `ApiFootballSyncState` checkpoint/resume is used here -- re-running
        is idempotent via `Standing`'s own `unique_together` and safe to
        just re-run in full.

        Teams referenced in a competition's standings that have no matching
        `Team` row yet (e.g. `fixtures` never ran for that competition+
        season) are skipped with a warning rather than half-created here --
        `Team.api_id` is the match key and `fixtures` is the source of truth
        for team identity (see `_upsert_team`).
        """
        for code, competition in self._iter_competitions(competitions):
            for season in seasons:
                try:
                    raw = self.api.get_standings(code, season)
                except DailyQuotaExhausted:
                    self.stdout.write(self.style.WARNING(
                        f"Daily quota exhausted while fetching standings for "
                        f"{code} {season}; halting 'standings' sync for this run."
                    ))
                    return

                rows = self.api.parse_standings(raw)

                if dry_run:
                    self.stdout.write(
                        f"[dry-run] Would upsert {len(rows)} standings rows for {code} {season}"
                    )
                    continue

                upserted = 0
                for row in rows:
                    team = Team.objects.filter(api_id=row['team_api_id']).first()
                    if team is None:
                        self.stdout.write(self.style.WARNING(
                            f"No Team row for api_id={row['team_api_id']} "
                            f"({row['team_name']}), skipping standing row"
                        ))
                        continue
                    self._upsert_standing(team, competition, season, row)
                    upserted += 1

                self.stdout.write(
                    f"  {code} {season}: upserted {upserted}/{len(rows)} standings rows"
                )

    def _upsert_standing(self, team, competition, season, row):
        Standing.objects.update_or_create(
            team=team,
            competition=competition,
            season=season,
            defaults={
                'rank': row['rank'],
                'points': row['points'],
                'goals_diff': row['goals_diff'],
                'group_name': row['group'],
                'form': row['form'],
                'status': row['status'],
                'description': row['description'],
                'played': row['played'],
                'win': row['win'],
                'draw': row['draw'],
                'lose': row['lose'],
                'goals_for': row['goals_for'],
                'goals_against': row['goals_against'],
                'home_played': row['home_played'],
                'home_win': row['home_win'],
                'home_draw': row['home_draw'],
                'home_lose': row['home_lose'],
                'home_goals_for': row['home_goals_for'],
                'home_goals_against': row['home_goals_against'],
                'away_played': row['away_played'],
                'away_win': row['away_win'],
                'away_draw': row['away_draw'],
                'away_lose': row['away_lose'],
                'away_goals_for': row['away_goals_for'],
                'away_goals_against': row['away_goals_against'],
            },
        )

    def run_team_stats(self, competitions=None, seasons=None, resume=False, dry_run=False, matchday=None):
        """`team_stats` action: for each (competition, season) pair, call
        `/teams/statistics` once per team that has at least one `Match` row
        in that competition+season, and upsert the subset of `TeamStats`
        fields the endpoint reports (see APIFootball.parse_team_statistics).

        Requires `fixtures` to have run first for that competition+season --
        the team list is derived from existing `Match` rows (same
        `home_matches`/`away_matches` relation used by `calculate_team_stats`),
        not fetched separately. One request per team (no bulk endpoint for
        this, unlike `standings`), so this is the most request-heavy action
        after `detail`.
        """
        for code, competition in self._iter_competitions(competitions):
            for season in seasons:
                teams = self._teams_in(competition, season)

                if dry_run:
                    self.stdout.write(
                        f"[dry-run] Would fetch team_stats for {teams.count()} teams "
                        f"in {code} {season}"
                    )
                    continue

                upserted = 0
                for team in teams:
                    if team.api_id is None:
                        self.stdout.write(self.style.WARNING(
                            f"Team '{team.name}' has no api_id, skipping team_stats"
                        ))
                        continue

                    try:
                        raw = self.api.get_team_statistics(team.api_id, code, season)
                    except DailyQuotaExhausted:
                        self.stdout.write(self.style.WARNING(
                            f"Daily quota exhausted while fetching team_stats for "
                            f"{code} {season}; halting 'team_stats' sync for this run."
                        ))
                        return

                    fields = self.api.parse_team_statistics(raw)
                    if not fields:
                        self.stdout.write(self.style.WARNING(
                            f"No /teams/statistics data for '{team.name}' "
                            f"({code} {season}), skipping"
                        ))
                        continue

                    self._upsert_team_stats(team, competition, season, fields)
                    upserted += 1

                    self.stdout.write(
                        f"  [{upserted}/{teams.count()}] {code} {season} {team.name}: "
                        f"{fields.get('wins')}W {fields.get('draws')}D {fields.get('losses')}L, "
                        f"goals {fields.get('goals_for')}-{fields.get('goals_against')}"
                    )

                self.stdout.write(
                    f"  {code} {season}: upserted {upserted}/{teams.count()} team_stats rows"
                )

    def _upsert_team_stats(self, team, competition, season, fields):
        defaults = dict(fields)
        defaults['calculated_at'] = timezone.now()
        TeamStats.objects.update_or_create(
            team=team,
            competition=competition,
            season=season,
            defaults=defaults,
        )

    def run_coachs(self, competitions=None, seasons=None, resume=False, dry_run=False, matchday=None):
        """`coachs` action (roadmap gap #7, architecture/roadmap-api-football-
        endpoints): for each (competition, season) pair, call `/coachs` once
        per team that has at least one `Match` row in that competition+season
        (same team-selection query as `run_team_stats`) and upsert one `Coach`
        row per entry returned, matched by `api_id`.

        `tenure_start_date` (parsed from the `career` entry with `end=None`,
        see `APIFootball.parse_coach_entry`) is the concrete field this action
        exists for: it is what a future "new manager bounce" feature (days
        since the current coach's appointment) would read. No such feature is
        implemented here -- this action only imports the data.

        No `ApiFootballSyncState` checkpoint (same rationale as `run_standings`/
        `run_team_stats`: one cheap request per team, safe to just re-run in
        full, `Coach.api_id` is the idempotency key via `update_or_create`).

        Part of `run_full` (appended at the end, 2026-07-23 -- see
        `run_full`'s docstring).
        """
        for code, competition in self._iter_competitions(competitions):
            for season in seasons:
                teams = self._teams_in(competition, season)

                if dry_run:
                    self.stdout.write(
                        f"[dry-run] Would fetch coachs for {teams.count()} teams "
                        f"in {code} {season}"
                    )
                    continue

                upserted = 0
                for team in teams:
                    if team.api_id is None:
                        self.stdout.write(self.style.WARNING(
                            f"Team '{team.name}' has no api_id, skipping coachs"
                        ))
                        continue

                    try:
                        entries = self.api.get_coach_by_team(team.api_id)
                    except DailyQuotaExhausted:
                        self.stdout.write(self.style.WARNING(
                            f"Daily quota exhausted while fetching coachs for "
                            f"{code} {season}; halting 'coachs' sync for this run."
                        ))
                        return

                    for entry in entries:
                        fields = self.api.parse_coach_entry(entry)
                        if not fields.get('api_id'):
                            continue
                        self._upsert_coach(fields)
                        upserted += 1

                        self.stdout.write(
                            f"  {code} {season} {team.name}: {fields.get('name')} "
                            f"(since {fields.get('tenure_start_date')})"
                        )

                self.stdout.write(
                    f"  {code} {season}: upserted {upserted} coach rows"
                )

    def _upsert_coach(self, fields):
        team = Team.objects.filter(api_id=fields['team_api_id']).first() if fields.get('team_api_id') else None
        Coach.objects.update_or_create(
            api_id=fields['api_id'],
            defaults={
                'name': fields['name'],
                'nationality': fields['nationality'],
                'birth_date': fields['birth_date'],
                'photo': fields['photo'],
                'team': team,
                'tenure_start_date': fields['tenure_start_date'],
                'career_data': fields['career_data'],
                'synced_at': timezone.now(),
            },
        )

    def run_venue(self, competitions=None, seasons=None, resume=False, dry_run=False, matchday=None):
        """`venue` action (roadmap gap #6, architecture/roadmap-api-football-
        endpoints): for each (competition, season) pair, call
        `get_team_venue` once per team that has at least one `Match` row in
        that competition+season (same team-selection query as
        `run_team_stats`/`run_coachs`) and upsert the `venue_*` fields on
        that `Team` row.

        Sourced from `/teams?id=` (NOT `/venues`, which has no `team`
        filter -- see `APIFootball.get_team_venue` docstring).

        Unlike `coachs`/`team_stats` (whose underlying data genuinely
        changes over a season -- new manager, updated form -- so a full
        re-fetch every run is correct, not wasteful), a team's venue almost
        never changes. `Team.venue_synced_at` is the idempotency sentinel
        (same pattern as `Match.odds_synced_at`/`stats_synced_at`): teams
        that already have it set are excluded from the fetch loop
        UNCONDITIONALLY (not gated behind `--resume`, same as `run_odds`/
        `run_detail`) -- found unset/dead here (venue was being re-fetched
        for every team on every run despite the field's own name implying
        otherwise), same bug class as `run_players` re-paging everything
        every run.

        Part of `run_full` (appended at the end, 2026-07-23 -- see
        `run_full`'s docstring).
        """
        for code, competition in self._iter_competitions(competitions):
            for season in seasons:
                all_teams = self._teams_in(competition, season)
                teams = all_teams.filter(venue_synced_at__isnull=True)
                already_synced = all_teams.count() - teams.count()

                if dry_run:
                    self.stdout.write(
                        f"[dry-run] Would fetch venue for {teams.count()} teams "
                        f"in {code} {season} ({already_synced} already synced)"
                    )
                    continue

                upserted = 0
                for team in teams:
                    if team.api_id is None:
                        self.stdout.write(self.style.WARNING(
                            f"Team '{team.name}' has no api_id, skipping venue"
                        ))
                        continue

                    try:
                        raw_venue = self.api.get_team_venue(team.api_id)
                    except DailyQuotaExhausted:
                        self.stdout.write(self.style.WARNING(
                            f"Daily quota exhausted while fetching venue for "
                            f"{code} {season}; halting 'venue' sync for this run."
                        ))
                        return

                    fields = self.api.parse_venue_entry(raw_venue)
                    if not fields:
                        self.stdout.write(self.style.WARNING(
                            f"No venue data for '{team.name}' ({code} {season}), skipping"
                        ))
                        continue

                    self._upsert_venue(team, fields)
                    upserted += 1

                    self.stdout.write(
                        f"  [{upserted}/{teams.count()}] {code} {season} {team.name}: "
                        f"{fields.get('venue_name')} ({fields.get('venue_city')}, "
                        f"capacity {fields.get('venue_capacity')})"
                    )

                self.stdout.write(
                    f"  {code} {season}: upserted venue for {upserted}/{teams.count()} teams"
                )

    def _upsert_venue(self, team, fields):
        for field, value in fields.items():
            setattr(team, field, value)
        team.venue_synced_at = timezone.now()
        team.save(update_fields=list(fields.keys()) + ['venue_synced_at'])

    def run_headtohead(self, competitions=None, seasons=None, resume=False, dry_run=False, matchday=None):
        """`headtohead` action: for each (competition, season) pair, finds
        every pair of teams (team1.pk < team2.pk) with at least one `Match`
        row in that competition+season (same team-selection query as
        `run_coachs`/`run_venue`) and fetches the COMPLETE direct-encounter
        history for that pair straight from API-Football
        (`/fixtures/headtohead`, via `get_head_to_head`), instead of the now
        -deleted `calculate_head_to_head.py`'s local calculation over
        `Match` rows already imported here.

        Motivation (user request 2026-07-23): that local command's totals
        were only as complete as whatever this DB happened to import for
        that one competition -- two teams that have met across decades/
        multiple competitions would show an incomplete `total_matches` if
        the DB's own history is short. `get_head_to_head`/`parse_head_to_head` do NOT
        scope the API call by `league`/`season` on purpose: the
        competition+season pair here only decides WHICH team pairs to
        fetch, not what the response covers -- the whole point is the
        official complete history regardless of local coverage.

        Team pair ordering: `teams` is ordered by `pk` and the inner loop
        only takes teams AFTER the outer index, so `team1.pk < team2.pk`
        always holds -- this already matches `HeadToHead.team1`/`team2`'s
        own convention (team1 = lower pk), so `parse_head_to_head`'s output
        can be written to the model directly, no swap needed.

        Writes the `HeadToHead` model/row (`unique_together (team1, team2)`)
        -- the now-deleted `calculate_head_to_head.py` used to write the
        same row; running this action overwrites whatever that command had
        computed for a pair with the API-sourced totals. `run_headtohead`
        is now the sole writer of `HeadToHead`.

        `--resume` here means "skip pairs that already have a `HeadToHead`
        row" (checked via `HeadToHead.objects.filter(...).exists()`), NOT
        the `ApiFootballSyncState` per-(competition,season) checkpoint the
        other actions use -- there is no such checkpoint for this action
        (same rationale as `run_coachs`/`run_venue`: cheap enough, and the
        `HeadToHead` row itself is the idempotency marker).

        Pairs with zero FINISHED encounters according to the API (a genuine
        "never played each other") are skipped, same guard the now-deleted
        `calculate_head_to_head.calculate_h2h` used to apply on
        `total_matches == 0`.

        Part of `run_full` (appended at the end, 2026-07-23 -- see
        `run_full`'s docstring).
        """
        for code, competition in self._iter_competitions(competitions):
            for season in seasons:
                teams = list(self._teams_in(competition, season).order_by('pk'))

                pairs = [
                    (team1, team2)
                    for i, team1 in enumerate(teams)
                    for team2 in teams[i + 1:]
                ]

                if dry_run:
                    self.stdout.write(
                        f"[dry-run] Would fetch head-to-head for {len(pairs)} "
                        f"team pairs in {code} {season}"
                    )
                    continue

                upserted = 0
                skipped_existing = 0
                skipped_never_played = 0
                for team1, team2 in pairs:
                    if team1.api_id is None or team2.api_id is None:
                        self.stdout.write(self.style.WARNING(
                            f"'{team1.name}' or '{team2.name}' has no api_id, "
                            f"skipping headtohead"
                        ))
                        continue

                    if resume and HeadToHead.objects.filter(
                        Q(team1=team1, team2=team2) | Q(team1=team2, team2=team1)
                    ).exists():
                        skipped_existing += 1
                        continue

                    try:
                        fixtures = self.api.get_head_to_head(team1.api_id, team2.api_id)
                    except DailyQuotaExhausted:
                        self.stdout.write(self.style.WARNING(
                            f"Daily quota exhausted while fetching headtohead for "
                            f"{code} {season}; halting 'headtohead' sync for this run "
                            f"({upserted} pairs synced this pair-set so far)."
                        ))
                        return

                    stats = self.api.parse_head_to_head(fixtures, team1.api_id, team2.api_id)
                    if stats['total_matches'] == 0:
                        skipped_never_played += 1
                        continue

                    self._upsert_head_to_head(team1, team2, stats)
                    upserted += 1

                    self.stdout.write(
                        f"  {code} {season} {team1.short_name} vs {team2.short_name}: "
                        f"{stats['total_matches']} partidos "
                        f"({stats['team1_wins']}-{stats['draws']}-{stats['team2_wins']})"
                    )

                self.stdout.write(
                    f"  {code} {season}: upserted {upserted}/{len(pairs)} head-to-head "
                    f"rows ({skipped_existing} skipped via --resume, "
                    f"{skipped_never_played} never played per API)"
                )

    def _upsert_head_to_head(self, team1, team2, stats):
        HeadToHead.objects.update_or_create(
            team1=team1,
            team2=team2,
            defaults={
                'calculated_at': timezone.now(),
                'total_matches': stats['total_matches'],
                'team1_wins': stats['team1_wins'],
                'team2_wins': stats['team2_wins'],
                'draws': stats['draws'],
                'team1_goals': stats['team1_goals'],
                'team2_goals': stats['team2_goals'],
                'recent_matches': json.dumps(stats['recent_matches']),
            },
        )

    def run_players(self, competitions=None, seasons=None, resume=False, dry_run=False, matchday=None):
        """`players` action: for each (competition, season) pair, page
        through `/players` and upsert one `Player` row per player (identity:
        name, birth, nationality, photo, height/weight, position) plus one
        `PlayerStats` row per (player, team, competition, season) stint
        (season aggregate stats -- appearances, goals, cards, etc).

        This is the API-Football-native replacement for player data that
        was previously only reachable via Transfermarkt/FBRef/SofaScore
        importers (the `Player` table was found completely empty -- 0 rows
        -- before this action existed). Fields API-Football's `/players`
        doesn't expose (xg/npxg/xa, progressive_passes, aerials split out
        from general duels) are simply left unset here; `_upsert_player`
        only writes fields it has real data for, so a later FBRef import
        can still fill those in on the same row without this path
        clobbering them (update_or_create only overwrites keys present in
        `defaults`).

        `/players` is paginated (20/page); `page` loops until
        `paging.total` per (competition, season), same DailyQuotaExhausted
        handling as the other actions.

        `--resume`: without it, every run re-pages `/players` from page 1
        for every (competition, season) pair even if it was already fully
        synced before -- unlike `detail`/`fixtures`, pagination has no
        per-entity sentinel to skip already-fetched pages, so a plain re-run
        always re-requests everything. With `--resume`, an
        `ApiFootballSyncState(phase='players')` checkpoint is written once a
        pair finishes paging, and a pair already `STATUS_COMPLETED` is
        skipped entirely on the next run (same pattern as `detail`/
        `fixtures`).
        """
        for code, competition in self._iter_competitions(competitions):
            league_id = self.api.LEAGUE_MAP[code]

            for season in seasons:
                if resume:
                    existing_state = ApiFootballSyncState.objects.filter(
                        competition=competition, season=season, phase='players',
                    ).first()
                    if existing_state and existing_state.status == ApiFootballSyncState.STATUS_COMPLETED:
                        self.stdout.write(
                            f"[resume] Skipping {code} {season}: players already COMPLETED"
                        )
                        continue

                page = 1
                total_pages = None
                players_seen = 0
                stints_written = 0
                quota_exhausted = False

                while total_pages is None or page <= total_pages:
                    try:
                        response = self.api.get_players(code, season, page=page)
                    except DailyQuotaExhausted:
                        self.stdout.write(self.style.WARNING(
                            f"Daily quota exhausted while fetching players for "
                            f"{code} {season} (page {page}); halting 'players' "
                            f"sync for this run."
                        ))
                        quota_exhausted = True
                        break

                    total_pages = (response.get('paging') or {}).get('total', page)
                    entries = response.get('response') or []

                    if dry_run:
                        self.stdout.write(
                            f"[dry-run] {code} {season} page {page}/{total_pages}: "
                            f"{len(entries)} players"
                        )
                    else:
                        for entry in entries:
                            player_fields, stints = self.api.parse_player_entry(
                                entry, league_id=league_id
                            )
                            if not player_fields.get('api_id'):
                                continue
                            player = self._upsert_player(player_fields, stints)
                            players_seen += 1
                            for stint in stints:
                                if self._upsert_player_stint(player, competition, season, stint):
                                    stints_written += 1

                        self.stdout.write(
                            f"  {code} {season} page {page}/{total_pages}: "
                            f"{len(entries)} players ({players_seen} total so far)"
                        )

                    page += 1

                if dry_run:
                    continue

                if quota_exhausted:
                    ApiFootballSyncState.objects.update_or_create(
                        competition=competition, season=season, phase='players',
                        defaults={
                            'total_fixtures': total_pages,
                            'processed_fixtures': players_seen,
                            'status': ApiFootballSyncState.STATUS_HALTED_BUDGET,
                        },
                    )
                    return

                ApiFootballSyncState.objects.update_or_create(
                    competition=competition, season=season, phase='players',
                    defaults={
                        'total_fixtures': total_pages,
                        'processed_fixtures': players_seen,
                        'status': ApiFootballSyncState.STATUS_COMPLETED,
                    },
                )

                self.stdout.write(
                    f"  {code} {season}: {players_seen} jugadores, "
                    f"{stints_written} filas de PlayerStats"
                )

    def _upsert_player(self, player_fields, stints):
        """Upsert Player identity. `team` se toma del ultimo stint de esta
        llamada (mejor esfuerzo de 'equipo actual'; si se recorren varias
        temporadas en orden ascendente, la mas reciente procesada gana --
        mismo tipo de limitacion de 'una sola FK de equipo actual' que ya
        tenia el modelo antes de esta accion, no introducida por ella)."""
        team = None
        position = None
        if stints:
            team = Team.objects.filter(api_id=stints[-1]['team_api_id']).first()
            position = stints[-1]['position']

        defaults = {k: v for k, v in player_fields.items() if k != 'api_id' and v is not None}
        if team is not None:
            defaults['team'] = team
        if position is not None:
            defaults['position'] = position

        player, _ = Player.objects.update_or_create(
            api_id=player_fields['api_id'],
            defaults=defaults,
        )
        return player

    def _upsert_player_stint(self, player, competition, season, stint):
        team = Team.objects.filter(api_id=stint['team_api_id']).first()
        if team is None:
            return False

        shots_total = stint['shots_total']
        shot_accuracy_pct = (
            round(stint['shots_on_target'] / shots_total * 100, 1) if shots_total else 0
        )
        dribbles_attempted = stint['dribbles_attempted']
        dribble_success_pct = (
            round(stint['dribbles_completed'] / dribbles_attempted * 100, 1)
            if dribbles_attempted else 0
        )

        PlayerStats.objects.update_or_create(
            player=player,
            team=team,
            competition=competition,
            season=season,
            defaults={
                'matches_played': stint['matches_played'],
                'minutes_played': stint['minutes_played'],
                'starts': stint['starts'],
                'goals': stint['goals'],
                'assists': stint['assists'],
                'penalties_scored': stint['penalties_scored'],
                'penalties_attempted': stint['penalties_attempted'],
                'shots_total': shots_total,
                'shots_on_target': stint['shots_on_target'],
                'shot_accuracy_pct': shot_accuracy_pct,
                'passes_attempted': stint['passes_attempted'],
                'key_passes': stint['key_passes'],
                'pass_completion_pct': stint['pass_completion_pct'],
                'tackles': stint['tackles'],
                'interceptions': stint['interceptions'],
                'blocks': stint['blocks'],
                'dribbles_attempted': dribbles_attempted,
                'dribbles_completed': stint['dribbles_completed'],
                'dribble_success_pct': dribble_success_pct,
                'fouls_committed': stint['fouls_committed'],
                'fouls_drawn': stint['fouls_drawn'],
                'yellow_cards': stint['yellow_cards'],
                'red_cards': stint['red_cards'],
                'saves': stint['saves'],
                'goals_conceded': stint['goals_conceded'],
                'pens_saved': stint['pens_saved'],
            },
        )
        return True

    def run_topstats(self, competitions=None, seasons=None, resume=False, dry_run=False, matchday=None):
        """`topstats` action: for each (competition, season) pair, fetch the
        four top-20 player rankings API-Football exposes (`/players/
        topscorers`, `/players/topassists`, `/players/topyellowcards`,
        `/players/topredcards`, see `APIFootball.TOP_PLAYERS_ENDPOINTS`) and
        upsert the same `Player`/`PlayerStats` rows `run_players` would --
        each ranking entry has the exact same `{player, statistics}` shape
        as a `/players` page, so this reuses `APIFootball.parse_player_entry`/
        `self._upsert_player`/`self._upsert_player_stint` as-is rather than
        duplicating that mapping.

        Unlike `/players`, none of the four ranking endpoints are paginated
        (each returns its full top-20 in a single response, no `paging`
        field) -- so, like `run_standings`/`run_team_stats`/`run_coachs`,
        this is a handful of cheap requests per (competition, season) pair
        (4, one per ranking) rather than a page loop, and no
        `ApiFootballSyncState` checkpoint is written here: `ApiFootballSyncState.
        PHASE_CHOICES` covers `fixtures`/`detail`/`players` (the actions that
        actually page through a large, budget-sensitive result set and need
        a resumable cursor); `topstats` has no pagination to resume, so
        re-running it in full is idempotent via
        `Player.api_id`/`PlayerStats`'s own `unique_together`, same rationale
        already documented on `run_standings`/`run_team_stats`/`run_coachs`.
        `--resume` is accepted here (for signature consistency with every
        other `run_*`) but, like on those three actions, has no effect.

        Only useful to run AFTER `fixtures` (needs existing `Team` rows to
        resolve each ranked player's `team_api_id` -> `Team`, same dependency
        `_upsert_player_stint` already has for `run_players`) -- a stint
        whose team has no matching `Team` row yet is silently skipped by
        `_upsert_player_stint` (returns `False`), same as it already does
        when called from `run_players`.
        """
        for code, competition in self._iter_competitions(competitions):
            league_id = self.api.LEAGUE_MAP[code]

            for season in seasons:
                players_seen = 0
                stints_written = 0

                for kind in APIFootball.TOP_PLAYERS_ENDPOINTS:
                    try:
                        response = self.api.get_top_players(kind, code, season)
                    except DailyQuotaExhausted:
                        self.stdout.write(self.style.WARNING(
                            f"Daily quota exhausted while fetching topstats "
                            f"({kind}) for {code} {season}; halting 'topstats' "
                            f"sync for this run."
                        ))
                        return

                    entries = response.get('response') or []

                    if dry_run:
                        self.stdout.write(
                            f"[dry-run] {code} {season} {kind}: {len(entries)} players"
                        )
                        continue

                    for entry in entries:
                        player_fields, stints = self.api.parse_player_entry(
                            entry, league_id=league_id
                        )
                        if not player_fields.get('api_id'):
                            continue
                        player = self._upsert_player(player_fields, stints)
                        players_seen += 1
                        for stint in stints:
                            if self._upsert_player_stint(player, competition, season, stint):
                                stints_written += 1

                    self.stdout.write(
                        f"  {code} {season} {kind}: {len(entries)} players"
                    )

                if not dry_run:
                    self.stdout.write(
                        f"  {code} {season}: {players_seen} jugadores, "
                        f"{stints_written} filas de PlayerStats (topstats)"
                    )

    def _upsert_fixture(self, entry, competition, season):
        """Upsert one API-Football fixture entry into Team (home+away) and
        Match rows (task 3.8)."""
        fixture = entry.get('fixture') or {}
        league = entry.get('league') or {}
        teams = entry.get('teams') or {}
        goals = entry.get('goals') or {}
        score = entry.get('score') or {}
        ht_score = score.get('halftime') or {}

        home_team = self._upsert_team(teams.get('home') or {})
        away_team = self._upsert_team(teams.get('away') or {})

        status_short = (fixture.get('status') or {}).get('short')
        status = FIXTURE_STATUS_MAP.get(status_short)
        if status is None:
            self.stdout.write(self.style.WARNING(
                f"Unknown fixture status '{status_short}' for fixture "
                f"{fixture.get('id')}, defaulting to SCHEDULED"
            ))
            status = 'SCHEDULED'

        venue = fixture.get('venue') or {}

        Match.objects.update_or_create(
            api_id=fixture.get('id'),
            defaults={
                'competition': competition,
                'season': season,
                'matchday': self._parse_matchday(league.get('round')),
                'home_team': home_team,
                'away_team': away_team,
                'utc_date': fixture.get('date'),
                'status': status,
                'home_score': goals.get('home'),
                'away_score': goals.get('away'),
                'home_score_ht': ht_score.get('home'),
                'away_score_ht': ht_score.get('away'),
                'referee': fixture.get('referee'),
                'venue': venue.get('name'),
            },
        )

    def _parse_matchday(self, round_str):
        """Extract the matchday number from API-Football's `league.round`
        string (e.g. 'Regular Season - 1' -> 1, 'League Stage - 3' -> 3).
        Knockout rounds ('Final', 'Round of 16', 'Nth Qualifying Round', ...)
        have no numeric matchday and correctly resolve to None."""
        if not round_str:
            return None
        tail = round_str.rsplit('-', 1)[-1].strip()
        return int(tail) if tail.isdigit() else None

    def _upsert_team(self, team_data):
        """Upsert a Team row from an API-Football `teams.home`/`teams.away`
        fixture entry, matched by `api_id` (see `run_fixtures` docstring for
        why this is safe, unlike `Competition`). `name`/`logo` are the only
        fields available at the fixtures endpoint; `competition` is
        intentionally left unset here (a team's home competition is out of
        scope for this batch -- assigning it from whichever comp+season pair
        happens to be processed last would silently clobber teams that
        appear in multiple competitions, e.g. Champions League)."""
        name = team_data.get('name', '')
        team, _ = Team.objects.update_or_create(
            api_id=team_data.get('id'),
            defaults={
                'name': name,
                'short_name': name[:50],
                'tla': name[:3].upper() if name else '',
                'crest_url': team_data.get('logo'),
            },
        )
        return team
