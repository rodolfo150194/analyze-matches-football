"""
Comando Django que compara un modelo candidato contra el modelo live y
emite un veredicto promote/hold, leyendo unicamente los sidecars JSON de
model_store (sin deserializar los .pkl).

Si las ventanas de entrenamiento (window) difieren, las metricas no son
comparables -> INCOMPARABLE. El fallback a ROI de backtest descrito en el
spec no esta implementado en esta PR: backtest.py opera sobre `Prediction`
ya persistidas del modelo actualmente live, y no existe forma de generar
predicciones historicas para un modelo *candidato* sin construir una nueva
capacidad (fuera de alcance aqui; ver la nota "out of scope here" del
propio design sobre --backtest-summary). INCOMPARABLE es el "no verdict"
para este caso.
"""
import json as json_module
from datetime import datetime, timezone as dt_timezone

from django.core.management.base import BaseCommand, CommandError

from predictions.ml import model_store
from predictions.ml.model_store import ModelStoreError

GATE_MARKET = 'result'
GATE_METRICS = ('log_loss', 'brier', 'rps')
GATE_THRESHOLD = 0.02  # 2% relative worsening (lower is better)
_FLOAT_EPSILON = 1e-9  # avoids float rounding tripping the boundary


def decide(candidate_meta: dict, live_meta: dict) -> dict:
    """Pure decision function: compares two model_store sidecar meta dicts.
    Returns {'verdict': 'PASS'|'FAIL'|'INCOMPARABLE', 'deltas': {...}}."""
    if not _windows_comparable(candidate_meta.get('window'), live_meta.get('window')):
        return {'verdict': 'INCOMPARABLE', 'deltas': {}}

    deltas = _compute_deltas(candidate_meta.get('metrics', {}), live_meta.get('metrics', {}))

    gate_deltas = deltas.get(GATE_MARKET, {})
    for metric_name in GATE_METRICS:
        delta = gate_deltas.get(metric_name)
        if delta is not None and delta['relative'] > GATE_THRESHOLD + _FLOAT_EPSILON:
            return {'verdict': 'FAIL', 'deltas': deltas}

    return {'verdict': 'PASS', 'deltas': deltas}


def _windows_comparable(candidate_window, live_window) -> bool:
    if candidate_window is None or live_window is None:
        return False
    if candidate_window.get('test_start') != live_window.get('test_start'):
        return False
    if candidate_window.get('test_end') != live_window.get('test_end'):
        return False
    if set(candidate_window.get('competitions') or []) != set(live_window.get('competitions') or []):
        return False
    if set(candidate_window.get('seasons') or []) != set(live_window.get('seasons') or []):
        return False
    return True


def _compute_deltas(candidate_metrics: dict, live_metrics: dict) -> dict:
    """Relative deltas per market/metric: positive means the candidate is
    worse (higher error) for lower-is-better metrics. Markets/metrics
    missing on either side are skipped."""
    deltas = {}
    for market, candidate_value in candidate_metrics.items():
        live_value = live_metrics.get(market)
        if live_value is None:
            continue
        if isinstance(candidate_value, dict) and isinstance(live_value, dict):
            market_deltas = {}
            for metric_name, c_val in candidate_value.items():
                l_val = live_value.get(metric_name)
                if not isinstance(c_val, (int, float)) or not isinstance(l_val, (int, float)):
                    continue
                market_deltas[metric_name] = _relative_delta(c_val, l_val)
            if market_deltas:
                deltas[market] = market_deltas
        elif isinstance(candidate_value, (int, float)) and isinstance(live_value, (int, float)):
            # Regression MAE: a bare float, lower-is-better, same delta shape.
            deltas[market] = {'mae': _relative_delta(candidate_value, live_value)}
    return deltas


def _relative_delta(candidate_value, live_value) -> dict:
    if live_value == 0:
        relative = 0.0 if candidate_value == 0 else float('inf')
    else:
        relative = (candidate_value - live_value) / abs(live_value)
    return {'candidate': candidate_value, 'live': live_value, 'relative': relative}


class Command(BaseCommand):
    help = 'Compara un modelo candidato contra el modelo live y emite un veredicto promote/hold'

    def add_arguments(self, parser):
        parser.add_argument('--candidate', type=str, required=True, help='Version del candidato')
        parser.add_argument('--live', type=str, help='Version a comparar (default: version live actual)')
        parser.add_argument('--json', action='store_true', help='Salida en JSON')

    def handle(self, *args, **options):
        candidate_version = options['candidate']
        live_version = options.get('live') or model_store.promoted_version()
        if not live_version:
            raise CommandError('No hay version live y no se especifico --live')

        try:
            candidate_meta = model_store.read_meta(candidate_version)
            live_meta = model_store.read_meta(live_version)
        except ModelStoreError as e:
            raise CommandError(str(e))

        result = decide(candidate_meta, live_meta)
        verdict = result['verdict']
        deltas = result['deltas']

        comparison = {
            'verdict': verdict,
            'against': live_version,
            'at': datetime.now(dt_timezone.utc).isoformat(),
            'deltas': deltas,
        }
        candidate_meta['comparison'] = comparison
        model_store.write_meta(candidate_version, candidate_meta)

        if options['json']:
            self.stdout.write(json_module.dumps(comparison, default=str))
        else:
            self._print_human(candidate_version, live_version, comparison)

        if verdict == 'FAIL':
            raise SystemExit(1)
        if verdict == 'INCOMPARABLE':
            raise SystemExit(2)

    def _print_human(self, candidate_version, live_version, comparison):
        style = self.style.SUCCESS if comparison['verdict'] == 'PASS' else self.style.ERROR
        self.stdout.write(style(
            f"{candidate_version} vs {live_version}: {comparison['verdict']}"
        ))
        for market, metrics in comparison['deltas'].items():
            for metric_name, delta in metrics.items():
                self.stdout.write(
                    f"  {market}.{metric_name}: candidate={delta['candidate']} "
                    f"live={delta['live']} relative={delta['relative']:+.2%}"
                )
