"""
Comando Django para normalizar Match.injuries_data (JSON crudo de
API-Football /fixtures/injuries) hacia filas de MatchInjury.

No pega contra la API -- injuries_data ya esta guardado en la base desde
la fase 'detail' de sync_apifootball; esto solo lo parsea con
APIFootball.parse_injuries() y lo persiste en el modelo estructurado.

A diferencia de normalize_match_events/normalize_match_lineups, este
comando no depende de que el partido tenga MatchIncident: cada entrada de
/fixtures/injuries ya trae su propio player/team, no requiere cruzarse
con otro dato del partido para resolverse.

Uso:
    python manage.py normalize_match_injuries --dry-run
    python manage.py normalize_match_injuries --competitions PL,CL --limit 50
"""

from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q

from predictions.api_football import APIFootball
from predictions.models import Match, MatchInjury, Player, Team


class Command(BaseCommand):
    help = 'Normaliza Match.injuries_data hacia MatchInjury'

    def add_arguments(self, parser):
        parser.add_argument(
            '--competitions',
            type=str,
            default=None,
            help='Codigos de competicion separados por coma (default: todas)',
        )
        parser.add_argument(
            '--limit',
            type=int,
            default=None,
            help='Maximo de partidos a procesar (util para probar)',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            default=False,
            help='No escribir en la base, solo mostrar lo que se haria',
        )
        parser.add_argument(
            '--force',
            action='store_true',
            default=False,
            help=(
                'Reprocesar partidos que YA tienen MatchInjury (borra y '
                'recrea). Util para re-vincular jugadores despues de correr '
                '"sync_apifootball players", ya que la primera pasada pudo '
                'haber corrido con la tabla Player vacia.'
            ),
        )

    def handle(self, *args, **options):
        force = options['force']

        pending = Match.objects.filter(
            injuries_data__isnull=False,
        ).select_related('home_team', 'away_team', 'competition')

        if not force:
            # SCHEDULED matches are reprocessed every run -- absences change
            # daily pre-kickoff, and there are few of them. FINISHED matches
            # with existing MatchInjury rows are skipped (historical,
            # immutable), same idempotency as normalize_match_events (design
            # D3 'Pending scope').
            pending = pending.filter(
                Q(status='SCHEDULED') | ~Q(id__in=MatchInjury.objects.values('match_id'))
            )

        competitions = options.get('competitions')
        if competitions:
            codes = [c.strip() for c in competitions.split(',') if c.strip()]
            pending = pending.filter(competition__code__in=codes)

        limit = options.get('limit')
        if limit:
            pending = pending[:limit]

        dry_run = options['dry_run']
        total_matches = 0
        total_injuries = 0

        for match in pending:
            # injuries_data puede ser una lista vacia (partido sin
            # ausencias reportadas) -- eso es un resultado valido, no un
            # "sin sincronizar"; se cuenta como procesado igual, solo no
            # genera filas.
            if match.injuries_data is None:
                continue

            rows = APIFootball.parse_injuries(match.injuries_data)

            objs = self._build_match_injuries(match, rows)

            if dry_run:
                self.stdout.write(
                    f"[dry-run] {match}: {len(objs)} ausencias "
                    f"(de {len(rows)} entradas crudas)"
                )
            else:
                # Empty-response guard (design D3): a freshly-empty parse
                # against a match that already has rows is treated as a
                # transient failure, not "everyone is fit" -- skip the
                # delete so a stale-but-real list isn't silently wiped.
                # --force bypasses the guard (explicit data correction).
                skip_empty_guard = not objs and not force and match.injuries.exists()

                if not skip_empty_guard:
                    # Refresh-aware: delete+recreate per match inside one
                    # transaction (design D3) -- disappeared absentees
                    # vanish for free, and the atomic block closes the
                    # read-race a bare delete-then-create would have
                    # against concurrent readers.
                    with transaction.atomic():
                        match.injuries.all().delete()
                        if objs:
                            MatchInjury.objects.bulk_create(objs)

            total_matches += 1
            total_injuries += len(objs)

        verb = 'Se normalizarian' if dry_run else 'Normalizadas'
        self.stdout.write(self.style.SUCCESS(
            f"{verb} {total_injuries} ausencias en {total_matches} partidos"
        ))

    def _build_match_injuries(self, match, rows):
        """Construye MatchInjury (sin guardar) para un partido, resolviendo
        Team/Player por api_id. `player_name` siempre se guarda (viene de
        la API), `player` queda null si no matchea ningun Player conocido
        -- no bloquea la fila, a diferencia de MatchIncident/
        MatchPlayerStats donde un Player faltante descarta la fila entera."""
        team_cache = {}
        player_cache = {}

        def get_team(api_id):
            if api_id not in team_cache:
                team_cache[api_id] = Team.objects.filter(api_id=api_id).first()
            return team_cache[api_id]

        def get_player(api_id):
            if api_id is None:
                return None
            if api_id not in player_cache:
                player_cache[api_id] = Player.objects.filter(api_id=api_id).first()
            return player_cache[api_id]

        objs = []
        seen = set()
        for row in rows:
            player_name = row['player_name'] or 'Unknown'
            team = get_team(row['team_api_id'])

            # Mismo dedup key que unique_together en MatchInjury -- evita
            # que bulk_create truene si la API devuelve la misma entrada
            # dos veces para un mismo partido (visto en respuestas reales
            # de /injuries en partidos con VAR/reprocesamiento).
            dedup_key = (player_name, team.id if team else None)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)

            objs.append(MatchInjury(
                match=match,
                player=get_player(row['player_api_id']),
                team=team,
                player_name=player_name,
                injury_type=row['injury_type'] or 'Unknown',
                reason=row['reason'],
            ))

        return objs
