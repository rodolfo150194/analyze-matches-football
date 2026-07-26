"""
Comando Django para complementar los datos base de API-Football con datos
que SofaScore es la unica fuente capaz de proveer estructuralmente: xG por
tiro (shotmap), grafico de momentum minuto a minuto, mejores jugadores del
partido, y rating/xG/xA por jugador en cada partido (design ADR-5,
apifootball-base-restructure).

API-Football (`sync_apifootball`) es la fuente base canonica de fixtures/
stats/eventos/lineups -- ya sincronizada por completo para los Match de la
temporada 2025 (ver docstring de sync_apifootball.py). Este comando NO
duplica ese trabajo: solo llena los campos que API-Football no puede dar
(shotmap_data/momentum_graph/best_players en Match, rating/xg/xa en
MatchPlayerStats para filas que ya existen, creadas por sync_apifootball).

Uso:
    python manage.py complement_sofascore --seasons 2025
    python manage.py complement_sofascore --competitions PL,PD --seasons 2025 --dry-run
    python manage.py complement_sofascore --seasons 2025 --force

`--force` reprocesa Matches que YA tienen `sofascore_event_id` (sin el
flag, esos se saltean por completo, sin ningun llamado a la API) -- pero
incluso con `--force`, solo se consideran Matches a los que realmente les
falta al menos uno de shotmap_data/momentum_graph/best_players (ver
`_pending_matches_queryset`); un Match ya completo nunca se re-procesa
(idempotente por construccion, cero llamados a la API en un re-run limpio).

Algoritmo de matching (correctitud > velocidad -- pedido explicito del
usuario, "trabajo fino para que los datos matcheen bien"): por cada
(competicion, temporada) con al menos un Match pendiente, se trae la lista
de partidos de SofaScore UNA sola vez (`SofascoreAPI.get_season_matches`) y
se filtra a una ventana de fecha +-1 dia alrededor de `Match.utc_date`;
dentro de esa ventana se puntua nombre local+visitante con el mismo scoring
fuzzy que `consolidate_teams_fuzzy.py` (max de fuzz.ratio/partial_ratio/
token_set_ratio sobre nombres en minuscula, ambos nombres deben superar
`--threshold`, default 85). Si hay exactamente un candidato confiable se
linkea; si hay cero o mas de uno, se loguea (nunca se adivina) y se
saltea -- ver `_find_sofascore_match` y el resumen final del comando.

NO reutiliza el matching de `import_sofascore_complete.py`
(`Team.objects.filter(api_id=team_id)` / `Match.objects.filter(api_id=
event_id)`): ese comando usa los ids NUMERICOS de SofaScore contra el
campo `api_id`, que en este proyecto post-restructure es el espacio de ids
de API-Football (design ADR-1: "api_id IS the API-Football id from row
zero"). Repetir ese patron aca causaria colisiones/duplicados silenciosos
-- exactamente el bug que este comando existe para no repetir. Los ids de
SofaScore van en los campos dedicados `Match.sofascore_event_id` /
`Team.sofascore_id` (ya migrados, PR1 de este mismo roadmap).

SOFASCORE_TOURNAMENT_IDS/SOFASCORE_SEASON_IDS se reutilizan directamente
desde `import_sofascore_complete.py` via acceso a atributo de modulo
(`sofascore_legacy.SOFASCORE_TOURNAMENT_IDS`) en vez de `from x import Y`,
a proposito: eso permite que los tests mockeen esos dicts con
`mock.patch.dict` sin depender del contenido real de `IDS_SOFASCORE.json`
en disco.
"""

import asyncio
import sys
import unicodedata
from datetime import datetime, timedelta, timezone as dt_timezone

from asgiref.sync import sync_to_async
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from django.db.models import Q
from thefuzz import fuzz

from predictions.api.services import refresh_team_trends
from predictions.management.commands import import_sofascore_complete as sofascore_legacy
from predictions.models import Competition, Match, MatchPlayerStats, Team
from predictions.sofascore_api import SofascoreAPI


