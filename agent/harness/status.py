"""In-memory + on-disk harness run status for CLI and dashboard polling."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Optional

_LOCK = threading.Lock()
_RUNS: dict[str, dict[str, Any]] = {}
_LATEST: Optional[str] = None


def _data_root() -> Path:
    return Path(os.environ.get("DATA_ROOT", "data"))


def status_dir() -> Path:
    path = _data_root() / "harness_runs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def put_status(run_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    global _LATEST
    with _LOCK:
        _RUNS[run_id] = dict(payload)
        _LATEST = run_id
    try:
        out = status_dir() / f"{run_id}.json"
        out.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    except OSError:
        pass
    return payload


def get_status(run_id: Optional[str] = None) -> Optional[dict[str, Any]]:
    with _LOCK:
        key = run_id or _LATEST
        if key and key in _RUNS:
            return dict(_RUNS[key])
    if run_id:
        path = _data_root() / "harness_runs" / f"{run_id}.json"
        if path.is_file():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return None
    return None


def latest_status() -> Optional[dict[str, Any]]:
    return get_status(None)
