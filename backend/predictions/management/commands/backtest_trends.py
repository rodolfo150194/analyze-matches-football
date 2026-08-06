"""
Walk-forward backtest of the trend/counter-trend badge: per market and
competition, the "fired" trend's next-match hit rate vs the unconditional
base rate (lift) -- A. Also sweeps per-competition confidence-level
candidates and reports which one maximizes lift -- G (design D-8/D-9: one
command, one observation stream, shared between A and G).

Report-only by default -- writes nothing to the DB. `--persist --confirm`
(both required together) upserts the winning G sweep result per competition
into `TrendCalibrationParams`.

Usage:
    python manage.py backtest_trends --start-date 2024-01-01 --end-date 2024-12-31
    python manage.py backtest_trends --start-date 2024-01-01 --end-date 2024-12-31 \
        --competitions PL,PD --markets over_25,btts --threshold 0.75 --json
    python manage.py backtest_trends --start-date 2024-01-01 --end-date 2024-12-31 \
        --persist --confirm
"""
import json as json_module
from datetime import datetime, time

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count
from django.utils import timezone

from predictions.ml.trend_backtest import (
    TREND_THRESHOLD, aggregate_lift, collect_trend_observations, compare_seasonal_leakage,
    sweep_confidence_levels,
)
from predictions.models import Competition, Match, TrendCalibrationParams

DEFAULT_LEVELS = '0.75,0.80,0.85,0.90,0.95'


