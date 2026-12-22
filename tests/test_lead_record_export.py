"""Canonical lead_record export and standardized 5-tab workbook. No live keys."""
from __future__ import annotations

import csv
import json
import zipfile
from pathlib import Path

import pytest

from agent.harness.orchestrator import run_harness
from agent.utils.lead_record import (
    LEAD_RECORD_SCHEMA_PATH,
    LeadRecordInvalid,
    row_to_lead_record,
    validate_lead_record,
)
from agent.utils.standard_sheet import (
    LEADS_CORE_COLUMNS,
    STANDARD_TABS,
    export_delivery,
)

ROOT = Path(__file__).resolve().parents[1]


def _demo_row(**overrides):
    row = {
        "company_name": "Northwind Analytics",
        "website": "https://northwind-analytics.example",
        "location": "Austin, US",
        "industry": "B2B software",
        "decision_maker_name": "Alex Rivera",
        "decision_maker_title": "VP Operations",
        "decision_maker_email": "alex.rivera@northwind-analytics.example",
        "decision_maker_linkedin": "https://www.linkedin.com/in/example-alex-rivera",
        "lead_score": 72,
        "lead_source": "manual",
        "website_summary": "B2B analytics platform.",
    }
    row.update(overrides)
    return row


def test_canonical_schema_file_is_present():
    assert LEAD_RECORD_SCHEMA_PATH.is_file()
    schema = json.loads(LEAD_RECORD_SCHEMA_PATH.read_text(encoding="utf-8"))
    assert schema["$id"] == "urn:outreach:schema:lead-record:1.0.0"
    assert (ROOT / "schemas" / "common.schema.json").is_file()


def test_valid_row_maps_and_validates():
    record = row_to_lead_record(_demo_row(), client_id="demo", index=1)
    validate_lead_record(record)
    assert record["lead_type"] == "person"
    assert record["company"]["name"] == "Northwind Analytics"
    assert record["person"]["email"] == "alex.rivera@northwind-analytics.example"
    assert record["phones"] is None
    assert record["dedup_keys"]["domain"] == "northwind-analytics.example"
    assert record["consent"]["status"] == "unknown"


def test_phone_copied_only_when_source_provided_it():
    record = row_to_lead_record(
        _demo_row(decision_maker_mobile_phone="+15551234567", phone_source="apollo"),
        client_id="demo",
        index=1,
    )
    validate_lead_record(record)
    assert record["phones"][0]["e164"] == "+15551234567"
    assert record["phones"][0]["kind"] == "mobile"
    assert record["phones"][0]["source"] == "apollo"
    raw_only = row_to_lead_record(
        _demo_row(decision_maker_direct_phone="555-0100"),
        client_id="demo",
        index=2,
    )
    validate_lead_record(raw_only)
    assert raw_only["phones"][0]["raw"] == "555-0100"
    assert raw_only["phones"][0]["e164"] is None


def test_invalid_record_is_rejected():
    record = row_to_lead_record(_demo_row(), client_id="demo", index=1)
    record["lead_type"] = "local_business"
    with pytest.raises(LeadRecordInvalid):
        validate_lead_record(record)
    broken = row_to_lead_record(_demo_row(), client_id="demo", index=1)
    del broken["dedup_keys"]
    with pytest.raises(LeadRecordInvalid):
        validate_lead_record(broken)
    extra = row_to_lead_record(_demo_row(), client_id="demo", index=1)
    extra["next_step"] = "export"
    with pytest.raises(LeadRecordInvalid):
        validate_lead_record(extra)


def test_export_delivery_writes_jsonl_and_five_tabs(tmp_path):
    result = export_delivery([_demo_row()], tmp_path, client_id="demo")
    jsonl = Path(result["lead_records_jsonl"])
    assert jsonl.is_file()
    records = [json.loads(line) for line in jsonl.read_text(encoding="utf-8").splitlines() if line]
    assert len(records) == 1
    validate_lead_record(records[0])
    tab_dir = Path(result["standard_sheet_dir"])
    expected_files = {
        "Leads": "Leads.csv",
        "Contacts": "Contacts.csv",
        "Outreach / CRM": "Outreach_CRM.csv",
        "Sources & method": "Sources_and_method.csv",
        "Notes / Strategy": "Notes_Strategy.csv",
    }
    assert list(STANDARD_TABS) == list(expected_files)
    for name, filename in expected_files.items():
        path = tab_dir / filename
        assert path.is_file(), name
        with path.open(encoding="utf-8", newline="") as fh:
            headers = next(csv.reader(fh))
        assert headers, name
    with (tab_dir / "Leads.csv").open(encoding="utf-8", newline="") as fh:
        headers = next(csv.reader(fh))
    for col in ("lead_id", "client_id", "lead_type", "company.name", "person.email", "phones[0].e164"):
        assert col in headers
    for col in LEADS_CORE_COLUMNS:
        assert col in headers
    xlsx = Path(result["standard_sheet_xlsx"])
    assert xlsx.is_file()
    with zipfile.ZipFile(xlsx) as zf:
        workbook = zf.read("xl/workbook.xml").decode("utf-8")
    for tab in STANDARD_TABS:
        assert tab.replace("&", "&amp;") in workbook


def test_demo_harness_writes_canonical_export(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    out = tmp_path / "run"
    summary = run_harness(mode="demo", output_dir=out, max_tool_calls=20)
    assert summary["status"] == "complete"
    assert (out / "lead_records.jsonl").is_file()
    assert (out / "standard_sheet.xlsx").is_file()
    lines = [json.loads(line) for line in (out / "lead_records.jsonl").read_text(encoding="utf-8").splitlines() if line]
    assert len(lines) >= 3
    for record in lines:
        validate_lead_record(record)
    leads_csv = out / "standard_sheet" / "Leads.csv"
    assert leads_csv.is_file()
    with leads_csv.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert rows
    assert rows[0]["company.name"]
