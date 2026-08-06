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

Slice C2 adds a per-(competition, season) verification report, printed
after the fit/upsert loop: (1) the reproduction ratio `sum(mu)/sum(real)`
on the fitted (training) rows, (2) a holdout MAE comparison of the new
engine's `mu_total` against the incumbent baseline (`_poisson_mu` for
goals, `_advanced_stats_mu` for corners/shots/cards, none for sot),
evaluated ONLY on matches at/after `--as-of` (design D3 -- never the rows
used to fit), and (3) the `TeamMarketRate` row count for that group. The
report is purely informational: a market that passes the reproduction
gate but loses on MAE still gets its rows written and is flagged
"not-yet-better"; the command's exit code is always 0 regardless of any
market's verdict (design D4).

Usage:
    python manage.py calculate_market_rates --market corners --as-of 2024-08-01
    python manage.py calculate_market_rates --market goals --as-of 2024-08-01 --competition PL --season 2024
"""
from collections import defaultdict
from datetime import datetime, time

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.utils.dateparse import parse_date

from predictions.ml.gaussian_params import _advanced_stats_mu, _poisson_mu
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

_REPRODUCTION_RANGE = (0.98, 1.02)


def _extract_value(match, market_key, home_field, away_field):
    """Per-market gating: both sides `is not None` (never truthiness, never
    a shared filter -- D7). Returns `(None, None)` when the match doesn't
    qualify for `market_key`."""
    home_raw = getattr(match, home_field)
    away_raw = getattr(match, away_field)
    if home_raw is None or away_raw is None:
        return None, None
    if market_key == 'cards':
        return home_raw + (match.red_cards_home or 0), away_raw + (match.red_cards_away or 0)
    return home_raw, away_raw


def _fitted_mu_total(result, home_team_id, away_team_id):
    """`mu_home + mu_away` from the fitted rates, mirroring
    `ml/market_rates.py`'s own model (`mu_home = league_home_avg *
    attack_home[H] * defense_away[A]`, symmetric for `mu_away`). Returns
    `None` if either team lacks the required venue-specific entry."""
    teams = result['teams']
    home_entry = teams.get(home_team_id, {}).get('home')
    away_entry = teams.get(away_team_id, {}).get('away')
    if home_entry is None or away_entry is None:
        return None
    mu_home = result['league_home_avg'] * home_entry['attack'] * away_entry['defense']
    mu_away = result['league_away_avg'] * away_entry['attack'] * home_entry['defense']
    return mu_home + mu_away


def _incumbent_mu_total(match, market_key):
    """Returns `(mu_total, found)` for the incumbent baseline. `sot` has no
    incumbent function -- always `(None, False)`. Goals uses `_poisson_mu`
    (`found=False` when a team's `PoissonParams` row is missing);
    corners/shots/cards use `_advanced_stats_mu`, which never raises."""
    if market_key == 'goals':
        _, mu_total, found = _poisson_mu(match)
        return mu_total, found
    if market_key in ('corners', 'shots', 'cards'):
        mu_corners, mu_shots, mu_cards = _advanced_stats_mu(match)
        value = {'corners': mu_corners, 'shots': mu_shots, 'cards': mu_cards}[market_key]
        return value, True
    return None, False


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
            home_value, away_value = _extract_value(match, market_key, home_field, away_field)
            if home_value is None:
                continue
            groups[(match.competition_id, match.season)].append({
                'home_team_id': match.home_team_id,
                'away_team_id': match.away_team_id,
                'home_value': home_value,
                'away_value': away_value,
            })

        rows_written = 0
        group_reports = []
        for (competition_id, season), rows in groups.items():
            result = fit_market_rates(rows, market_key)
            group_rows_written = 0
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
                    group_rows_written += 1

            group_reports.append(self._build_group_report(
                result, rows, competition_id, season, market_key,
                home_field, away_field, as_of_cutoff, group_rows_written,
            ))

        self.stdout.write(
            f"calculate_market_rates: market={market_key} as_of={as_of_date} "
            f"groups={len(groups)} rows_written={rows_written}"
        )
        self._print_report(market_key, group_reports)

    def _build_group_report(self, result, rows, competition_id, season, market_key,
                             home_field, away_field, as_of_cutoff, rows_written):
        """Reproduction ratio on the fitted (training) rows + holdout MAE vs
        the incumbent, evaluated only on matches at/after `as_of_cutoff`
        (design D3 -- never the training rows themselves)."""
        mu_pairs = [
            (r, _fitted_mu_total(result, r['home_team_id'], r['away_team_id']))
            for r in rows
        ]
        valid_pairs = [(r, mu) for r, mu in mu_pairs if mu is not None]
        reproduction_ratio = None
        if valid_pairs:
            actual_sum = sum(r['home_value'] + r['away_value'] for r, _ in valid_pairs)
            if actual_sum:
                mu_sum = sum(mu for _, mu in valid_pairs)
                reproduction_ratio = mu_sum / actual_sum
        in_range = (
            reproduction_ratio is not None
            and _REPRODUCTION_RANGE[0] <= reproduction_ratio <= _REPRODUCTION_RANGE[1]
        )

        has_incumbent = market_key != 'sot'
        new_errors, incumbent_errors = [], []
        if has_incumbent:
            holdout_qs = Match.objects.filter(
                status='FINISHED', utc_date__gte=as_of_cutoff,
                competition_id=competition_id, season=season,
            )
            for match in holdout_qs:
                home_value, away_value = _extract_value(match, market_key, home_field, away_field)
                if home_value is None:
                    continue
                new_mu = _fitted_mu_total(result, match.home_team_id, match.away_team_id)
                if new_mu is None:
                    continue
                incumbent_mu, found = _incumbent_mu_total(match, market_key)
                if not found:
                    continue
                actual_total = home_value + away_value
                new_errors.append(abs(new_mu - actual_total))
                incumbent_errors.append(abs(incumbent_mu - actual_total))

        return {
            'competition_id': competition_id, 'season': season,
            'reproduction_ratio': reproduction_ratio, 'in_range': in_range,
            'rows_written': rows_written, 'has_incumbent': has_incumbent,
            'new_errors': new_errors, 'incumbent_errors': incumbent_errors,
        }

    def _print_report(self, market_key, group_reports):
        self.stdout.write(f"=== calculate_market_rates report: market={market_key} ===")
        for rep in group_reports:
            ratio_text = (
                f"{rep['reproduction_ratio']:.4f}" if rep['reproduction_ratio'] is not None else 'n/a'
            )
            self.stdout.write(
                f"[competition={rep['competition_id']} season={rep['season']}] "
                f"reproduction_ratio={ratio_text} in_range={rep['in_range']} "
                f"rows_written={rep['rows_written']}"
            )
            if not rep['has_incumbent']:
                self.stdout.write(
                    "  holdout_mae: n/a (informational only, no incumbent for sot)"
                )
            elif not rep['new_errors']:
                self.stdout.write("  holdout_mae: n/a (no holdout data)")
            else:
                new_mae = sum(rep['new_errors']) / len(rep['new_errors'])
                incumbent_mae = sum(rep['incumbent_errors']) / len(rep['incumbent_errors'])
                verdict = 'better' if new_mae < incumbent_mae else 'not-yet-better'
                self.stdout.write(
                    f"  holdout_mae: new={new_mae:.4f} incumbent={incumbent_mae:.4f} "
                    f"verdict={verdict}"
                )
