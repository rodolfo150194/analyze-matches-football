"""
Comando Django para normalizar Match.players_data (JSON crudo de
API-Football fixtures/players) hacia los campos de rendimiento de
MatchPlayerStats.

No pega contra la API. Requiere que el partido ya tenga filas de
MatchPlayerStats creadas por normalize_match_lineups (identidad: titular/
suplente, dorsal, posición, goles/asistencias/tarjetas via MatchIncident)
-- este comando solo ACTUALIZA esas filas existentes con las métricas de
rendimiento que /fixtures/lineups no trae (shots, passes, tackles, duels,
dribbles, fouls, rating, minutos reales). Un partido sin fila de
MatchPlayerStats para un jugador se saltea (no crea filas nuevas).

goals/assists/yellow_card/red_card NO se tocan acá -- siguen viniendo de
MatchIncident (ver normalize_match_lineups.py); ver
APIFootball.parse_fixture_players para el detalle de qué campos de
MatchPlayerStats este endpoint no cubre.

Idempotente: correr dos veces sobre el mismo partido pisa los mismos
valores, no duplica nada -- no hay checkpoint/flag de "ya normalizado", se
reprocesan todos los partidos con players_data en cada corrida.

--since-days N filtra por Match.utc_date (no stats_synced_at -- ver
sync_scheduled.py para el porque). Sin el flag (default None) es
unbounded, pensado para el backfill manual; sync_scheduled lo pasa con
settings.NORMALIZE_PLAYERS_LOOKBACK_DAYS. Se aplica despues de
--competitions y antes de --limit (Django no permite filtrar un
queryset ya slice-ado).

Uso:
    python manage.py normalize_match_players --dry-run
    python manage.py normalize_match_players --competitions PL --limit 50
    python manage.py normalize_match_players --since-days 7
"""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from predictions.api_football import APIFootball
from predictions.models import Match, MatchPlayerStats, Player

UPDATE_FIELDS = [
    'rating', 'minutes_played', 'shots', 'shots_on_target',
    'passes_attempted', 'key_passes', 'tackles', 'interceptions',
    'blocked_shots', 'duels_won', 'duels_lost', 'dribbles_successful',
    'dribbles_attempted', 'was_fouled', 'fouls_committed', 'offsides',
    'saves',
]


class Command(BaseCommand):
    help = 'Normaliza Match.players_data hacia los campos de rendimiento de MatchPlayerStats'

    def add_arguments(self, parser):
        parser.add_argument(
            '--competitions',
            type=str,
            default=None,
            help='Codigos de competicion separados por coma (default: todas)',
        )
        parser.add_argument(
            '--since-days',
            type=int,
            default=None,
            help='Solo partidos con utc_date en los ultimos N dias (default: todos)',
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
            players_data__isnull=False,
            id__in=MatchPlayerStats.objects.values('match_id'),
        ).select_related('competition')

        competitions = options.get('competitions')
        if competitions:
            codes = [c.strip() for c in competitions.split(',') if c.strip()]
            pending = pending.filter(competition__code__in=codes)

        since_days = options.get('since_days')
        if since_days:
            pending = pending.filter(utc_date__gte=timezone.now() - timedelta(days=since_days))

        limit = options.get('limit')
        if limit:
            pending = pending[:limit]

        dry_run = options['dry_run']
        total_matches = 0
        total_rows = 0
        skipped_no_row = 0

        for match in pending:
            rows = APIFootball.parse_fixture_players(match.players_data)
            if not rows:
                continue

            existing = {
                mps.player_id: mps
                for mps in MatchPlayerStats.objects.filter(match=match)
            }

            player_id_by_api_id = dict(
                Player.objects.filter(
                    api_id__in=[row['player_api_id'] for row in rows]
                ).values_list('api_id', 'id')
            )

            to_update = []
            for row in rows:
                player_id = player_id_by_api_id.get(row['player_api_id'])
                if player_id is None or player_id not in existing:
                    skipped_no_row += 1
                    continue

                mps = existing[player_id]
                for field in UPDATE_FIELDS:
                    setattr(mps, field, row[field])
                to_update.append(mps)

            if not to_update:
                continue

            if dry_run:
                self.stdout.write(
                    f"[dry-run] {match}: {len(to_update)} filas a actualizar "
                    f"(de {len(rows)} jugadores en players_data)"
                )
            else:
                MatchPlayerStats.objects.bulk_update(to_update, UPDATE_FIELDS)

            total_matches += 1
            total_rows += len(to_update)

        verb = 'Se actualizarian' if dry_run else 'Actualizadas'
        self.stdout.write(self.style.SUCCESS(
            f"{verb} {total_rows} filas de MatchPlayerStats en {total_matches} partidos "
            f"({skipped_no_row} jugadores salteados por no tener fila previa de MatchPlayerStats)"
        ))
