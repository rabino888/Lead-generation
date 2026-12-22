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
    assert "Download CSV" in r.text
    assert "harness-csv" in r.text
    assert "/dashboard/api/harness/" in r.text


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
    assert status["csv_available"] is True
    assert status["csv_url"] == f"/dashboard/api/harness/{run_id}/leads.csv"
    assert "Leads" in status["csv_tabs"]
    assert "Contacts" in status["csv_tabs"]
    assert "output_dir" not in status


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


def _wait_for_harness(client, run_id, attempts=40):
    status = None
    for _ in range(attempts):
        status = client.get(f"/dashboard/api/harness/status?run_id={run_id}").json()
        if status.get("status") in ("complete", "killed", "failed"):
            return status
        import time

        time.sleep(0.05)
    return status


def _start_demo_run(client):
    started = client.post(
        "/dashboard/api/harness/run",
        json={"mode": "demo", "provider": "mock", "max_tool_calls": 20, "use_llm": False},
    )
    assert started.status_code == 200
    run_id = started.json()["run_id"]
    status = _wait_for_harness(client, run_id)
    assert status is not None
    assert status["status"] == "complete"
    return run_id, status


def test_harness_csv_download_leads_and_contacts(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    run_id, status = _start_demo_run(client)
    defaults = client.get("/dashboard/api/harness").json()
    assert defaults["latest"]["csv_available"] is True
    assert defaults["latest"]["csv_url"] == f"/dashboard/api/harness/{run_id}/leads.csv"

    leads = client.get(f"/dashboard/api/harness/{run_id}/leads.csv")
    assert leads.status_code == 200
    assert leads.headers["content-type"].startswith("text/csv")
    disposition = leads.headers.get("content-disposition", "")
    assert f"{run_id}_Leads.csv" in disposition
    assert b"company.name" in leads.content or b"lead_id" in leads.content

    contacts = client.get(f"/dashboard/api/harness/{run_id}/leads.csv?tab=Contacts")
    assert contacts.status_code == 200
    assert f"{run_id}_Contacts.csv" in contacts.headers.get("content-disposition", "")
    assert b"person.email" in contacts.content or b"lead_id" in contacts.content

    slug = client.get(f"/dashboard/api/harness/{run_id}/leads.csv?tab=Outreach_CRM")
    assert slug.status_code == 200
    named = client.get(
        f"/dashboard/api/harness/{run_id}/leads.csv",
        params={"tab": "Outreach / CRM"},
    )
    assert named.status_code == 200
    assert status["csv_available"] is True


def test_harness_csv_falls_back_to_export_csv(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    run_id = "harness_fallback_demo"
    run_dir = tmp_path / "harness_runs" / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "export.csv").write_text(
        "company_name,decision_maker_email\nNorthwind Analytics,alex@example.com\n",
        encoding="utf-8",
    )
    (tmp_path / "harness_runs" / f"{run_id}.json").write_text(
        json.dumps({"run_id": run_id, "status": "complete"}),
        encoding="utf-8",
    )
    status = client.get(f"/dashboard/api/harness/status?run_id={run_id}").json()
    assert status["csv_available"] is True
    assert status["csv_tabs"] == ["Leads"]
    csv_r = client.get(f"/dashboard/api/harness/{run_id}/leads.csv")
    assert csv_r.status_code == 200
    assert b"alex@example.com" in csv_r.content
    missing_tab = client.get(f"/dashboard/api/harness/{run_id}/leads.csv?tab=Contacts")
    assert missing_tab.status_code == 404


def test_harness_csv_404_unknown_run_or_missing_file(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    unknown = client.get("/dashboard/api/harness/harness_missing_run/leads.csv")
    assert unknown.status_code == 404

    run_id = "harness_empty_run"
    (tmp_path / "harness_runs" / run_id).mkdir(parents=True)
    missing = client.get(f"/dashboard/api/harness/{run_id}/leads.csv")
    assert missing.status_code == 404


def test_harness_csv_rejects_path_traversal_and_invalid_tab(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    traversal_ids = [
        "..",
        "../etc",
        "..%2F..%2Fetc",
        "foo/../../etc",
        "harness_ok/../secret",
    ]
    for run_id in traversal_ids:
        response = client.get(f"/dashboard/api/harness/{run_id}/leads.csv")
        assert response.status_code in (400, 404), run_id

    bad_status = client.get("/dashboard/api/harness/status?run_id=../etc")
    assert bad_status.status_code == 400

    run_id, _status = _start_demo_run(client)
    invalid_tabs = ["../Leads", "..\\Leads", "Secrets", "Leads.csv/../../etc"]
    for tab in invalid_tabs:
        response = client.get(
            f"/dashboard/api/harness/{run_id}/leads.csv",
            params={"tab": tab},
        )
        assert response.status_code in (400, 404), tab
        assert response.status_code == 400


def test_harness_csv_requires_dashboard_secret(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    run_id, _status = _start_demo_run(client)
    monkeypatch.setenv("DASHBOARD_SECRET", "test-secret")
    denied = client.get(f"/dashboard/api/harness/{run_id}/leads.csv")
    assert denied.status_code == 401
    allowed = client.get(f"/dashboard/api/harness/{run_id}/leads.csv?key=test-secret")
    assert allowed.status_code == 200
    header_ok = client.get(
        f"/dashboard/api/harness/{run_id}/leads.csv",
        headers={"X-Dashboard-Secret": "test-secret"},
    )
    assert header_ok.status_code == 200
    status_denied = client.get(f"/dashboard/api/harness/status?run_id={run_id}")
    assert status_denied.status_code == 401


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
