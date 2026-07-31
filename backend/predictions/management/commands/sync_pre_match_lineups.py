"""
Comando Django que trae alineaciones confirmadas (API-Football
`/fixtures/lineups`) para partidos SCHEDULED proximos a arrancar, para
mostrarlas en el frontend antes del kickoff.

Ventana de partidos candidatos (`utc_date`): entre `now - LOOKBACK_MINUTES`
y `now + LOOKAHEAD_MINUTES`. El limite inferior es un margen de gracia
post-kickoff (el status de Match puede tardar un tick de sync_scheduled en
pasar a IN_PLAY). El limite superior da varios ticks (al intervalo default
de SYNC_INTERVAL_SECONDS, 15min) para encontrar la confirmacion de
API-Football, que normalmente aparece ~60min antes del partido pero a
veces mas tarde.

Un partido sin alineaciones todavia (`get_fixture_lineups` devuelve None)
se deja intacto para reintentar en el proximo tick.

Uso:
    python manage.py sync_pre_match_lineups
    python manage.py sync_pre_match_lineups --competitions PL,CL --dry-run
"""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from predictions.api_football import APIFootball, DailyQuotaExhausted
from predictions.models import Match

LOOKBACK_MINUTES = 20
LOOKAHEAD_MINUTES = 75


class Command(BaseCommand):
    help = 'Trae alineaciones confirmadas (API-Football) para partidos SCHEDULED proximos a arrancar'

    def add_arguments(self, parser):
        parser.add_argument(
            '--competitions',
            type=str,
            default=None,
            help='Codigos de competicion separados por coma (default: todas)',
        )
        parser.add_argument(
            '--season',
            type=int,
            default=None,
            help='Filtrar por season',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            default=False,
            help='No escribir en la base, solo mostrar lo que se haria',
        )

    def handle(self, *args, **options):
        now = timezone.now()
        pending = Match.objects.filter(
            status='SCHEDULED',
            lineups_data__isnull=True,
            utc_date__gte=now - timedelta(minutes=LOOKBACK_MINUTES),
            utc_date__lte=now + timedelta(minutes=LOOKAHEAD_MINUTES),
        ).order_by('utc_date')

        competitions = options.get('competitions')
        if competitions:
            codes = [c.strip() for c in competitions.split(',') if c.strip()]
            pending = pending.filter(competition__code__in=codes)

        season = options.get('season')
        if season is not None:
            pending = pending.filter(season=season)

        dry_run = options['dry_run']
        total = pending.count()

        if dry_run:
            self.stdout.write(f"[dry-run] Would check lineups for {total} matches")
            return

        api = APIFootball()
        checked = 0
        fetched = 0

        for match in pending:
            checked += 1
            try:
                lineups = api.get_fixture_lineups(match.api_id)
            except DailyQuotaExhausted:
                self.stdout.write(self.style.WARNING(
                    f"Daily quota exhausted while fetching pre-match lineups; "
                    f"halting sync_pre_match_lineups for this run "
                    f"({fetched}/{checked} matches fetched so far)."
                ))
                break

            if not lineups:
                continue

            match.lineups_data = lineups
            match.save(update_fields=['lineups_data'])
            fetched += 1

        self.stdout.write(self.style.SUCCESS(
            f"sync_pre_match_lineups: {checked} partidos revisados, "
            f"{fetched} alineaciones obtenidas, {total - fetched} siguen pendientes"
        ))