# SofaScore names a handful of teams very differently from our DB's
# football-data.org-derived names (not accent variants -- genuinely
# different strings, e.g. abbreviations), so accent-stripping alone can't
# bridge them. Confirmed against live SofaScore data (2025 season) before
# adding -- extend as new systematic misses are found (a team missing 100%
# of its matches all season, not a one-off, is the signal to add an alias
# here rather than lowering --threshold globally).
TEAM_NAME_ALIASES = {
    'Rennes': 'Stade Rennais',
    'Borussia Monchengladbach': "Borussia M'gladbach",
}


def _strip_accents(value):
    """NFKD-decompose and drop combining marks, e.g. 'Alavés' -> 'Alaves'."""
    normalized = unicodedata.normalize('NFKD', value or '')
    return ''.join(ch for ch in normalized if not unicodedata.combining(ch))


def _fuzzy_score(name_a, name_b):
    """Same scoring formula as consolidate_teams_fuzzy.py: max of
    fuzz.ratio/partial_ratio/token_set_ratio, on lowercased AND
    accent-stripped names (SofaScore and our DB don't always agree on
    diacritics, e.g. 'Alaves' vs 'Deportivo Alavés'). Also tries any known
    TEAM_NAME_ALIASES for either side, taking the best score across all
    combinations -- never guesses beyond these explicit, verified aliases.
    """
    def _score_pair(a, b):
        a, b = _strip_accents(a).lower(), _strip_accents(b).lower()
        return max(fuzz.ratio(a, b), fuzz.partial_ratio(a, b), fuzz.token_set_ratio(a, b))

    candidates_a = [name_a]
    if name_a in TEAM_NAME_ALIASES:
        candidates_a.append(TEAM_NAME_ALIASES[name_a])
    candidates_b = [name_b]
    if name_b in TEAM_NAME_ALIASES:
        candidates_b.append(TEAM_NAME_ALIASES[name_b])

    return max(_score_pair(a, b) for a in candidates_a for b in candidates_b)


