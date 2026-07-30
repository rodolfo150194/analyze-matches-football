"""
Comando Django para normalizar Match.odds_data (JSON crudo de API-Football
/odds) hacia filas de MatchOddsApiFootball (Bet365 + Pinnacle, 1X2 + Over/
Under 2.5 + Corners Over/Under).

No pega contra la API -- odds_data ya esta guardado en la base desde la
accion 'odds' de sync_apifootball; esto solo lo parsea con
APIFootball.parse_fixture_odds() y lo persiste en el modelo estructurado.
Los 5 campos de corners (sdd/value-bets-corners-shots) pasan por el mismo
`defaults={**fields}` sin cambios de codigo -- parse_fixture_odds() ya los
incluye en el dict que devuelve.

Un partido con odds_data pero sin cobertura de Bet365/Pinnacle para los
mercados soportados (Match Winner, Goals Over/Under, Corners Over Under) no
genera fila -- parse_fixture_odds() devuelve todos los campos en None y eso
no cuenta como "normalizado" (a diferencia de normalize_match_injuries,
donde una lista vacia SI es un resultado valido).

Uso:
    python manage.py normalize_match_odds --dry-run
    python manage.py normalize_match_odds --competitions PL,CL --limit 50
    python manage.py normalize_match_odds --force
"""

from django.core.management.base import BaseCommand
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from predictions.api_football import APIFootball
from predictions.models import Match, MatchOddsApiFootball


class Command(BaseCommand):
    help = 'Normaliza Match.odds_data hacia MatchOddsApiFootball (Bet365/Pinnacle, 1X2 + O/U 2.5 + Corners O/U)'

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
            help='Reprocesar partidos que YA tienen MatchOddsApiFootball (sobreescribe con el odds_data actual).',
        )

    def handle(self, *args, **options):
        force = options['force']

        pending = Match.objects.filter(
            odds_data__isnull=False,
        ).select_related('home_team', 'away_team', 'competition')

        if not force:
            pending = pending.exclude(id__in=MatchOddsApiFootball.objects.values('match_id'))

        competitions = options.get('competitions')
        if competitions:
            codes = [c.strip() for c in competitions.split(',') if c.strip()]
            pending = pending.filter(competition__code__in=codes)

        limit = options.get('limit')
        if limit:
            pending = pending[:limit]

        dry_run = options['dry_run']
        total_seen = 0
        total_written = 0

        for match in pending:
            total_seen += 1
            fields = APIFootball.parse_fixture_odds(match.odds_data)
            if not fields:
                continue

            fetched_at_raw = fields.pop('fetched_at', None)
            if not any(value is not None for value in fields.values()):
                # odds_data trae bookmakers pero ninguno es Bet365/Pinnacle,
                # o no tienen los mercados soportados -- nada que persistir.
                continue

            fetched_at = parse_datetime(fetched_at_raw) if fetched_at_raw else timezone.now()

            if dry_run:
                self.stdout.write(f"[dry-run] {match}: {fields}")
                total_written += 1
                continue

            MatchOddsApiFootball.objects.update_or_create(
                match=match,
                defaults={**fields, 'fetched_at': fetched_at},
            )
            total_written += 1

        verb = 'Se normalizarian' if dry_run else 'Normalizadas'
        self.stdout.write(self.style.SUCCESS(
            f"{verb} cuotas de {total_written}/{total_seen} partidos con odds_data"
        ))
