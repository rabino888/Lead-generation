"""Standardized 5-tab delivery workbook mapped to lead_record.schema.json.

Tabs: Leads, Contacts, Outreach / CRM, Sources & method, Notes / Strategy.
Local CSV + XLSX artifacts work offline. Google Sheets publishing is optional
and does not change the legacy flat ``write_leads_to_sheet`` export.
"""
from __future__ import annotations

import csv
import zipfile
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional
from xml.sax.saxutils import escape

from agent.utils.lead_record import rows_to_lead_records, write_lead_records_jsonl

STANDARD_TABS = (
    "Leads",
    "Contacts",
    "Outreach / CRM",
    "Sources & method",
    "Notes / Strategy",
)

LEADS_CORE_COLUMNS = [
    "schema_version",
    "lead_id",
    "client_id",
    "lead_type",
    "language",
    "company.name",
    "company.display_name",
    "company.website",
    "company.industry",
    "company.location",
    "company.size",
    "company.founded_year",
    "company.linkedin_url",
    "company.generic_email",
    "company.is_hiring",
    "company.open_jobs_count",
    "company.open_jobs_summary",
    "person.full_name",
    "person.first_name",
    "person.last_name",
    "person.role",
    "person.email",
    "person.email_status",
    "person.location",
    "person.linkedin_url",
    "phones[0].kind",
    "phones[0].e164",
    "phones[0].raw",
    "phones[0].line_type",
    "phones[0].source",
    "phones[0].belongs_to",
    "source.system",
    "source.tool",
    "source.collected_at",
    "source.run_id",
    "source.campaign_id",
    "source.input_mode",
    "confidence.overall",
    "confidence.check_before_contact",
    "consent.status",
    "consent.lawful_basis",
    "consent.suppression_checked",
    "dedup_keys.domain",
    "dedup_keys.listing_id",
    "dedup_keys.phone",
    "dedup_keys.linkedin",
    "enrichment.status",
    "enrichment.qualification_notes",
    "enrichment.scores.lead_score",
    "enrichment.scores.icp_match_score",
]

B2B_EXTENSIONS = [
    "company_size",
    "founded_year",
    "company_is_hiring",
    "website_is_hiring",
    "website_open_roles",
    "company_open_jobs_count",
    "company_open_jobs_summary",
    "icp_match_score",
    "lead_score",
    "pain_points",
    "pain_evidence",
    "qa_flags",
]

LISTING_EXTENSIONS = [
    "listing.portal",
    "listing.listing_id",
    "listing.url",
    "listing.sale_price",
    "listing.monthly_rent",
    "listing.town",
    "listing.zone",
    "listing.advertiser_name",
    "listing.advertiser_type",
    "listing.in_range",
    "listing.evidence_snippet",
]

LOCAL_EXTENSIONS = [
    "maps_url",
    "rating",
    "review_count",
    "social_profiles",
    "chain",
    "cnae",
    "borme_date",
    "capital",
]

CONTACTS_COLUMNS = [
    "lead_id",
    "person.full_name",
    "person.role",
    "person.email",
    "person.email_status",
    "person.linkedin_url",
    "phones[0].e164",
    "phones[0].line_type",
    "phones[0].source",
    "language",
]

CRM_COLUMNS = [
    "lead_id",
    "enrichment.status",
    "consent.suppression_checked",
    "channel",
    "segment_priority",
    "delivered_at",
]

SOURCES_COLUMNS = [
    "lead_id",
    "source.system",
    "source.collected_at",
    "confidence.overall",
    "method",
    "stage_csv",
]

NOTES_COLUMNS = ["scope", "topic", "note"]


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        import json

        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _dig(record: Mapping[str, Any], path: str) -> Any:
    if path == "phones[0].kind":
        phones = record.get("phones") or []
        return phones[0].get("kind") if phones else None
    if path.startswith("phones[0]."):
        phones = record.get("phones") or []
        return phones[0].get(path.split(".", 1)[1]) if phones else None
    if path == "consent.suppression_checked":
        consent = record.get("consent") or {}
        checked = consent.get("suppression_checked")
        if isinstance(checked, dict):
            return checked.get("status")
        return checked
    if path == "enrichment.scores.lead_score":
        return ((record.get("enrichment") or {}).get("scores") or {}).get("lead_score")
    if path == "enrichment.scores.icp_match_score":
        return ((record.get("enrichment") or {}).get("scores") or {}).get("icp_match_score")
    cur: Any = record
    for part in path.split("."):
        if not isinstance(cur, Mapping):
            return None
        cur = cur.get(part)
    return cur