class Command(BaseCommand):
    help = (
        'Walk-forward backtest of the trend/counter-trend badge: lift vs baseline '
        'per market/competition (A), plus a per-competition confidence-level '
        'calibration sweep (G). Report-only unless --persist --confirm are both passed.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--start-date', type=str, required=True,
                             help='YYYY-MM-DD, inclusive')
        parser.add_argument('--end-date', type=str, required=True,
                             help='YYYY-MM-DD, inclusive')
        parser.add_argument('--competitions', type=str, default=None,
                             help='Comma-separated competition codes (default: all)')
        parser.add_argument('--markets', type=str, default=None,
                             help='Comma-separated TREND_MARKETS keys (default: all)')
        parser.add_argument('--threshold', type=float, default=TREND_THRESHOLD,
                             help=f'Trend "fired" threshold (default: {TREND_THRESHOLD})')
        parser.add_argument('--min-events', type=int, default=20,
                             help='Minimum decidable fire events to report a '
                                  'competition/market (A) or to qualify a candidate '
                                  'confidence level (G) (default: 20)')
        parser.add_argument('--levels', type=str, default=DEFAULT_LEVELS,
                             help='Comma-separated confidence-level candidates for G '
                                  f'(default: {DEFAULT_LEVELS})')
        parser.add_argument('--min-matches', type=int, default=30,
                             help='Minimum distinct evaluated matches a competition '
                                  'needs before G attempts to calibrate it (default: 30)')
        parser.add_argument('--season', type=int, default=None,
                             help='Restrict the observation pool to this season (tier 1). '
                                  'Omitted: all seasons pooled, season=null persisted (tier 2).')
        parser.add_argument('--persist', action='store_true',
                             help='Upsert TrendCalibrationParams for qualifying '
                                  'competitions (requires --confirm too)')
        parser.add_argument('--confirm', action='store_true',
                             help='Required together with --persist to actually write to the DB')
        parser.add_argument('--leakage-report', action='store_true',
                             help='Report-only: for each competition with >=2 seasons, '
                                  'select a confidence level in-sample (season N) and '
                                  're-score it out-of-sample (season N+1). Never '
                                  'persists. Cannot be combined with --season. Implies '
                                  '--data-coverage.')
        parser.add_argument('--data-coverage', action='store_true',
                             help='Report-only: per-competition/season match and '
                                  'decidable-event counts, for verifying coverage '
                                  'before trusting a sweep/leakage result.')
        parser.add_argument('--json', action='store_true',
                             help='Output structured JSON instead of a printed table')

    def handle(self, *args, **options):
        if options['season'] is not None and options['leakage_report']:
            raise CommandError(
                '--season and --leakage-report cannot be combined: a single season '
                'cannot produce a season pair for the leakage comparison.'
            )

        start_date = timezone.make_aware(
            datetime.combine(
                datetime.strptime(options['start_date'], '%Y-%m-%d').date(), time.min,
            ),
        )
        end_date = timezone.make_aware(
            datetime.combine(
                datetime.strptime(options['end_date'], '%Y-%m-%d').date(), time.max,
            ),
        )
        competitions = options['competitions'].split(',') if options['competitions'] else None
        markets = options['markets'].split(',') if options['markets'] else None

        season = options['season']
        observations = collect_trend_observations(
            start_date, end_date, competitions=competitions, markets=markets,
            threshold=options['threshold'],
        )
        scoped = (
            [o for o in observations if o['season'] == season]
            if season is not None else observations
        )
        report = aggregate_lift(scoped, by_competition=True)
        gated = self._apply_min_events_gate(report, options['min_events'])

        levels = sorted(float(level) for level in options['levels'].split(','))
        sweep_results = self._sweep_by_competition(
            scoped, levels, options['min_events'], options['min_matches'],
        )

        show_coverage = options['data_coverage'] or options['leakage_report']
        coverage_rows = (
            self._data_coverage(start_date, end_date, competitions, observations)
            if show_coverage else None
        )
        leakage_entries = (
            compare_seasonal_leakage(
                observations, levels, options['min_events'], options['min_matches'],
            )
            if options['leakage_report'] else None
        )

        if options['json']:
            json_report = dict(gated)
            json_report['confidence_calibration'] = sweep_results
            if season is not None:
                json_report['calibration_scope'] = {'season': season}
            if leakage_entries is not None:
                json_report['leakage_report'] = leakage_entries
            if coverage_rows is not None:
                json_report['data_coverage'] = coverage_rows
            self.stdout.write(json_module.dumps(json_report, default=str))
        else:
            self._print_table(gated)
            self._print_sweep_table(sweep_results, season)
            if leakage_entries is not None:
                self._print_leakage_table(leakage_entries)
            if coverage_rows is not None:
                self._print_data_coverage(coverage_rows)

        if options['persist'] and options['confirm']:
            self._persist_sweep_results(sweep_results, season)
        elif options['persist'] or options['confirm']:
            self.stdout.write(
                'Dry-run: both --persist and --confirm are required to write '
                'TrendCalibrationParams. Nothing written.'
            )

    @staticmethod
    def _sweep_by_competition(observations, levels, min_events, min_matches):
        """G, market-agnostic (design D-6): pools every market's observations
        per competition, gates on `--min-matches` distinct evaluated matches
        before attempting the sweep at all, then delegates level selection to
        `sweep_confidence_levels`."""
        by_competition = {}
        for obs in observations:
            by_competition.setdefault(obs['competition_id'], []).append(obs)

        results = {}
        for competition_id, competition_obs in by_competition.items():
            distinct_matches = len({obs['match_id'] for obs in competition_obs})
            if distinct_matches < min_matches:
                continue
            results[competition_id] = sweep_confidence_levels(competition_obs, levels, min_events)
        return results

    def _persist_sweep_results(self, sweep_results, season):
        """Upserts one row per qualifying competition, keyed by `(competition,
        season)` -- `season=None` is the competition-wide tier-2 row (design's
        Rollout step 4, the primary/first operational mode); `season=N`
        (via `--season`) is a tier-1 row."""
        written = 0
        for competition_id, result in sweep_results.items():
            if result is None:
                continue
            TrendCalibrationParams.objects.update_or_create(
                competition_id=competition_id, season=season,
                defaults={
                    'confidence_level': result['confidence_level'],
                    'precision': result['precision'],
                    'baseline_precision': result['baseline_precision'],
                    'lift': result['lift'],
                    'events': result['events'],
                    'matches_evaluated': result['matches_evaluated'],
                },
            )
            written += 1
        self.stdout.write(f'\nPersisted {written} TrendCalibrationParams row(s).')

    def _print_sweep_table(self, sweep_results, season):
        tier_marker = f'tier 1, season={season}' if season is not None else 'tier 2, all seasons'
        if not sweep_results:
            self.stdout.write(
                f'\nConfidence calibration ({tier_marker}): no competition met --min-matches.'
            )
            return

        competition_codes = dict(Competition.objects.values_list('id', 'code'))
        self.stdout.write(f'\nConfidence calibration sweep ({tier_marker}):')
        for competition_id, result in sweep_results.items():
            code = competition_codes.get(competition_id, competition_id)
            if result is None:
                self.stdout.write(f'  {code}: no candidate level met --min-events')
                continue
            self.stdout.write(
                f"  {code}: confidence={result['confidence_level']:.2f} "
                f"z={result['z']:.4f} precision={result['precision']:.3f} "
                f"baseline={result['baseline_precision']:.3f} lift={result['lift']:+.3f} "
                f"events={result['events']}"
            )

    def _print_leakage_table(self, entries):
        """Design's per-row format: `code N→N+1: level=... in=...(k ev)
        out=...(m ev) gap=+... [ok|inconclusive: reason]`, or a bare
        `[inconclusive: reason]` when nothing was even scored (e.g.
        `single_season`), then the conclusive-pair count summary (design
        D7: inconclusive entries are reported, never averaged away)."""
        if not entries:
            self.stdout.write('\nSeasonal leakage report: no competition with >=2 seasons in range.')
            return

        def fmt(value, spec='+.3f'):
            return format(value, spec) if value is not None else 'n/a'

        competition_codes = dict(Competition.objects.values_list('id', 'code'))
        self.stdout.write('\nSeasonal leakage report (in-sample vs out-of-sample):')
        conclusive = 0
        for entry in entries:
            code = competition_codes.get(entry['competition_id'], entry['competition_id'])
            out_season = entry['out_of_sample_season']
            pair_label = (
                f"{entry['in_sample_season']}->{out_season}"
                if out_season is not None else f"{entry['in_sample_season']}"
            )
            status_label = 'ok' if entry['status'] == 'ok' else f"inconclusive: {entry['reason']}"
            if entry['status'] == 'ok':
                conclusive += 1
            if entry['confidence_level'] is None:
                self.stdout.write(f"  {code} {pair_label}: [{status_label}]")
                continue
            self.stdout.write(
                f"  {code} {pair_label}: level={entry['confidence_level']:.2f} "
                f"in={fmt(entry['in_sample_lift'])} ({entry['in_sample_events']} ev) "
                f"out={fmt(entry['out_of_sample_lift'])} ({entry['out_of_sample_events']} ev) "
                f"gap={fmt(entry['gap'])} [{status_label}]"
            )

        if conclusive:
            self.stdout.write(f'\nConclusive pairs: {conclusive}')
        else:
            self.stdout.write('\nInsufficient evidence: no conclusive pairs.')

    @staticmethod
    def _data_coverage(start_date, end_date, competitions, observations):
        """Per-competition/season match count (DB query) and decidable-event
        count (from the already-collected `observations` -- avoids a second
        `collect_trend_observations` pass), verified against the
        `--min-matches`/`--min-events` thresholds rather than assumed
        (spec's Data-volume coverage check requirement)."""
        qs = Match.objects.filter(status='FINISHED', utc_date__range=(start_date, end_date))
        if competitions:
            qs = qs.filter(competition__code__in=competitions)
        rows = list(
            qs.values('competition_id', 'season')
            .annotate(matches=Count('id'))
            .order_by('competition_id', 'season')
        )

        events_by_key = {}
        for obs in observations:
            key = (obs['competition_id'], obs['season'])
            events_by_key[key] = events_by_key.get(key, 0) + 1

        competition_codes = dict(Competition.objects.values_list('id', 'code'))
        for row in rows:
            row['competition_code'] = competition_codes.get(row['competition_id'], row['competition_id'])
            row['events'] = events_by_key.get((row['competition_id'], row['season']), 0)
        return rows

    def _print_data_coverage(self, rows):
        if not rows:
            self.stdout.write('\nData coverage: no FINISHED matches in range.')
            return
        self.stdout.write('\nData coverage (matches / decidable events per competition/season):')
        for row in rows:
            self.stdout.write(
                f"  {row['competition_code']} season={row['season']}: "
                f"matches={row['matches']} events={row['events']}"
            )

    @staticmethod
    def _apply_min_events_gate(report, min_events):
        """Drops (market, competition) entries below `min_events` decidable
        fires -- never raises, matches the spec's Insufficient data gate."""
        gated = {}
        for market, by_competition in report.items():
            kept = {
                competition_id: entry for competition_id, entry in by_competition.items()
                if entry['fired_events'] >= min_events
            }
            if kept:
                gated[market] = kept
        return gated

    def _print_table(self, report):
        if not report:
            self.stdout.write('No market/competition met --min-events. Nothing to report.')
            return

        competition_codes = dict(Competition.objects.values_list('id', 'code'))
        for market, by_competition in report.items():
            self.stdout.write(f"\n{market}:")
            for competition_id, entry in by_competition.items():
                code = competition_codes.get(competition_id, competition_id)
                self.stdout.write(
                    f"  {code}: events={entry['events']} fired={entry['fired_events']} "
                    f"baseline={entry['baseline']:.3f} precision={entry['precision']:.3f} "
                    f"lift={entry['lift']:+.3f}"
                )
