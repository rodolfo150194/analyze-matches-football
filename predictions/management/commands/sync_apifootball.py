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
PR4. `fixtures` (upsert de Match/Team) se implementa en PR3b; en esta
entrega (PR3a) solo esta disponible `leagues`.
"""

from django.core.management.base import BaseCommand, CommandError

from predictions.api_football import APIFootball, DailyQuotaExhausted
from predictions.models import ApiFootballSyncState, Competition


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

        if action in ('detail', 'full'):
            raise CommandError(f"action '{action}' is not implemented yet — see PR4")

        seasons = self._parse_seasons(options.get('seasons'))
        if action in ('leagues', 'fixtures') and not seasons:
            raise CommandError(f"--seasons is required for action '{action}'")

        self.api = APIFootball()
        competitions = self._parse_competitions(options.get('competitions'))
        resume = options['resume']
        dry_run = options['dry_run']

        dispatch = {
            'leagues': self.run_leagues,
            'fixtures': self.run_fixtures,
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
        """`fixtures` action: Match/Team upsert core loop. NOT implemented in
        this batch (PR3a) -- see PR3b (tasks 3.7-3.16)."""
        raise CommandError(
            "action 'fixtures' is not implemented in this batch yet — see PR3b"
        )
