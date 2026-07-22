"""
Comando Django para sincronizar los datos base desde API-Football (rebuild
descrito en apifootball-base-restructure, design ADR-4).

Uso:
    python manage.py sync_apifootball leagues --seasons 2023,2024
    python manage.py sync_apifootball fixtures --seasons 2023,2024 --resume
    python manage.py sync_apifootball detail --seasons 2024   # PR4
    python manage.py sync_apifootball full --seasons 2024     # PR4

`detail`/`full` estan declarados en el CLI (mismos choices que tendra el
comando final) pero levantan CommandError por ahora -- se implementan en
PR4. `leagues` (PR3a) y `fixtures` (upsert de Match/Team, PR3b) ya estan
disponibles; `--resume`/`--dry-run` para `fixtures` quedan para PR3c.
"""

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from predictions.api_football import APIFootball, DailyQuotaExhausted
from predictions.models import ApiFootballSyncState, Competition, Match, Team


# Metadata (nombre + pais) por codigo de competicion soportado por
# APIFootball.LEAGUE_MAP. LEAGUE_MAP solo mapea codigo->id; esta metadata
# vive aca (mismo patron que import_leagues.py:COMPETITION_CSV_CODES) porque
# es especifica del upsert de Competition, no del cliente HTTP.
LEAGUE_METADATA = {
    'PL': {'name': 'Premier League', 'country': 'England'},
    'PD': {'name': 'La Liga', 'country': 'Spain'},
    'BL1': {'name': 'Bundesliga', 'country': 'Germany'},
    'SA': {'name': 'Serie A', 'country': 'Italy'},
    'FL1': {'name': 'Ligue 1', 'country': 'France'},
    'CL': {'name': 'Champions League', 'country': 'Europe'},
}

