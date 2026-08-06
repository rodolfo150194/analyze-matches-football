"""
Aggregate forecast accuracy (forecast-accuracy-tracking, change A) -- level
2 of the two-level scoring design: per (engine, market_key, line,
competition, window) Brier/log-loss/accuracy over resolved
`ForecastProbability` rows, written append-only to `ForecastScoreRun`.

This is what detects degradation over time: plot `brier` per weekly run. A
data correction shows up as a NEW row (never an upsert -- same D-4
argument as `MarketCalibrationRun`), so you can see exactly how a fix moved
the number.

Report-only by default (mirrors `backtest_trends`: explicit `--persist`
writes). Weekly cadence in the scheduler, NOT the 15-min tick -- a tick
would dirty the history with ~96 rows/day.

Coverage bias (spec risk): `coverage_pct` is computed and persisted as the
fraction of the window's SCHEDULED matches that produced a snapshot for
the engine. Runs under 0.8 are flagged in the output -- a Brier over 60%
of matches chosen by uptime is suspect.

Usage:
    python manage.py report_forecast_accuracy
    python manage.py report_forecast_accuracy --start-date 2026-08-01 --end-date 2026-08-31
    python manage.py report_forecast_accuracy --engines gaussian --markets 1x2 --json
    python manage.py report_forecast_accuracy --persist
"""

import json
from datetime import date, timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from predictions.ml.forecast_scoring import accuracy, brier, logloss
from predictions.models import (
    ForecastProbability, ForecastScoreRun, ForecastSnapshot, Match,
)

WEEK = timedelta(days=7)


class Command(BaseCommand):
    help = 'Agrega accuracy (Brier/log-loss) por motor+mercado+ventana; --persist escribe ForecastScoreRun (append-only)'

    def add_arguments(self, parser):
        parser.add_argument('--start-date', type=str, default=None,
                            help='Inicio de ventana (YYYY-MM-DD). Default: hace 7 dias')
        parser.add_argument('--end-date', type=str, default=None,
                            help='Fin de ventana (YYYY-MM-DD). Default: hoy')
        parser.add_argument('--engines', type=str, default=None,
                            help='Motores separados por coma (default: todos)')
        parser.add_argument('--markets', type=str, default=None,
                            help='Mercados separados por coma (default: todos)')
        parser.add_argument('--competitions', type=str, default=None,
                            help='Codigos separados por coma (default: todos)')
        parser.add_argument('--json', action='store_true', default=False,
                            help='Emitir JSON en vez de tabla')
        parser.add_argument('--persist', action='store_true', default=False,
                            help='Escribir una fila ForecastScoreRun por grupo (append-only)')

    def handle(self, *args, **options):
        end_date = self._parse_date(options.get('end_date')) or timezone.localdate()
        start_date = self._parse_date(options.get('start_date')) or (end_date - WEEK)

        snapshots = ForecastSnapshot.objects.filter(
            match__status='FINISHED',
            match__utc_date__date__gte=start_date,
            match__utc_date__date__lte=end_date,
        ).select_related('match', 'match__competition')

        engines = options.get('engines')
        if engines:
            snapshots = snapshots.filter(engine__in=[e.strip() for e in engines.split(',') if e.strip()])

        competitions = options.get('competitions')
        if competitions:
            snapshots = snapshots.filter(
                match__competition__code__in=[c.strip() for c in competitions.split(',') if c.strip()]
            )

        rows = (
            ForecastProbability.objects
            .filter(snapshot__in=snapshots, resolution_status='scored')
            .select_related('snapshot', 'snapshot__match', 'snapshot__match__competition')
        )

        markets = options.get('markets')
        if markets:
            rows = rows.filter(market_key__in=[m.strip() for m in markets.split(',') if m.strip()])

        # Group by (engine, market_key, line, competition) -- the native
        # shape of the long-detail schema.
        groups = {}
        for row in rows.iterator(chunk_size=500):
            key = (
                row.snapshot.engine, row.market_key, row.line,
                row.snapshot.match.competition_id,
            )
            groups.setdefault(key, []).append((row.probability, row.outcome))

        report = []
        for (engine, market_key, line, competition_id), pairs in sorted(groups.items()):
            sample_size = len(pairs)
            b = brier(pairs)
            ll = logloss(pairs)
            acc = accuracy(pairs)

            # Coverage: fraction of the window's matches that produced a
            # snapshot for this engine (not just scored rows).
            engine_match_ids = set(
                ForecastSnapshot.objects.filter(
                    engine=engine, match__utc_date__date__gte=start_date,
                    match__utc_date__date__lte=end_date,
                ).values_list('match_id', flat=True)
            )
            window_matches = Match.objects.filter(
                status='FINISHED',
                utc_date__date__gte=start_date,
                utc_date__date__lte=end_date,
            )
            if competition_id is not None:
                window_matches = window_matches.filter(competition_id=competition_id)
            total_matches = window_matches.count()
            coverage = (
                len(engine_match_ids) / total_matches if total_matches else 0.0
            )

            row_data = {
                'engine': engine,
                'market_key': market_key,
                'line': line,
                'competition_id': competition_id,
                'window_start': start_date.isoformat(),
                'window_end': end_date.isoformat(),
                'sample_size': sample_size,
                'brier': round(b, 4) if b is not None else None,
                'logloss': round(ll, 4) if ll is not None else None,
                'accuracy': round(acc, 4) if acc is not None else None,
                'coverage_pct': round(coverage, 4),
                'flagged_low_coverage': coverage < 0.8,
            }
            report.append(row_data)

            if options['persist']:
                ForecastScoreRun.objects.create(
                    competition_id=competition_id,
                    engine=engine,
                    market_key=market_key,
                    line=line,
                    window_start=start_date,
                    window_end=end_date,
                    sample_size=sample_size,
                    brier=b,
                    logloss=ll,
                    accuracy=acc,
                    coverage_pct=coverage,
                )

        if options['json']:
            self.stdout.write(json.dumps(report, indent=2, ensure_ascii=False))
        else:
            self._print_table(report, start_date, end_date)

    @staticmethod
    def _parse_date(value):
        if not value:
            return None
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None

    @staticmethod
    def _print_table(report, start_date, end_date):
        from predictions.models import Competition

        comp_codes = dict(Competition.objects.values_list('id', 'code'))
        print(f"Forecast accuracy {start_date} .. {end_date}")
        print(f"{'engine':<10} {'market':<20} {'line':<6} {'comp':<6} {'n':<5} {'brier':<7} {'logloss':<8} {'acc':<6} {'cov':<6}")
        for r in report:
            comp = comp_codes.get(r['competition_id'], 'ALL') if r['competition_id'] else 'ALL'
            flag = ' <-- low coverage' if r['flagged_low_coverage'] else ''
            print(
                f"{r['engine']:<10} {r['market_key']:<20} {str(r['line']):<6} {str(comp):<6} "
                f"{r['sample_size']:<5} {str(r['brier']):<7} {str(r['logloss']):<8} {str(r['accuracy']):<6} "
                f"{r['coverage_pct']:<6}{flag}"
            )
