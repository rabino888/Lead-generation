"""Hard per-run tool-call / spend cap with a session-kill circuit breaker.

When no harness session is active, ``record_external_call`` is a no-op so
existing stage CLIs keep working. A harness run (CLI, dashboard, or
``HARNESS_ENFORCE=1``) activates the guard for every paid tool and LLM call.
"""
from __future__ import annotations

import json
import os
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterator, Optional

_SESSION: ContextVar[Optional["SessionGuard"]] = ContextVar("harness_session", default=None)
_LOCK = threading.Lock()


class SessionKilled(Exception):
    """Raised when the tool-call or spend cap is hit. Partial outputs are kept."""

    def __init__(self, summary: dict[str, Any]):
        self.summary = summary
        super().__init__(summary.get("stop_reason") or "Harness session killed")


def _env_int(name: str, default: Optional[int] = None) -> Optional[int]:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    return int(raw)


def _env_float(name: str, default: Optional[float] = None) -> Optional[float]:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    return float(raw)


def default_max_tool_calls() -> int:
    return int(os.environ.get("HARNESS_MAX_TOOL_CALLS", "40"))


def default_max_spend_usd() -> Optional[float]:
    return _env_float("HARNESS_MAX_SPEND_USD", None)


def default_max_schema_repairs() -> int:
    return max(0, min(2, int(os.environ.get("HARNESS_MAX_SCHEMA_REPAIRS", "2"))))


@dataclass
class SessionGuard:
    run_id: str
    max_tool_calls: int
    max_spend_usd: Optional[float] = None
    max_schema_repairs: int = 2
    calls_used: int = 0
    estimated_spend_usd: float = 0.0
    current_step: Optional[str] = None
    stop_reason: Optional[str] = None
    killed: bool = False
    call_log: list[dict[str, Any]] = field(default_factory=list)
    partial_outputs: dict[str, Any] = field(default_factory=dict)
    started_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            saved = max(0.0, (self.max_tool_calls - self.calls_used) * 0.01)
            return {
                "run_id": self.run_id,
                "max_tool_calls": self.max_tool_calls,
                "calls_used": self.calls_used,
                "calls_remaining": max(0, self.max_tool_calls - self.calls_used),
                "max_spend_usd": self.max_spend_usd,
                "estimated_spend_usd": round(self.estimated_spend_usd, 6),
                "estimated_savings_usd": round(saved, 4),
                "current_step": self.current_step,
                "stop_reason": self.stop_reason,
                "killed": self.killed,
                "partial_steps": list(self.partial_outputs.keys()),
                "started_at": self.started_at,
            }

    def begin_step(self, step: str) -> None:
        self.check()
        with self._lock:
            self.current_step = step

    def save_partial(self, step: str, payload: Any) -> None:
        with self._lock:
            self.partial_outputs[step] = payload

    def check(self) -> None:
        with self._lock:
            if self.killed:
                raise SessionKilled(self._summary_unlocked())

    def record(self, kind: str, *, estimated_usd: float = 0.0, detail: str = "") -> None:
        """Count one external call. Kill the session *before* exceeding the cap."""
        with self._lock:
            if self.killed:
                raise SessionKilled(self._summary_unlocked())
            next_calls = self.calls_used + 1
            next_spend = self.estimated_spend_usd + max(0.0, float(estimated_usd or 0.0))
            if next_calls > self.max_tool_calls:
                self._kill_unlocked(
                    f"Tool-call cap reached ({self.calls_used}/{self.max_tool_calls}). "
                    f"Refused {kind} call so the session cannot burn more credits."
                )
                raise SessionKilled(self._summary_unlocked())
            if self.max_spend_usd is not None and next_spend > self.max_spend_usd:
                self._kill_unlocked(
                    f"Spend cap reached (${self.estimated_spend_usd:.4f} / "
                    f"${self.max_spend_usd:.4f}). Refused {kind} call."
                )
                raise SessionKilled(self._summary_unlocked())
            self.calls_used = next_calls
            self.estimated_spend_usd = next_spend
            self.call_log.append(
                {
                    "n": self.calls_used,
                    "kind": kind,
                    "estimated_usd": estimated_usd,
                    "detail": detail,
                    "step": self.current_step,
                }
            )

    def kill(self, reason: str) -> None:
        with self._lock:
            self._kill_unlocked(reason)

    def _kill_unlocked(self, reason: str) -> None:
        self.killed = True
        self.stop_reason = reason

    def summary(self, *, status: str = "complete") -> dict[str, Any]:
        with self._lock:
            return self._summary_unlocked(status=status)

    def _summary_unlocked(self, status: str = "complete") -> dict[str, Any]:
        if self.killed and status == "complete":
            status = "killed"
        unused = max(0, self.max_tool_calls - self.calls_used)
        return {
            "run_id": self.run_id,
            "status": status,
            "stop_reason": self.stop_reason or ("completed" if status == "complete" else status),
            "calls_used": self.calls_used,
            "max_tool_calls": self.max_tool_calls,
            "estimated_spend_usd": round(self.estimated_spend_usd, 6),
            "max_spend_usd": self.max_spend_usd,
            "estimated_savings_usd": round(unused * 0.01, 4),
            "current_step": self.current_step,
            "partial_outputs": dict(self.partial_outputs),
            "call_log": list(self.call_log),
            "started_at": self.started_at,
            "finished_at": datetime.now(UTC).isoformat(),
        }


def current_guard() -> Optional[SessionGuard]:
    return _SESSION.get()


def record_external_call(kind: str, *, estimated_usd: float = 0.0, detail: str = "") -> None:
    """Pass-through used by integrations. No-op when no session is active."""
    guard = current_guard()
    if guard is None:
        return
    guard.record(kind, estimated_usd=estimated_usd, detail=detail)


def raise_if_killed() -> None:
    guard = current_guard()
    if guard is not None:
        guard.check()


@contextmanager
def harness_session(
    run_id: str,
    *,
    max_tool_calls: Optional[int] = None,
    max_spend_usd: Optional[float] = None,
    max_schema_repairs: Optional[int] = None,
) -> Iterator[SessionGuard]:
    guard = SessionGuard(
        run_id=run_id,
        max_tool_calls=max_tool_calls if max_tool_calls is not None else default_max_tool_calls(),
        max_spend_usd=max_spend_usd if max_spend_usd is not None else default_max_spend_usd(),
        max_schema_repairs=(
            max_schema_repairs if max_schema_repairs is not None else default_max_schema_repairs()
        ),
    )
    token = _SESSION.set(guard)
    try:
        yield guard
    finally:
        _SESSION.reset(token)


def maybe_enforce_from_env(run_id: str) -> Optional[SessionGuard]:
    """Activate a process-wide guard when HARNESS_ENFORCE=1 or a cap env is set."""
    enforce = (os.environ.get("HARNESS_ENFORCE") or "").strip().lower() in ("1", "true", "yes")
    has_cap = bool((os.environ.get("HARNESS_MAX_TOOL_CALLS") or "").strip()) or bool(
        (os.environ.get("HARNESS_MAX_SPEND_USD") or "").strip()
    )
    if not (enforce or has_cap):
        return None
    if current_guard() is not None:
        return current_guard()
    guard = SessionGuard(
        run_id=run_id,
        max_tool_calls=default_max_tool_calls(),
        max_spend_usd=default_max_spend_usd(),
        max_schema_repairs=default_max_schema_repairs(),
    )
    _SESSION.set(guard)
    return guard


def write_run_summary(path: Path, summary: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    return path