# API-Football fixture status short codes (`fixture.status.short`) mapped
# onto Match.STATUS_CHOICES (tasks 3.7/3.8, PR3b). No existing mapping was
# found anywhere in the codebase before this batch (checked futbol_predictions/
# and football_django/). Codes not present here fall back to 'SCHEDULED' with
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
            choices=['leagues', 'fixtures', 'detail', 'full'],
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

    def handle(self, *args, **options):
        action = options['action']

        if action == 'full':
            raise CommandError(f"action '{action}' is not implemented yet — see PR4")

        seasons = self._parse_seasons(options.get('seasons'))
        if action in ('leagues', 'fixtures', 'detail') and not seasons:
            raise CommandError(f"--seasons is required for action '{action}'")

        self.api = APIFootball()
        competitions = self._parse_competitions(options.get('competitions'))
        resume = options['resume']
        dry_run = options['dry_run']

        dispatch = {
            'leagues': self.run_leagues,
            'fixtures': self.run_fixtures,
            'detail': self.run_detail,
        }
        dispatch[action](competitions=competitions, seasons=seasons, resume=resume, dry_run=dry_run)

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

    def run_leagues(self, competitions=None, seasons=None, resume=False, dry_run=False):
        """`leagues` action (tasks 3.4/3.6, review fix-pass): upsert
        Competition rows from LEAGUE_MAP/LEAGUE_METADATA, then probe coverage
        per (competition, season) and seed/update an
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
        """
        for code in competitions:
            if code not in self.api.LEAGUE_MAP:
                self.stdout.write(self.style.WARNING(
                    f"Competition code '{code}' not found in LEAGUE_MAP, skipping"
                ))
                continue

            league_id = self.api.LEAGUE_MAP[code]
            metadata = LEAGUE_METADATA.get(code, {})

            if dry_run:
                competition = Competition.objects.filter(code=code).first()
                self.stdout.write(
                    f"[dry-run] Would upsert Competition "
                    f"{metadata.get('name', code)} ({code}) -> api_football_id={league_id}"
                )
            else:
                competition, created = Competition.objects.update_or_create(
                    code=code,
                    defaults={
                        'api_football_id': league_id,
                        'name': metadata.get('name', code),
                        'country': metadata.get('country', ''),
                    },
                )
                verb = 'Created' if created else 'Updated'
                self.stdout.write(self.style.SUCCESS(f"{verb} Competition {competition.name} ({code})"))

            for season in seasons:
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

    def run_fixtures(self, competitions=None, seasons=None, resume=False, dry_run=False):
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
        `Competition` row (needed as Match's FK) and the
        `ApiFootballSyncState` checkpoint are both seeded here via
        `update_or_create`/`get_or_create` if missing.
        """
        for code in competitions:
            if code not in self.api.LEAGUE_MAP:
                self.stdout.write(self.style.WARNING(
                    f"Competition code '{code}' not found in LEAGUE_MAP, skipping"
                ))
                continue

            league_id = self.api.LEAGUE_MAP[code]
            metadata = LEAGUE_METADATA.get(code, {})
            competition, _ = Competition.objects.get_or_create(
                code=code,
                defaults={
                    'api_football_id': league_id,
                    'name': metadata.get('name', code),
                    'country': metadata.get('country', ''),
                },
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

    def run_detail(self, competitions=None, seasons=None, resume=False, dry_run=False):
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

        Scope note (Review Workload Forecast, tasks doc Phase 5-6): this
        PR4a slice covers ONLY the statistics fetch + mapper application +
        `stats_synced_at` sentinel + coverage skip + idempotency + checkpoint
        write. Events/lineups fetch+storage, `--resume`/`--dry-run` support
        for `detail`, mid-loop `DailyQuotaExhausted` handling, and `full`
        composition are explicitly deferred to PR4b/PR4c/PR4d -- NOT
        implemented here (`resume`/`dry_run` args are accepted for dispatch
        signature parity but currently unused by this action).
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

                pending = Match.objects.filter(
                    competition=competition, season=season,
                    status='FINISHED', stats_synced_at__isnull=True,
                ).order_by('api_id')

                total = pending.count()
                processed = 0
                last_fixture_id = None

                for match in pending:
                    statistics = self.api.get_fixture_statistics(match.api_id)
                    mapped = self.api.map_statistics_to_match_fields(statistics) or {}
                    for field, value in mapped.items():
                        setattr(match, field, value)

                    xg = self.api.extract_xg_from_statistics(statistics)
                    match.xg_home = xg.get('home_xg')
                    match.xg_away = xg.get('away_xg')

                    match.stats_synced_at = timezone.now()
                    match.save()

                    processed += 1
                    last_fixture_id = match.api_id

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

    def _upsert_fixture(self, entry, competition, season):
        """Upsert one API-Football fixture entry into Team (home+away) and
        Match rows (task 3.8)."""
        fixture = entry.get('fixture') or {}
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

        Match.objects.update_or_create(
            api_id=fixture.get('id'),
            defaults={
                'competition': competition,
                'season': season,
                'home_team': home_team,
                'away_team': away_team,
                'utc_date': fixture.get('date'),
                'status': status,
                'home_score': goals.get('home'),
                'away_score': goals.get('away'),
                'home_score_ht': ht_score.get('home'),
                'away_score_ht': ht_score.get('away'),
            },
        )

    def _upsert_team(self, team_data):
        """Upsert a Team row from an API-Football `teams.home`/`teams.away`
        fixture entry, matched by `api_id` (see `run_fixtures` docstring for
        why this is safe, unlike `Competition`). Only `name` is available at
        the fixtures endpoint; `competition` is intentionally left unset
        here (a team's home competition is out of scope for this batch --
        assigning it from whichever comp+season pair happens to be processed
        last would silently clobber teams that appear in multiple
        competitions, e.g. Champions League)."""
        name = team_data.get('name', '')
        team, _ = Team.objects.update_or_create(
            api_id=team_data.get('id'),
            defaults={
                'name': name,
                'short_name': name[:50],
                'tla': name[:3].upper() if name else '',
            },
        )
        return team
