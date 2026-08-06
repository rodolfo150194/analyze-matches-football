"""
Fits and persists per-team, per-venue market rates via `fit_market_rates`
(Fase 2 "market-rates-engine", Slice C1).

Leakage is prevented by construction: `--as-of` is a required argument
(raises `CommandError` if omitted or malformed) and only matches strictly
before it (`utc_date__lt`) are ever collected -- same-day and future
matches never leak in (design D5).

Each market has its own dedicated queryset gate, on THAT market's fields
only, read with `is not None` checks -- never a shared/broader filter and
never Python truthiness. This fixes two `enhanced_features.get_advanced_stats`
defects: line ~123 filters every market on `corners_home__isnull=False`
regardless of which market is being read, and lines ~144-158 use truthy
`if match.corners_home:` which silently discards legitimate 0 values
(design D7).

No `--min-matches` gate: a team with a single qualifying match still gets
a row, with `matches_played=1` (design D6) -- `fit_market_rates`'s
shrinkage already handles thin samples.

Usage:
    python manage.py calculate_market_rates --market corners --as-of 2024-08-01
    python manage.py calculate_market_rates --market goals --as-of 2024-08-01 --competition PL --season 2024
"""
from collections import defaultdict
from datetime import datetime, time

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.utils.dateparse import parse_date

from predictions.ml.market_rates import fit_market_rates
from predictions.models import Competition, Match, TeamMarketRate

# market_key -> (home_field, away_field). For 'cards', these are the gate
# fields (yellow); the actual value adds red_cards separately below.
_MARKET_FIELDS = {
    'goals': ('home_score', 'away_score'),
    'corners': ('corners_home', 'corners_away'),
    'shots': ('shots_home', 'shots_away'),
    'sot': ('shots_on_target_home', 'shots_on_target_away'),
    'cards': ('yellow_cards_home', 'yellow_cards_away'),
}


class Command(BaseCommand):
    help = (
        'Fits per-team/venue attack/defense rates (IPF) for one market and '
        'upserts them into TeamMarketRate.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--market', type=str, required=True,
                             choices=['goals', 'corners', 'shots', 'sot', 'cards'],
                             help='Market to fit rates for.')
        parser.add_argument('--as-of', type=str, required=True,
                             help='Cutoff date (YYYY-MM-DD). Only matches strictly before '
                                  'this date are used -- required, no default, to prevent leakage.')
        parser.add_argument('--competition', type=str, default=None,
                             help='Competition code. Omit to process all competitions.')
        parser.add_argument('--season', type=int, default=None,
                             help='Season year. Omit to process all seasons.')

    def handle(self, *args, **options):
        market_key = options['market']
        as_of_raw = options.get('as_of')
        as_of_date = parse_date(as_of_raw) if as_of_raw else None
        if as_of_date is None:
            raise CommandError(
                f"--as-of is required and must be a valid date (YYYY-MM-DD), got {as_of_raw!r}"
            )
        as_of_cutoff = timezone.make_aware(datetime.combine(as_of_date, time.min))

        matches_qs = Match.objects.filter(
            status='FINISHED', utc_date__lt=as_of_cutoff,
        )

        if options['competition']:
            competition = Competition.objects.filter(code=options['competition']).first()
            if competition is None:
                raise CommandError(f"Competition '{options['competition']}' not found")
            matches_qs = matches_qs.filter(competition=competition)
        if options['season'] is not None:
            matches_qs = matches_qs.filter(season=options['season'])

        home_field, away_field = _MARKET_FIELDS[market_key]

        groups = defaultdict(list)  # (competition_id, season) -> rows
        for match in matches_qs:
            home_raw = getattr(match, home_field)
            away_raw = getattr(match, away_field)
            if home_raw is None or away_raw is None:
                continue
            if market_key == 'cards':
                home_value = home_raw + (match.red_cards_home or 0)
                away_value = away_raw + (match.red_cards_away or 0)
            else:
                home_value = home_raw
                away_value = away_raw
            groups[(match.competition_id, match.season)].append({
                'home_team_id': match.home_team_id,
                'away_team_id': match.away_team_id,
                'home_value': home_value,
                'away_value': away_value,
            })

        rows_written = 0
        for (competition_id, season), rows in groups.items():
            result = fit_market_rates(rows, market_key)
            for team_id, entry in result['teams'].items():
                for venue in ('home', 'away'):
                    if venue not in entry:
                        continue
                    TeamMarketRate.objects.update_or_create(
                        team_id=team_id, competition_id=competition_id, season=season,
                        market_key=market_key, venue=venue,
                        defaults={
                            'attack_rate': entry[venue]['attack'],
                            'defense_rate': entry[venue]['defense'],
                            'matches_played': entry[venue]['matches'],
                        },
                    )
                    rows_written += 1

        self.stdout.write(
            f"calculate_market_rates: market={market_key} as_of={as_of_date} "
            f"groups={len(groups)} rows_written={rows_written}"
        )