def _archetype(records: list[Mapping[str, Any]], explicit: Optional[str] = None) -> str:
    if explicit:
        return explicit
    types = {r.get("lead_type") for r in records}
    if types == {"listing"}:
        return "listing"
    systems = {(r.get("source") or {}).get("system") for r in records}
    if "borme" in systems:
        return "local"
    return "b2b"


def leads_headers(archetype: str) -> list[str]:
    headers = list(LEADS_CORE_COLUMNS)
    if archetype == "listing":
        headers.extend(LISTING_EXTENSIONS)
    elif archetype == "local":
        headers.extend(LOCAL_EXTENSIONS)
    else:
        headers.extend(B2B_EXTENSIONS)
    return headers


def build_standard_tabs(
    records: list[Mapping[str, Any]],
    *,
    source_rows: Optional[list[Mapping[str, Any]]] = None,
    archetype: Optional[str] = None,
    notes: Optional[list[Mapping[str, str]]] = None,
) -> dict[str, tuple[list[str], list[list[str]]]]:
    kind = _archetype(records, archetype)
    headers = leads_headers(kind)
    source_rows = source_rows or [{} for _ in records]

    leads_rows: list[list[str]] = []
    contacts_rows: list[list[str]] = []
    crm_rows: list[list[str]] = []
    sources_rows: list[list[str]] = []

    for record, raw in zip(records, source_rows):
        lead_row = []
        for col in headers:
            if col in LEADS_CORE_COLUMNS or col.startswith("listing."):
                if col.startswith("listing."):
                    lead_row.append(_cell(_dig(record, col)))
                else:
                    lead_row.append(_cell(_dig(record, col)))
            else:
                lead_row.append(_cell(raw.get(col)))
        leads_rows.append(lead_row)

        contacts_rows.append([_cell(_dig(record, col)) for col in CONTACTS_COLUMNS])
        crm_rows.append(
            [
                _cell(record.get("lead_id")),
                _cell(_dig(record, "enrichment.status")),
                _cell(_dig(record, "consent.suppression_checked")),
                _cell(raw.get("channel") or "email"),
                _cell(raw.get("segment_priority") or raw.get("lead_score")),
                _cell(_dig(record, "source.collected_at")),
            ]
        )
        sources_rows.append(
            [
                _cell(record.get("lead_id")),
                _cell(_dig(record, "source.system")),
                _cell(_dig(record, "source.collected_at")),
                _cell(_dig(record, "confidence.overall")),
                _cell(raw.get("seed_source") or raw.get("lead_source") or "csv_ingest"),
                _cell(raw.get("stage_csv") or "harness_export.csv"),
            ]
        )
        for extra in record.get("contacts") or []:
            contacts_rows.append(
                [
                    _cell(record.get("lead_id")),
                    _cell(extra.get("name")),
                    _cell(extra.get("role")),
                    _cell(extra.get("email")),
                    "",
                    "",
                    _cell(extra.get("phone")),
                    "",
                    "",
                    _cell(record.get("language")),
                ]
            )

    note_rows = [
        [_cell(n.get("scope")), _cell(n.get("topic")), _cell(n.get("note"))]
        for n in (
            notes
            or [
                {
                    "scope": "campaign",
                    "topic": "schema",
                    "note": "Core columns follow schemas/lead_record.schema.json. Extension columns stay to the right.",
                }
            ]
        )
    ]
    return {
        "Leads": (headers, leads_rows),
        "Contacts": (CONTACTS_COLUMNS, contacts_rows),
        "Outreach / CRM": (CRM_COLUMNS, crm_rows),
        "Sources & method": (SOURCES_COLUMNS, sources_rows),
        "Notes / Strategy": (NOTES_COLUMNS, note_rows),
    }


