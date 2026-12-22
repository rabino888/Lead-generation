"""Dashboard + CLI wiring for the harness. Mocked / offline only."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent.harness.orchestrator import run_harness

ROOT = Path(__file__).resolve().parents[1]


def _client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    from agent.dashboard.routes import router
    from agent.dashboard.static_mount import mount_portal_static

    app = FastAPI()
    app.include_router(router)
    mount_portal_static(app)
    return TestClient(app)


def test_dashboard_html_exposes_harness_controls(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    r = client.get("/dashboard")
    assert r.status_code == 200
    assert "Save time &amp; money per lead" in r.text or "Save time & money per lead" in r.text
    assert "Max tool calls" in r.text
    assert "Stop reason" in r.text
    assert "harness-provider" in r.text
    assert "OpenAI / ChatGPT" in r.text
    assert "xAI / Grok" in r.text
    assert "/dashboard/api/harness/run" in r.text


def test_harness_defaults_endpoint(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    r = client.get("/dashboard/api/harness")
    assert r.status_code == 200
    body = r.json()
    assert body["steps"] == ["seed_scrape", "enrich", "score", "dedupe", "export"]
    assert "openai" in body["providers"]
    assert "ollama" in body["providers"]
    assert body["max_tool_calls"] >= 1


def test_dashboard_demo_run_and_status(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    started = client.post(
        "/dashboard/api/harness/run",
        json={"mode": "demo", "provider": "mock", "max_tool_calls": 20, "use_llm": False},
    )
    assert started.status_code == 200
    run_id = started.json()["run_id"]
    # Demo run is local and short; poll until it leaves running.
    status = None
    for _ in range(40):
        status = client.get(f"/dashboard/api/harness/status?run_id={run_id}").json()
        if status.get("status") in ("complete", "killed", "failed"):
            break
        import time

        time.sleep(0.05)
    assert status is not None
    assert status["status"] == "complete"
    assert status["completed_steps"] == ["seed_scrape", "enrich", "score", "dedupe", "export"]


def test_cli_demo_offline(tmp_path):
    out = tmp_path / "cli"
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "run_harness.py"),
            "--demo",
            "--max-tool-calls",
            "20",
            "--output-dir",
            str(out),
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["status"] == "complete"
    assert (out / "summary.json").is_file()


def test_use_llm_without_credentials_fails_fast(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    from agent.integrations.llm_adapter import LLMConfigError

    try:
        run_harness(mode="demo", provider="openai", use_llm=True, output_dir=tmp_path / "x")
    except LLMConfigError as exc:
        assert "OPENAI_API_KEY" in str(exc)
    else:
        raise AssertionError("expected fail-fast LLMConfigError")
