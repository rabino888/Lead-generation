"""Deterministic harness step order — never LLM-decided."""
from __future__ import annotations

from agent.harness.orchestrator import run_harness
from agent.harness.steps import HARNESS_STEPS, assert_step_order, next_step


def test_canonical_step_sequence():
    assert HARNESS_STEPS == ("seed_scrape", "enrich", "score", "dedupe", "export")
    assert next_step(None) == "seed_scrape"
    assert next_step("seed_scrape") == "enrich"
    assert next_step("enrich") == "score"
    assert next_step("score") == "dedupe"
    assert next_step("dedupe") == "export"
    assert next_step("export") is None


def test_assert_step_order_rejects_skip():
    try:
        assert_step_order(["seed_scrape", "score"])
    except ValueError as exc:
        assert "out of order" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_demo_run_executes_steps_in_order(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    summary = run_harness(mode="demo", output_dir=tmp_path / "run", max_tool_calls=20)
    assert summary["status"] == "complete"
    assert summary["completed_steps"] == list(HARNESS_STEPS)
    assert (tmp_path / "run" / "export.csv").is_file()
    assert (tmp_path / "run" / "summary.json").is_file()
    assert (tmp_path / "run" / "lead_records.jsonl").is_file()
    assert (tmp_path / "run" / "standard_sheet.xlsx").is_file()
