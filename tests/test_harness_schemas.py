"""Strict per-step schema validation and bounded repair."""
from __future__ import annotations

import pytest

from agent.harness.fill import fill_step_schema
from agent.harness.guard import harness_session
from agent.harness.schemas import SchemaRejected, validate_step_output
from agent.integrations.llm_adapter import MockAdapter


def test_seed_schema_accepts_valid_payload():
    out = validate_step_output(
        "seed_scrape",
        {
            "step": "seed_scrape",
            "companies": [{"company_name": "Northwind Analytics", "website": "https://example.com"}],
        },
    )
    assert out.companies[0].company_name == "Northwind Analytics"


def test_extra_fields_are_rejected():
    with pytest.raises(SchemaRejected):
        validate_step_output(
            "score",
            {
                "step": "score",
                "leads": [],
                "unexpected": True,
            },
        )


def test_llm_cannot_choose_next_step_or_spawn_tools():
    with pytest.raises(SchemaRejected, match="forbidden control field"):
        validate_step_output(
            "enrich",
            {
                "step": "enrich",
                "leads": [],
                "next_step": "export",
            },
        )
    with pytest.raises(SchemaRejected, match="forbidden control field"):
        validate_step_output(
            "enrich",
            {
                "step": "enrich",
                "leads": [],
                "tool_calls": [{"name": "google_search"}],
            },
        )


def test_score_method_locked_to_keyword_overlap():
    with pytest.raises(SchemaRejected):
        validate_step_output(
            "score",
            {
                "step": "score",
                "leads": [
                    {
                        "company_name": "Acme",
                        "lead_score": 10,
                        "score_method": "llm_qualify",
                    }
                ],
            },
        )


def test_schema_repair_succeeds_on_second_attempt():
    adapter = MockAdapter(
        responses=[
            '{"notes":"ok","next_step":"export"}',
            '{"notes":"repaired"}',
        ]
    )
    base = {
        "step": "seed_scrape",
        "companies": [{"company_name": "Northwind Analytics"}],
        "notes": None,
    }
    with harness_session("repair", max_tool_calls=10, max_schema_repairs=2) as guard:
        filled = fill_step_schema("seed_scrape", base, adapter, guard=guard)
    assert filled["notes"] == "repaired"
    assert len(adapter.calls) == 2


def test_schema_repair_fails_cleanly_after_bound():
    adapter = MockAdapter(
        responses=[
            '{"next_step":"enrich"}',
            '{"tool_calls":[]}',
            '{"search":"more companies"}',
        ]
    )
    base = {"step": "seed_scrape", "companies": [], "notes": None}
    with harness_session("repair-fail", max_tool_calls=10, max_schema_repairs=2) as guard:
        with pytest.raises(SchemaRejected, match="invalid after"):
            fill_step_schema("seed_scrape", base, adapter, guard=guard)
    assert len(adapter.calls) == 3