def _write_csv(path: Path, headers: list[str], rows: list[list[str]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(headers)
        writer.writerows(rows)
    return path


def _col_letter(index: int) -> str:
    n = index + 1
    letters = ""
    while n:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def write_xlsx(path: Path, tabs: Mapping[str, tuple[list[str], list[list[str]]]]) -> Path:
    """Write a minimal XLSX workbook with the standard tabs (stdlib only)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    sheets_xml = []
    workbook_sheets = []
    for i, name in enumerate(STANDARD_TABS, start=1):
        headers, rows = tabs[name]
        sheet_rows = [headers] + rows
        lines = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>',
        ]
        for r_idx, row in enumerate(sheet_rows, start=1):
            cells = []
            for c_idx, value in enumerate(row):
                ref = f"{_col_letter(c_idx)}{r_idx}"
                cells.append(
                    f'<c r="{ref}" t="inlineStr"><is><t>{escape(value)}</t></is></c>'
                )
            lines.append(f'<row r="{r_idx}">{"".join(cells)}</row>')
        lines.append("</sheetData></worksheet>")
        sheets_xml.append((i, name, "\n".join(lines)))
        workbook_sheets.append(
            f'<sheet name="{escape(name)}" sheetId="{i}" r:id="rId{i}"/>'
        )

    content_types = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
    ]
    for i, _, _ in sheets_xml:
        content_types.append(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
    content_types.append("</Types>")

    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets>{"".join(workbook_sheets)}</sheets></workbook>'
    )
    rels = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">',
    ]
    for i, _, _ in sheets_xml:
        rels.append(
            f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
        )
    rels.append("</Relationships>")
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "\n".join(content_types))
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook)
        zf.writestr("xl/_rels/workbook.xml.rels", "\n".join(rels))
        for i, _, xml in sheets_xml:
            zf.writestr(f"xl/worksheets/sheet{i}.xml", xml)
    return path


def export_delivery(
    rows: Iterable[Mapping[str, Any]],
    output_dir: Path,
    *,
    client_id: str,
    campaign_id: Optional[str] = None,
    run_id: Optional[str] = None,
    language: Optional[str] = None,
    archetype: Optional[str] = None,
) -> dict[str, Any]:
    """Validate lead records and write JSONL + 5-tab CSV/XLSX artifacts."""
    row_list = [dict(r) for r in rows]
    records = rows_to_lead_records(
        row_list,
        client_id=client_id,
        campaign_id=campaign_id,
        run_id=run_id,
        language=language,
        validate=True,
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = write_lead_records_jsonl(output_dir / "lead_records.jsonl", records)
    json_path = output_dir / "lead_records.json"
    json_path.write_text(
        __import__("json").dumps(records, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    tabs = build_standard_tabs(records, source_rows=row_list, archetype=archetype)
    tab_dir = output_dir / "standard_sheet"
    csv_paths = {}
    for name, (headers, data) in tabs.items():
        safe = name.replace(" / ", "_").replace(" ", "_").replace("&", "and")
        csv_paths[name] = str(_write_csv(tab_dir / f"{safe}.csv", headers, data))
    xlsx_path = write_xlsx(output_dir / "standard_sheet.xlsx", tabs)
    return {
        "lead_count": len(records),
        "lead_records_jsonl": str(jsonl_path),
        "lead_records_json": str(json_path),
        "standard_sheet_dir": str(tab_dir),
        "standard_sheet_xlsx": str(xlsx_path),
        "tabs": list(STANDARD_TABS),
        "csv_paths": csv_paths,
        "records": records,
    }


def write_standard_tabs_to_spreadsheet(spreadsheet, tabs: Mapping[str, tuple[list[str], list[list[str]]]]) -> None:
    """Write the 5 standard tabs onto an existing gspread Spreadsheet.

    Does not rename or rewrite a legacy flat Leads export unless the caller
    passes that workbook. Used by the optional standardized publisher.
    """
    existing = {ws.title: ws for ws in spreadsheet.worksheets()}
    for name in STANDARD_TABS:
        headers, rows = tabs[name]
        values = [headers] + rows
        if name in existing:
            ws = existing[name]
            ws.clear()
        else:
            ws = spreadsheet.add_worksheet(title=name, rows=max(100, len(values) + 5), cols=max(26, len(headers)))
        ws.update(values, value_input_option="USER_ENTERED")
