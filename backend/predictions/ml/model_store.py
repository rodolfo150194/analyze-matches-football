"""
Versioned ML model storage, promoted-pointer resolution, and retention.

Every trained artifact lives under `settings.ML_MODELS_DIR` as
`model_<version>.pkl` + a `model_<version>.json` sidecar (metrics/window,
readable without unpickling). A single `current.json` pointer tracks which
version is "live". There is no runtime fallback: `live_model_path()` fails
closed (raises `ModelNotPromoted`) when no pointer exists -- the only bridge
onto an existing legacy artifact is the explicit `adopt_legacy()` action
(wired up by `manage.py promote_model --adopt-legacy <path>`).
"""
import json
import os
import re
import shutil
import time
from datetime import datetime, timezone as dt_timezone
from pathlib import Path

from django.conf import settings

VERSION_RE = re.compile(r'^\d{8}T\d{6}Z$')
RETENTION_KEEP = 3


class ModelStoreError(Exception):
    """Base error for model_store operations."""


class ModelNotPromoted(ModelStoreError):
    """Raised by live_model_path() when no promoted pointer exists."""


class UnknownVersion(ModelStoreError):
    """Raised when a version id doesn't resolve to a stored artifact."""


def models_dir() -> Path:
    d = Path(settings.ML_MODELS_DIR)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _pkl_path(version: str) -> Path:
    return models_dir() / f'model_{version}.pkl'


def _meta_path(version: str) -> Path:
    return models_dir() / f'model_{version}.json'


def _pointer_path() -> Path:
    return models_dir() / 'current.json'


def _new_version_id() -> str:
    """A version id at second resolution (matches VERSION_RE). Polls past a
    same-second collision instead of returning a duplicate -- two versions
    saved within the same wall-clock second must never overwrite each other."""
    while True:
        candidate = datetime.now(dt_timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        if not _pkl_path(candidate).exists() and not _meta_path(candidate).exists():
            return candidate
        time.sleep(0.05)


def _atomic_write_json(path: Path, data: dict) -> None:
    tmp_path = path.with_name(path.name + '.tmp')
    with open(tmp_path, 'w') as f:
        json.dump(data, f, indent=2, default=str)
    os.replace(tmp_path, path)


def read_meta(version: str) -> dict:
    if not VERSION_RE.match(version):
        raise UnknownVersion(f'Invalid version id: {version!r}')
    path = _meta_path(version)
    if not path.exists():
        raise UnknownVersion(f'No such model version: {version}')
    with open(path, 'r') as f:
        return json.load(f)


def write_meta(version: str, meta: dict) -> None:
    if not VERSION_RE.match(version):
        raise UnknownVersion(f'Invalid version id: {version!r}')
    _atomic_write_json(_meta_path(version), meta)


def list_versions() -> list:
    """All stored versions, newest first, each meta dict plus `is_live`."""
    live = promoted_version()
    versions = []
    for meta_file in models_dir().glob('model_*.json'):
        version = meta_file.stem[len('model_'):]
        if not VERSION_RE.match(version):
            continue
        try:
            meta = dict(read_meta(version))
        except ModelStoreError:
            continue
        meta['is_live'] = version == live
        versions.append(meta)
    versions.sort(key=lambda m: m['version'], reverse=True)
    return versions


def promoted_version():
    """The currently promoted version id, or None if no pointer exists."""
    pointer = _pointer_path()
    if not pointer.exists():
        return None
    with open(pointer, 'r') as f:
        data = json.load(f)
    return data.get('version')


def live_model_path() -> Path:
    """Resolve the promoted version's .pkl path. Fails closed."""
    version = promoted_version()
    if version is None:
        raise ModelNotPromoted(
            f"No promoted ML model in {models_dir()}. Run 'manage.py promote_model "
            "--list', or 'manage.py train_models' then compare/promote."
        )
    if not VERSION_RE.match(version):
        raise UnknownVersion(f'Promoted pointer holds an invalid version id: {version!r}')
    path = _pkl_path(version)
    if not path.exists():
        raise UnknownVersion(f'Promoted version {version} has no artifact at {path}')
    return path


def save_version(predictor, *, competitions: list, seasons: list) -> str:
    """Write a new version from a trained predictor. Never promotes it."""
    version = _new_version_id()
    predictor.save_models(str(_pkl_path(version)))

    meta = {
        'version': version,
        'created_at': datetime.now(dt_timezone.utc).isoformat(),
        'source': 'train_models',
        'window': getattr(predictor, 'training_window', None),
        'metrics': getattr(predictor, 'training_results', {}),
    }
    write_meta(version, meta)
    purge()
    return version


def adopt_legacy(src_path) -> str:
    """Register an external .pkl as a new version (window=null) and promote
    it immediately -- the one explicit, audited bridge onto a pre-existing
    artifact. No retraining."""
    src = Path(src_path)
    if not src.exists():
        raise ModelStoreError(f'Legacy artifact not found: {src}')

    version = _new_version_id()
    shutil.copy2(src, _pkl_path(version))

    meta = {
        'version': version,
        'created_at': datetime.now(dt_timezone.utc).isoformat(),
        'source': 'adopt-legacy',
        'window': None,
        'metrics': {},
    }
    write_meta(version, meta)
    promote(version)
    purge()
    return version


def promote(version: str, *, forced: bool = False, reason: str = None, verdict: str = None) -> None:
    """Move the pointer to `version`. Raises UnknownVersion if it doesn't exist."""
    if not VERSION_RE.match(version):
        raise UnknownVersion(f'Invalid version id: {version!r}')
    if not _pkl_path(version).exists():
        raise UnknownVersion(f'No such model version: {version}')

    pointer_data = {
        'version': version,
        'promoted_at': datetime.now(dt_timezone.utc).isoformat(),
        'promoted_by': os.environ.get('USER') or os.environ.get('USERNAME') or 'unknown',
    }
    if forced:
        pointer_data['override'] = {'verdict': verdict, 'reason': reason}

    _atomic_write_json(_pointer_path(), pointer_data)


def purge(keep: int = RETENTION_KEEP) -> list:
    """Delete versions older than the newest `keep`, except the promoted one
    (which is never purged, even if outside that window)."""
    live = promoted_version()
    all_versions = sorted((m['version'] for m in list_versions()), reverse=True)
    keep_set = set(all_versions[:keep])
    if live:
        keep_set.add(live)

    purged = []
    for version in all_versions:
        if version in keep_set:
            continue
        _pkl_path(version).unlink(missing_ok=True)
        _meta_path(version).unlink(missing_ok=True)
        purged.append(version)
    return purged
