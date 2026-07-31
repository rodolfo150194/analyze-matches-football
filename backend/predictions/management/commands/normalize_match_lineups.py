"""
Comando Django para normalizar Match.lineups_data (JSON crudo de
API-Football) hacia filas de MatchPlayerStats.

No pega contra la API. Requiere que el partido ya tenga MatchIncident
normalizado (ver normalize_match_events) para saber quien entro/salio en
las sustituciones y para backfillear goles/asistencias/tarjetas -- un
partido sin incidentes se saltea (no hay forma confiable de saber que
suplentes llegaron a jugar).

lineups_data solo da identidad/rol (titular, suplente, dorsal, linea
G/D/M/F); no trae pases/duelos/toques -- eso viene de /fixtures/players
(fuera de alcance aca). minutes_played es una aproximacion (ver
_estimate_minutes): heuristica basada en el minuto de la sustitucion y en
si el partido fue a tiempo extra segun sus propios incidentes, no un dato
reportado directamente por la API para este endpoint.

Uso:
    python manage.py normalize_match_lineups --dry-run
    python manage.py normalize_match_lineups --competitions PL --limit 50
"""

from django.core.management.base import BaseCommand

from predictions.api_football import APIFootball
from predictions.models import Match, MatchIncident, MatchPlayerStats, Player, Team


class Command(BaseCommand):
    help = 'Normaliza Match.lineups_data hacia MatchPlayerStats'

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

    def handle(self, *args, **options):
        pending = Match.objects.filter(
            lineups_data__isnull=False,
        ).exclude(
            id__in=MatchPlayerStats.objects.values('match_id')
        ).select_related('home_team', 'away_team', 'competition')

        competitions = options.get('competitions')
        if competitions:
            codes = [c.strip() for c in competitions.split(',') if c.strip()]
            pending = pending.filter(competition__code__in=codes)

        limit = options.get('limit')
        if limit:
            pending = pending[:limit]

        dry_run = options['dry_run']
        total_matches = 0
        total_rows = 0
        skipped_no_incidents = 0

        for match in pending:
            if not match.incidents.exists():
                skipped_no_incidents += 1
                continue

            rows = APIFootball.parse_lineups(match.lineups_data)
            if not rows:
                continue

            stats_objs = self._build_match_player_stats(match, rows)
            if not stats_objs:
                continue

            if dry_run:
                self.stdout.write(
                    f"[dry-run] {match}: {len(stats_objs)} filas "
                    f"(de {len(rows)} jugadores en lineup)"
                )
            else:
                MatchPlayerStats.objects.bulk_create(stats_objs)

            total_matches += 1
            total_rows += len(stats_objs)

        verb = 'Se crearian' if dry_run else 'Creadas'
        self.stdout.write(self.style.SUCCESS(
            f"{verb} {total_rows} filas de MatchPlayerStats en {total_matches} partidos "
            f"({skipped_no_incidents} partidos salteados por no tener MatchIncident)"
        ))

    def _estimate_minutes(self, incident_times):
        """Heuristica de duracion total del partido: 120' si algun
        incidente ocurrio pasado el minuto 90 (tiempo extra), 90' en caso
        contrario. No es un dato reportado por la API para este endpoint."""
        max_time = max(incident_times, default=90)
        return 120 if max_time > 90 else 90

    def _build_match_player_stats(self, match, lineup_rows):
        incidents = list(match.incidents.select_related('player', 'assist_player', 'player_in', 'player_out'))

        total_minutes = self._estimate_minutes([inc.time for inc in incidents])

        sub_on_time = {}   # player_id (Player.pk) -> minuto que entro
        sub_off_time = {}  # player_id -> minuto que salio
        goals_count = {}
        assists_count = {}
        yellow = set()
        red = set()

        for inc in incidents:
            if inc.incident_type == 'substitution':
                if inc.player_in_id:
                    sub_on_time[inc.player_in_id] = inc.time
                if inc.player_out_id:
                    sub_off_time[inc.player_out_id] = inc.time
            elif inc.incident_type in ('goal', 'penalty'):
                if inc.player_id:
                    goals_count[inc.player_id] = goals_count.get(inc.player_id, 0) + 1
                if inc.assist_player_id:
                    assists_count[inc.assist_player_id] = assists_count.get(inc.assist_player_id, 0) + 1
            elif inc.incident_type == 'yellowCard' and inc.player_id:
                yellow.add(inc.player_id)
            elif inc.incident_type == 'redCard' and inc.player_id:
                red.add(inc.player_id)

        team_cache = {}

        def get_team(api_id):
            if api_id not in team_cache:
                team_cache[api_id] = Team.objects.filter(api_id=api_id).first()
            return team_cache[api_id]

        player_cache = {}

        def get_player(api_id):
            if api_id not in player_cache:
                player_cache[api_id] = Player.objects.filter(api_id=api_id).first()
            return player_cache[api_id]

        objs = []
        seen_player_ids = set()
        for row in lineup_rows:
            player = get_player(row['player_api_id'])
            if player is None:
                continue

            if player.id in seen_player_ids:
                # API-Football a veces repite el mismo player_api_id en
                # startXI y substitutes para el mismo partido (visto en
                # Super Lig turca) -- nos quedamos con la primera aparicion
                # para no violar el unique (match, player).
                continue

            team = get_team(row['team_api_id'])
            if team is None:
                continue

            if row['started']:
                started, substitute = True, False
                minutes_played = sub_off_time.get(player.id, total_minutes)
            else:
                if player.id not in sub_on_time:
                    # Suplente que nunca entro -- no jugo, no se crea fila.
                    continue
                started, substitute = False, True
                minutes_played = total_minutes - sub_on_time[player.id]

            seen_player_ids.add(player.id)
            objs.append(MatchPlayerStats(
                match=match,
                player=player,
                team=team,
                started=started,
                substitute=substitute,
                minutes_played=max(minutes_played, 0),
                position=row['position'] or '',
                shirt_number=row['shirt_number'],
                goals=goals_count.get(player.id, 0),
                assists=assists_count.get(player.id, 0),
                yellow_card=player.id in yellow,
                red_card=player.id in red,
            ))

        return objs
