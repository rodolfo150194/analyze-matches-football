"""
Comando Django para normalizar Match.events_data (JSON crudo de
API-Football) hacia filas de MatchIncident.

No pega contra la API -- events_data ya esta guardado en la base desde la
fase 'detail' de sync_apifootball; esto solo lo parsea con
APIFootball.parse_events() y lo persiste en el modelo estructurado que ya
existia pero quedaba vacio para partidos de esta fuente.

Uso:
    python manage.py normalize_match_events --dry-run
    python manage.py normalize_match_events --competitions PL,CL --limit 50
"""

from django.core.management.base import BaseCommand

from predictions.api_football import APIFootball
from predictions.models import Match, MatchIncident, Player, Team


class Command(BaseCommand):
    help = 'Normaliza Match.events_data hacia MatchIncident'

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
                'Reprocesar partidos que YA tienen MatchIncident (borra y '
                'recrea). Util para re-vincular jugadores despues de correr '
                '"sync_apifootball players", ya que la primera pasada pudo '
                'haber corrido con la tabla Player vacia.'
            ),
        )

    def handle(self, *args, **options):
        force = options['force']

        pending = Match.objects.filter(
            events_data__isnull=False,
        ).select_related('home_team', 'away_team', 'competition')

        if not force:
            # Idempotencia por defecto: un partido ya normalizado tiene >=1
            # MatchIncident. exclude() evita reprocesar sin necesitar un
            # campo/sentinel nuevo en Match -- el conteo de incidents ya es
            # la fuente de verdad. --force salta este filtro a proposito.
            pending = pending.exclude(id__in=MatchIncident.objects.values('match_id'))

        competitions = options.get('competitions')
        if competitions:
            codes = [c.strip() for c in competitions.split(',') if c.strip()]
            pending = pending.filter(competition__code__in=codes)

        limit = options.get('limit')
        if limit:
            pending = pending[:limit]

        dry_run = options['dry_run']
        total_matches = 0
        total_incidents = 0

        for match in pending:
            if not match.events_data:
                continue

            rows = APIFootball.parse_events(match.events_data)
            if not rows:
                continue

            incidents = self._build_incidents(match, rows)

            if dry_run:
                self.stdout.write(
                    f"[dry-run] {match}: {len(incidents)} incidentes "
                    f"(de {len(rows)} eventos crudos)"
                )
            else:
                if force:
                    match.incidents.all().delete()
                MatchIncident.objects.bulk_create(incidents)

            total_matches += 1
            total_incidents += len(incidents)

        verb = 'Se normalizarian' if dry_run else 'Normalizados'
        self.stdout.write(self.style.SUCCESS(
            f"{verb} {total_incidents} incidentes en {total_matches} partidos"
        ))

    def _build_incidents(self, match, rows):
        """Construye MatchIncident (sin guardar) para un partido, resolviendo
        Team/Player por api_id y calculando el marcador corriente."""
        home_api_id = match.home_team.api_id
        away_api_id = match.away_team.api_id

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

        incidents = []
        score_home, score_away = 0, 0

        for row in rows:
            team_api_id = row['team_api_id']
            is_home = team_api_id == home_api_id

            if row['is_scoring_goal']:
                if is_home:
                    score_home += 1
                elif team_api_id == away_api_id:
                    score_away += 1

            incident_type = row['incident_type']
            player = get_player(row['player_api_id'])
            assist_player = None
            player_in = None
            player_out = None

            if incident_type == 'substitution':
                # Verificado con datos reales: `player` = sale, `assist` = entra.
                player_out = player
                player_in = get_player(row['assist_api_id'])
                player = None
            elif row['assist_api_id'] is not None:
                assist_player = get_player(row['assist_api_id'])

            incidents.append(MatchIncident(
                match=match,
                player=player,
                team=get_team(team_api_id),
                incident_type=incident_type,
                time=row['time'] or 0,
                time_added=row['time_added'],
                score_home=score_home if row['is_scoring_goal'] else None,
                score_away=score_away if row['is_scoring_goal'] else None,
                assist_player=assist_player,
                player_in=player_in,
                player_out=player_out,
                is_home=is_home,
                description=row['comments'] or (
                    row['raw_detail'] if incident_type == 'var' else None
                ),
            ))

        return incidents
