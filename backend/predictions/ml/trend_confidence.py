"""Serving-side 3-tier confidence resolver for the trend/counter-trend badge (G).

Mirrors `ml/gaussian_params.py::_resolve_tier` in shape -- reads
`TrendCalibrationParams` (calibrated by `backtest_trends --persist
--confirm`, see `ml/trend_backtest.py::sweep_confidence_levels`), never
writes. Consumed by `api/services.py::match_tendencias` (task 4.9).
"""
from __future__ import annotations

from predictions.ml.stats import DEFAULT_TREND_CONFIDENCE, Z_80, z_for_confidence
from predictions.models import TrendCalibrationParams


def resolve_trend_confidence(competition, season):
    """3-tier lookup: `(competition, season)` row -> `(competition, season=NULL)`
    row -> default. Returns `(confidence, z, confidence_scope)`, with
    `confidence_scope` one of `'competition_season' | 'competition' | 'default'`.
    """
    row = TrendCalibrationParams.objects.filter(
        competition=competition, season=season,
    ).first()
    if row is not None:
        return row.confidence_level, z_for_confidence(row.confidence_level), 'competition_season'

    row = TrendCalibrationParams.objects.filter(
        competition=competition, season__isnull=True,
    ).first()
    if row is not None:
        return row.confidence_level, z_for_confidence(row.confidence_level), 'competition'

    return DEFAULT_TREND_CONFIDENCE, Z_80, 'default'