def _to_float(value):
    """None-safe float conversion. Unlike scrapers.utils.safe_float (which
    defaults missing values to 0.0, appropriate for aggregate counters), a
    missing rating/xg/xa here must stay None -- 0.0 is a real, different
    value from 'SofaScore had no data', and this command's hard requirement
    is to never clobber an existing value with a fabricated one."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _sofa_match_datetime(sofa_match):
    ts = sofa_match.get('startTimestamp')
    if not ts:
        return None
    return datetime.fromtimestamp(ts, tz=dt_timezone.utc)


class Command(BaseCommand):
    help = (
        'Complementa Matches ya sincronizados desde API-Football con datos '
        'exclusivos de SofaScore (shotmap/momentum/best_players/rating/xg/xa)'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--competitions',
            type=str,
            default=None,
            help='Codigos de competicion separados por coma (default: todos los de SOFASCORE_TOURNAMENT_IDS)',
        )
        parser.add_argument(
            '--seasons',
            type=str,
            default=None,
            help='Temporadas separadas por coma (ej: 2024,2025). Requerido.',
        )
        parser.add_argument(
            '--threshold',
            type=int,
            default=85,
            help='Umbral de similitud fuzzy para nombres de equipo (default: 85)',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            default=False,
            help='No escribir en la base de datos, solo mostrar lo que se haria',
        )
        parser.add_argument(
            '--force',
            action='store_true',
            default=False,
            help='Reprocesar Matches que ya tienen sofascore_event_id (los ya completos igual se saltean)',
        )

    def handle(self, *args, **options):
        # Windows consoles default to cp1252, which can't encode team names
        # like "Buducnost Podgorica" transliterations or CJK/Baltic
        # characters seen in early continental-competition qualifying
        # rounds -- without this, self.stdout.write crashes mid-run on the
        # first such name (observed live: UnicodeEncodeError on 'ī').
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, 'reconfigure'):
                stream.reconfigure(errors='replace')

        seasons = self._parse_seasons(options.get('seasons'))
        if not seasons:
            raise CommandError("--seasons is required")

        competitions = self._parse_competitions(options.get('competitions'))
        threshold = options['threshold']
        dry_run = options['dry_run']
        force = options['force']

        self.stats = {
            'linked': 0,
            'skipped_complete': 0,
            'ambiguous': [],
            'errors': [],
        }

        self.api = SofascoreAPI(delay_min=1, delay_max=3)
        asyncio.run(self._run(competitions, seasons, threshold, dry_run, force))
        self._print_summary()

        # Refresh the `TeamTrend` cache for every team in these
        # competitions/seasons — corners/cards/shots-on-target (three of the
        # six trend markets) come from this command, so a run here can
        # change trend rates even when sync_apifootball didn't. See
        # `services.refresh_team_trends`.
        if not dry_run:
            team_ids = list(
                Team.objects.filter(
                    Q(home_matches__competition__code__in=competitions, home_matches__season__in=seasons) |
                    Q(away_matches__competition__code__in=competitions, away_matches__season__in=seasons)
                ).distinct().values_list('id', flat=True)
            )
            refresh_team_trends(team_ids)

    # -- arg parsing (mirrors sync_apifootball's _parse_seasons/_parse_competitions) --

    def _parse_competitions(self, raw):
        if not raw:
            return list(sofascore_legacy.SOFASCORE_TOURNAMENT_IDS.keys())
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
                raise CommandError(f"Invalid --seasons value: '{chunk}' is not an integer")
        return seasons

    async def _run(self, competitions, seasons, threshold, dry_run, force):
        try:
            for code in competitions:
                tournament_id = sofascore_legacy.SOFASCORE_TOURNAMENT_IDS.get(code)
                if tournament_id is None:
                    self.stdout.write(self.style.WARNING(
                        f"Competition code '{code}' not in SOFASCORE_TOURNAMENT_IDS, skipping"
                    ))
                    continue

                for season in seasons:
                    season_id = sofascore_legacy.SOFASCORE_SEASON_IDS.get(code, {}).get(season)
                    if season_id is None:
                        self.stdout.write(self.style.WARNING(
                            f"No SofaScore season_id for {code} {season}, skipping"
                        ))
                        continue

                    await self._process_pair(code, season, tournament_id, season_id, threshold, dry_run, force)
        finally:
            await self.api.close()

    async def _process_pair(self, code, season, tournament_id, season_id, threshold, dry_run, force):
        competition = await sync_to_async(Competition.objects.filter(code=code).first)()
        if competition is None:
            self.stdout.write(self.style.WARNING(f"No Competition row for '{code}', skipping"))
            return

        pending = await sync_to_async(list)(
            self._pending_matches_queryset(competition, season, force)
            .select_related('home_team', 'away_team')
        )
        complete_count = await sync_to_async(self._complete_matches_queryset(competition, season).count)()
        self.stats['skipped_complete'] += complete_count

        if not pending:
            self.stdout.write(f"{code} {season}: no pending matches ({complete_count} already complete)")
            return

        self.stdout.write(
            f"{code} {season}: {len(pending)} pending, {complete_count} already complete"
        )

        sofa_matches = await self.api.get_season_matches(tournament_id, season_id, status='all')
        sofa_matches = sofa_matches or []

        for match in pending:
            await self._process_match(code, match, sofa_matches, threshold, dry_run)

    def _pending_matches_queryset(self, competition, season, force):
        qs = Match.objects.filter(competition=competition, season=season).filter(
            Q(shotmap_data__isnull=True) | Q(momentum_graph__isnull=True) | Q(best_players__isnull=True)
        )
        if not force:
            qs = qs.filter(sofascore_event_id__isnull=True)
        return qs

    def _complete_matches_queryset(self, competition, season):
        return Match.objects.filter(
            competition=competition, season=season,
            sofascore_event_id__isnull=False,
            shotmap_data__isnull=False, momentum_graph__isnull=False, best_players__isnull=False,
        )

    async def _process_match(self, code, match, sofa_matches, threshold, dry_run):
        if match.sofascore_event_id:
            # --force reprocessing an already-linked match: skip fuzzy
            # matching entirely, go straight to enrichment with the known id.
            event_id = match.sofascore_event_id
            if dry_run:
                self.stdout.write(f"[dry-run] Would re-fetch complement data for {match} (event {event_id})")
                return
            if await self._enrich_match_safe(match, event_id, threshold):
                self.stats['linked'] += 1
            return

        candidate, reason = self._find_sofascore_match(match, sofa_matches, threshold)
        if candidate is None:
            self.stats['ambiguous'].append({
                'competition': code, 'date': match.utc_date, 'home': match.home_team.name,
                'away': match.away_team.name, 'reason': reason,
            })
            self.stdout.write(self.style.WARNING(
                f"  [SKIP] {code} {match.utc_date.date()} {match.home_team.name} vs "
                f"{match.away_team.name}: {reason}"
            ))
            return

        event_id = candidate['id']
        if dry_run:
            self.stdout.write(f"[dry-run] Would link {match} -> sofascore event {event_id}")
            return

        try:
            await self._link_match(match, candidate)
        except IntegrityError as exc:
            self.stats['errors'].append(f"{match}: {exc}")
            self.stdout.write(self.style.ERROR(f"  [ERROR] linking {match}: {exc}"))
            return

        if not await self._enrich_match_safe(match, event_id, threshold):
            return
        self.stats['linked'] += 1
        self.stdout.write(self.style.SUCCESS(f"  [OK] {match} -> sofascore event {event_id}"))

    async def _enrich_match_safe(self, match, event_id, threshold):
        """Wraps _enrich_match: a single endpoint returning a 404/network
        error for one match (observed live: SofaScore has no momentum graph
        for some matches) must not crash the whole multi-hour batch run --
        log it, leave whatever fields succeeded, and let the NEXT run (with
        --force, since the Match may already be linked) retry the rest."""
        try:
            await self._enrich_match(match, event_id, threshold)
            return True
        except Exception as exc:
            self.stats['errors'].append(f"{match} (event {event_id}): {exc}")
            self.stdout.write(self.style.ERROR(
                f"  [ERROR] enriching {match} (event {event_id}): {exc} -- "
                f"re-run with --force to retry this match"
            ))
            return False

    def _find_sofascore_match(self, match, sofa_matches, threshold):
        window_start = match.utc_date - timedelta(days=1)
        window_end = match.utc_date + timedelta(days=1)

        scored = []
        for sofa_match in sofa_matches:
            sofa_dt = _sofa_match_datetime(sofa_match)
            if sofa_dt is None or not (window_start <= sofa_dt <= window_end):
                continue

            home_name = (sofa_match.get('homeTeam') or {}).get('name', '')
            away_name = (sofa_match.get('awayTeam') or {}).get('name', '')
            home_score = _fuzzy_score(match.home_team.name, home_name)
            away_score = _fuzzy_score(match.away_team.name, away_name)

            if home_score >= threshold and away_score >= threshold:
                scored.append(sofa_match)

        if len(scored) == 1:
            return scored[0], None
        if len(scored) == 0:
            return None, 'no SofaScore match found in +-1 day window above threshold'
        return None, f'{len(scored)} ambiguous SofaScore candidates in +-1 day window'

    def _link_match_sync(self, match, sofa_match):
        """Persists sofascore_event_id + both teams' sofascore_id in one
        transaction (so a mid-way IntegrityError on a team never leaves the
        Match half-linked)."""
        warnings = []
        with transaction.atomic():
            match.sofascore_event_id = sofa_match['id']
            match.save(update_fields=['sofascore_event_id'])

            pairs = [
                (match.home_team, sofa_match.get('homeTeam') or {}),
                (match.away_team, sofa_match.get('awayTeam') or {}),
            ]
            for team, sofa_team in pairs:
                sofa_team_id = sofa_team.get('id')
                if not sofa_team_id:
                    continue
                if team.sofascore_id is None:
                    team.sofascore_id = sofa_team_id
                    team.save(update_fields=['sofascore_id'])
                elif team.sofascore_id != sofa_team_id:
                    warnings.append(
                        f"Team '{team.name}' already has sofascore_id={team.sofascore_id}, "
                        f"found {sofa_team_id} for this match, not overwriting"
                    )
        return warnings

    async def _link_match(self, match, sofa_match):
        warnings = await sync_to_async(self._link_match_sync)(match, sofa_match)
        for warning in warnings:
            self.stdout.write(self.style.WARNING(f"  [WARN] {warning}"))

    async def _enrich_match(self, match, event_id, threshold):
        momentum = await self.api.get_match_graph(event_id)
        shotmap = await self.api.get_match_shotmap(event_id)
        best_players = await self.api.get_match_best_players(event_id)

        fields = {}
        if momentum:
            fields['momentum_graph'] = momentum
        if shotmap:
            fields['shotmap_data'] = shotmap
        if best_players:
            fields['best_players'] = best_players

        if fields:
            for key, value in fields.items():
                setattr(match, key, value)
            await sync_to_async(match.save)(update_fields=list(fields.keys()))

        try:
            lineups = await self.api.get_partido_lineups(event_id)
        except Exception as exc:
            self.stdout.write(self.style.WARNING(
                f"  [WARN] No lineups for {match} (event {event_id}): {exc}"
            ))
            lineups = None
        if lineups:
            await self._fill_player_stats(match, lineups, threshold)

    async def _fill_player_stats(self, match, lineups, threshold):
        await self._fill_team_player_stats(match, match.home_team, lineups.get('home') or {}, threshold)
        await self._fill_team_player_stats(match, match.away_team, lineups.get('away') or {}, threshold)

    async def _fill_team_player_stats(self, match, team, lineup_data, threshold):
        entries = list(lineup_data.get('players') or []) + list(lineup_data.get('substitutes') or [])
        if not entries:
            return

        existing = await sync_to_async(list)(
            MatchPlayerStats.objects.filter(match=match, team=team).select_related('player')
        )
        if not existing:
            return

        for entry in entries:
            player_info = entry.get('player') or {}
            name = player_info.get('name')
            if not name:
                continue

            best_mps, best_score = None, 0
            for mps in existing:
                score = _fuzzy_score(mps.player.name, name)
                if score > best_score:
                    best_score, best_mps = score, mps

            if best_mps is None or best_score < threshold:
                continue

            statistics = entry.get('statistics') or {}
            rating = _to_float(statistics.get('rating'))
            xg = _to_float(statistics.get('expectedGoals'))
            xa = _to_float(statistics.get('expectedAssists'))

            update_fields = {}
            if best_mps.rating is None and rating is not None:
                update_fields['rating'] = rating
            if best_mps.xg is None and xg is not None:
                update_fields['xg'] = xg
            if best_mps.xa is None and xa is not None:
                update_fields['xa'] = xa

            if update_fields:
                for key, value in update_fields.items():
                    setattr(best_mps, key, value)
                await sync_to_async(best_mps.save)(update_fields=list(update_fields.keys()))

            sofa_player_id = player_info.get('id')
            if sofa_player_id and best_mps.player.sofascore_id is None:
                best_mps.player.sofascore_id = sofa_player_id
                await sync_to_async(best_mps.player.save)(update_fields=['sofascore_id'])

    def _print_summary(self):
        self.stdout.write('')
        self.stdout.write('=' * 70)
        self.stdout.write(self.style.SUCCESS('RESUMEN complement_sofascore'))
        self.stdout.write('=' * 70)
        self.stdout.write(f"Matches enriquecidos: {self.stats['linked']}")
        self.stdout.write(f"Matches ya completos (saltados): {self.stats['skipped_complete']}")
        self.stdout.write(f"Matches ambiguos/no encontrados: {len(self.stats['ambiguous'])}")
        for item in self.stats['ambiguous']:
            self.stdout.write(
                f"  - {item['competition']} {item['date']} {item['home']} vs "
                f"{item['away']}: {item['reason']}"
            )
        if self.stats['errors']:
            self.stdout.write(self.style.ERROR(f"Errores: {len(self.stats['errors'])}"))
            for err in self.stats['errors']:
                self.stdout.write(f"  - {err}")
        self.stdout.write('=' * 70)
