"""Hard tool-call cap, session kill, and partial-output preservation."""
from __future__ import annotations

import json

import pytest

from agent.harness.guard import SessionKilled, harness_session, record_external_call
from agent.harness.orchestrator import run_harness
from agent.harness.steps import HARNESS_STEPS


def test_record_is_noop_without_session():
    record_external_call("apollo", estimated_usd=0.02)


def test_cap_kills_before_exceeding_max_calls():
    with harness_session("cap", max_tool_calls=2) as guard:
        record_external_call("llm")
        record_external_call("apollo")
        with pytest.raises(SessionKilled) as caught:
            record_external_call("apify")
        summary = caught.value.summary
        assert summary["calls_used"] == 2
        assert summary["max_tool_calls"] == 2
        assert "Tool-call cap" in (summary["stop_reason"] or "")
        assert guard.killed is True


def test_spend_cap_kills_session():
    with harness_session("spend", max_tool_calls=50, max_spend_usd=0.03):
        record_external_call("apollo", estimated_usd=0.02)
        with pytest.raises(SessionKilled) as caught:
            record_external_call("apollo", estimated_usd=0.02)
        assert "Spend cap" in (caught.value.summary.get("stop_reason") or "")


def test_harness_preserves_partial_outputs_when_killed(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))

    def boom_enrich(state, guard):
        record_external_call("apollo", estimated_usd=0.02)
        record_external_call("apollo", estimated_usd=0.02)
        record_external_call("apollo", estimated_usd=0.02)
        return {"step": "enrich", "leads": [], "notes": None}

    from agent.harness.orchestrator import DEMO_HANDLERS

    handlers = dict(DEMO_HANDLERS)
    handlers["enrich"] = boom_enrich
    out = tmp_path / "killed"
    summary = run_harness(
        mode="demo",
        handlers=handlers,
        max_tool_calls=2,
        output_dir=out,
    )
    assert summary["status"] == "killed"
    assert "seed_scrape" in summary["partial_outputs"]
    assert summary["completed_steps"] == ["seed_scrape"]
    assert (out / "seed_scrape.json").is_file()
    assert not (out / "enrich.json").exists()
    saved = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert saved["status"] == "killed"
    assert saved["calls_used"] == 2
    assert saved["max_tool_calls"] == 2
    assert "partial_outputs" in saved
    assert list(HARNESS_STEPS)[:1] == ["seed_scrape"]
