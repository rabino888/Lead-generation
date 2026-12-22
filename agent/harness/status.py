"""In-memory + on-disk harness run status for CLI and dashboard polling."""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path
from typing import Any, Optional

from agent.utils.standard_sheet import STANDARD_TABS

_LOCK = threading.Lock()
_RUNS: dict[str, dict[str, Any]] = {}
_LATEST: Optional[str] = None

_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_PATH_KEYS = frozenset(
    {
        "output_dir",
        "csv_path",
        "summary_path",
        "lead_records_jsonl",
        "lead_records_json",
        "standard_sheet_xlsx",
        "standard_sheet_dir",
        "csv_paths",
    }
)


class HarnessPathError(ValueError):
    """Raised when a run_id or tab cannot be resolved safely."""


def _data_root() -> Path:
    return Path(os.environ.get("DATA_ROOT", "data"))


def status_dir() -> Path:
    path = _data_root() / "harness_runs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def is_safe_run_id(run_id: Optional[str]) -> bool:
    value = (run_id or "").strip()
    if not value or ".." in value or "/" in value or "\\" in value:
        return False
    return bool(_RUN_ID_RE.fullmatch(value))


def tab_csv_filename(tab_name: str) -> str:
    safe = tab_name.replace(" / ", "_").replace(" ", "_").replace("&", "and")
    return f"{safe}.csv"


def _tab_aliases() -> dict[str, str]:
    aliases: dict[str, str] = {}
    for name in STANDARD_TABS:
        slug = tab_csv_filename(name)[:-4]
        for key in (
            name,
            name.lower(),
            slug,
            slug.lower(),
            slug.replace("_", "-"),
            slug.replace("_", "-").lower(),
            slug.replace("_", " "),
            slug.replace("_", " ").lower(),
        ):
            aliases[key] = name
    return aliases


_TAB_ALIASES = _tab_aliases()


def resolve_tab_name(tab: Optional[str]) -> str:
    raw = (tab or "Leads").strip() or "Leads"
    canonical = _TAB_ALIASES.get(raw) or _TAB_ALIASES.get(raw.lower())
    if canonical is not None:
        return canonical
    raise HarnessPathError("Invalid tab")


def _ensure_under(path: Path, root: Path) -> Path:
    resolved = path.resolve()
    root_resolved = root.resolve()
    try:
        resolved.relative_to(root_resolved)
    except ValueError as exc:
        raise HarnessPathError("Invalid path") from exc
    return resolved


def resolve_run_dir(run_id: str) -> Path:
    if not is_safe_run_id(run_id):
        raise HarnessPathError("Invalid run_id")
    data_root = _data_root().resolve()
    harness_root = (data_root / "harness_runs").resolve()
    run_dir = _ensure_under(harness_root / run_id, harness_root)
    _ensure_under(run_dir, data_root)
    return run_dir


def _existing_file(path: Path, run_dir: Path) -> Optional[Path]:
    if not path.is_file():
        return None
    resolved = _ensure_under(path, run_dir)
    if not resolved.is_file():
        return None
    return resolved


def available_csv_tabs(run_id: str) -> list[str]:
    try:
        run_dir = resolve_run_dir(run_id)
    except HarnessPathError:
        return []
    if not run_dir.is_dir():
        return []
    tabs: list[str] = []
    tab_dir = run_dir / "standard_sheet"
    for name in STANDARD_TABS:
        if _existing_file(tab_dir / tab_csv_filename(name), run_dir):
            tabs.append(name)
    leads_fallback = any(
        _existing_file(run_dir / candidate, run_dir)
        for candidate in ("export.csv", "harness_export.csv")
    )
    if leads_fallback and "Leads" not in tabs:
        tabs.insert(0, "Leads")
    return tabs


def csv_status_fields(run_id: Optional[str]) -> dict[str, Any]:
    empty = {"csv_available": False, "csv_url": None, "csv_tabs": []}
    if not run_id or not is_safe_run_id(run_id):
        return empty
    tabs = available_csv_tabs(run_id)
    if not tabs:
        return empty
    return {
        "csv_available": True,
        "csv_url": f"/dashboard/api/harness/{run_id}/leads.csv",
        "csv_tabs": tabs,
    }


def resolve_harness_csv(run_id: str, tab: Optional[str] = "Leads") -> tuple[Path, str]:
    """Return a CSV path under the run directory and the canonical tab name."""
    canonical = resolve_tab_name(tab)
    run_dir = resolve_run_dir(run_id)
    if not run_dir.is_dir():
        raise FileNotFoundError(f"Harness run not found: {run_id}")

    primary = _existing_file(run_dir / "standard_sheet" / tab_csv_filename(canonical), run_dir)
    if primary is not None:
        return primary, canonical

    if canonical == "Leads":
        for candidate in ("export.csv", "harness_export.csv"):
            fallback = _existing_file(run_dir / candidate, run_dir)
            if fallback is not None:
                return fallback, canonical

    raise FileNotFoundError(f"CSV not found for harness run {run_id} tab {canonical}")


def download_filename(run_id: str, tab_name: str) -> str:
    slug = tab_csv_filename(tab_name)[:-4]
    return f"{run_id}_{slug}.csv"


def _strip_paths(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip_paths(v) for k, v in value.items() if k not in _PATH_KEYS}
    if isinstance(value, list):
        return [_strip_paths(item) for item in value]
    return value


def dashboard_status_payload(payload: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """Public dashboard view of a harness status — URLs only, no filesystem paths."""
    if payload is None:
        return None
    public = _strip_paths(dict(payload))
    public.update(csv_status_fields(public.get("run_id")))
    return public


def put_status(run_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    global _LATEST
    if not is_safe_run_id(run_id):
        raise HarnessPathError("Invalid run_id")
    with _LOCK:
        _RUNS[run_id] = dict(payload)
        _LATEST = run_id
    try:
        out = status_dir() / f"{run_id}.json"
        _ensure_under(out, status_dir())
        out.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    except (OSError, HarnessPathError):
        pass
    return payload


def get_status(run_id: Optional[str] = None) -> Optional[dict[str, Any]]:
    if run_id is not None and not is_safe_run_id(run_id):
        return None
    with _LOCK:
        key = run_id or _LATEST
        if key and key in _RUNS:
            return dict(_RUNS[key])
    if run_id:
        try:
            path = _ensure_under(
                _data_root() / "harness_runs" / f"{run_id}.json",
                _data_root() / "harness_runs",
            )
        except HarnessPathError:
            return None
        if path.is_file():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return None
    return None


def latest_status() -> Optional[dict[str, Any]]:
    return get_status(None)
