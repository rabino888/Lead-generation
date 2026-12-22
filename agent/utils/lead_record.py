"""Map funnel rows onto the shared lead_record.schema.json contract.

Phone numbers and emails are copied from the source. Empty values stay null.
The exporter never invents a contact, a country code, or a consent status.
"""
from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional
from urllib.parse import urlparse

from agent.utils.company_name import humanize_company_name

SCHEMA_VERSION = "1.0.0"
SCHEMA_DIR = Path(__file__).resolve().parents[2] / "schemas"
LEAD_RECORD_SCHEMA_PATH = SCHEMA_DIR / "lead_record.schema.json"
COMMON_SCHEMA_PATH = SCHEMA_DIR / "common.schema.json"

_E164 = re.compile(r"^\+[1-9][0-9]{6,14}$")
_SOURCE_SYSTEMS = {
    "apollo",
    "apify",
    "manual",
    "treg",
    "idealista",
    "fotocasa",
    "borme",
    "other",
    "unknown",
}


class LeadRecordInvalid(ValueError):
    """Raised when a mapped record fails schemas/lead_record.schema.json."""


def _blank_to_none(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _root_domain(url: Optional[str]) -> Optional[str]:
    raw = _blank_to_none(url)
    if not raw:
        return None
    parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    host = (parsed.netloc or parsed.path).lower().removeprefix("www.")
    return host or None


def _now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _iso_or_now(value: Any) -> str:
    text = _blank_to_none(value)
    if not text:
        return _now_iso()
    if text.endswith("Z") or re.search(r"[+-]\d{2}:\d{2}$", text):
        return text
    if "T" in text:
        return text + "Z"
    return _now_iso()


def _split_name(full_name: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    if not full_name:
        return None, None
    parts = full_name.split()
    if len(parts) == 1:
        return parts[0], None
    return parts[0], parts[-1]


def _maybe_e164(raw: Optional[str]) -> Optional[str]:
    """Keep E.164 only when the source already provided it. Never guess a country."""
    text = _blank_to_none(raw)
    if text and _E164.match(text):
        return text
    return None


def _phone_entry(
    raw: Any,
    *,
    kind: str,
    belongs_to: str,
    source: Optional[str],
    line_type: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    number = _blank_to_none(raw)
    if not number:
        return None
    entry: dict[str, Any] = {
        "kind": kind,
        "belongs_to": belongs_to,
        "raw": number,
        "e164": _maybe_e164(number),
        "source": source,
        "line_type": line_type,
    }
    return entry


def _phones_from_row(row: Mapping[str, Any]) -> Optional[list[dict[str, Any]]]:
    source = _blank_to_none(row.get("phone_source") or row.get("lead_source")) or "unknown"
    phones: list[dict[str, Any]] = []
    mapping = (
        ("decision_maker_direct_phone", "direct", "person", "landline"),
        ("decision_maker_mobile_phone", "mobile", "person", "mobile"),
        ("company_phone", "company", "company", "unknown"),
        ("listing_phone", "portal_contact", "listing", None),
    )
    seen: set[str] = set()
    for field, kind, belongs, line_type in mapping:
        entry = _phone_entry(
            row.get(field),
            kind=kind,
            belongs_to=belongs,
            source=source,
            line_type=line_type,
        )
        if not entry:
            continue
        key = entry["raw"]
        if key in seen:
            continue
        seen.add(key)
        phones.append(entry)
    return phones or None


def _source_system(row: Mapping[str, Any]) -> tuple[str, Optional[str]]:
    raw = (_blank_to_none(row.get("lead_source") or row.get("source_system")) or "manual").lower()
    if raw in _SOURCE_SYSTEMS:
        return raw, _blank_to_none(row.get("source_tool"))
    return "other", raw


def _confidence(row: Mapping[str, Any]) -> dict[str, Any]:
    score = row.get("lead_score")
    try:
        numeric = float(score) if score not in (None, "") else None
    except (TypeError, ValueError):
        numeric = None
    if numeric is None:
        overall = "low"
    elif numeric >= 70:
        overall = "high"
    elif numeric >= 40:
        overall = "medium"
    else:
        overall = "low"
    email = _blank_to_none(row.get("decision_maker_email") or row.get("email"))
    return {
        "overall": overall,
        "check_before_contact": overall == "low" or not email,
    }


def _lead_type(row: Mapping[str, Any]) -> str:
    explicit = (_blank_to_none(row.get("lead_type")) or "").lower()
    if explicit in {"person", "company", "listing"}:
        return explicit
    if _blank_to_none(row.get("listing_id") or row.get("listing.url")):
        return "listing"
    if _blank_to_none(row.get("decision_maker_name") or row.get("full_name") or row.get("person.full_name")):
        return "person"
    return "company"


def _stable_lead_id(row: Mapping[str, Any], index: int) -> str:
    existing = _blank_to_none(row.get("lead_id"))
    if existing:
        return existing
    nn = f"{index:02d}"
    listing_id = _blank_to_none(row.get("listing_id"))
    if listing_id:
        return f"{nn}-{listing_id}"
    domain = _root_domain(row.get("website") or row.get("company.website"))
    if domain:
        return f"{nn}-{domain}"
    company = _blank_to_none(row.get("company_name") or row.get("company.name"))
    if company:
        slug = re.sub(r"[^a-z0-9]+", "-", company.lower()).strip("-") or "lead"
        return f"{nn}-{slug}"
    return f"{nn}-lead"


def row_to_lead_record(
    row: Mapping[str, Any],
    *,
    client_id: str,
    index: int = 1,
    campaign_id: Optional[str] = None,
    run_id: Optional[str] = None,
    language: Optional[str] = None,
) -> dict[str, Any]:
    """Build one schema-shaped record from a flat funnel / demo row."""
    lead_type = _lead_type(row)
    company_name = _blank_to_none(row.get("company_name") or row.get("company.name"))
    website = _blank_to_none(row.get("website") or row.get("company.website"))
    full_name = _blank_to_none(
        row.get("decision_maker_name") or row.get("full_name") or row.get("person.full_name")
    )
    first, last = _split_name(full_name)
    email = _blank_to_none(row.get("decision_maker_email") or row.get("email") or row.get("person.email"))
    linkedin = _blank_to_none(
        row.get("decision_maker_linkedin") or row.get("linkedin_url") or row.get("person.linkedin_url")
    )
    phones = _phones_from_row(row)
    system, tool = _source_system(row)
    collected = _iso_or_now(row.get("scraped_at") or row.get("enriched_at") or row.get("collected_at"))
    lang = _blank_to_none(language or row.get("outreach_language") or row.get("language"))
    if lang and not re.fullmatch(r"[a-z]{2}", lang):
        lang = None

    record: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "lead_id": _stable_lead_id(row, index),
        "client_id": client_id,
        "lead_type": lead_type,
        "language": lang,
        "phones": phones,
        "contacts": [],
        "confidence": _confidence(row),
        "dedup_keys": {
            "domain": _root_domain(website),
            "listing_id": _blank_to_none(row.get("listing_id")),
            "phone": (phones[0].get("e164") or phones[0].get("raw")) if phones else None,
            "linkedin": linkedin,
        },
        "source": {
            "system": system,
            "record_id": _blank_to_none(row.get("decision_maker_apollo_person_id")),
            "organization_id": _blank_to_none(row.get("apollo_org_id")),
            "run_id": _blank_to_none(run_id or row.get("run_id")),
            "collected_at": collected,
            "input_mode": _blank_to_none(row.get("input_mode")) or "curated_seeds",
        },
        "consent": {
            "status": "unknown",
            "lawful_basis": None,
            "suppression_checked": None,
        },
        "enrichment": {
            "status": _blank_to_none(row.get("enrichment_status")) or "complete",
            "website_summary": _blank_to_none(row.get("website_summary")),
            "qualification_notes": _blank_to_none(row.get("qualification_notes")),
            "scores": {
                "lead_score": row.get("lead_score") if row.get("lead_score") not in ("", None) else None,
                "icp_match_score": row.get("icp_match_score")
                if row.get("icp_match_score") not in ("", None)
                else None,
            },
        },
    }
    if tool:
        record["source"]["tool"] = tool
    if campaign_id:
        record["source"]["campaign_id"] = campaign_id
    if record["enrichment"]["status"] not in {"complete", "partial", "failed", "unknown"}:
        record["enrichment"]["status"] = "unknown"
    if record["source"]["input_mode"] not in {"curated_seeds", "apollo_csv", "maps", "portal", "registry"}:
        record["source"]["input_mode"] = None

    if company_name:
        record["company"] = {
            "name": company_name,
            "display_name": _blank_to_none(row.get("company_name_humanized"))
            or _blank_to_none(humanize_company_name(company_name))
            or company_name,
            "website": website,
            "industry": _blank_to_none(row.get("industry")),
            "location": _blank_to_none(row.get("location")),
            "size": _blank_to_none(row.get("company_size")),
            "generic_email": _blank_to_none(row.get("company_generic_email")),
            "linkedin_url": _blank_to_none(row.get("company_linkedin") or row.get("company_linkedin_url")),
            "is_hiring": _hiring_enum(row.get("company_is_hiring") or row.get("website_is_hiring")),
            "open_jobs_summary": _blank_to_none(row.get("company_open_jobs_summary")),
        }
        jobs = row.get("company_open_jobs_count")
        if jobs not in (None, ""):
            try:
                record["company"]["open_jobs_count"] = int(jobs)
            except (TypeError, ValueError):
                pass

    if lead_type == "person" or full_name:
        record["person"] = {
            "full_name": full_name,
            "first_name": first,
            "last_name": last,
            "role": _blank_to_none(row.get("decision_maker_title") or row.get("role")),
            "email": email,
            "email_status": _blank_to_none(row.get("decision_maker_email_status") or row.get("email_status")),
            "location": _blank_to_none(row.get("decision_maker_location")),
            "linkedin_url": linkedin,
            "linkedin_headline": _blank_to_none(row.get("decision_maker_linkedin_headline")),
            "linkedin_about": _blank_to_none(row.get("decision_maker_linkedin_about")),
            "linkedin_post_summary": _blank_to_none(row.get("decision_maker_linkedin_post_summary")),
        }

    if lead_type == "listing":
        record["listing"] = {
            "portal": _blank_to_none(row.get("listing.portal") or row.get("listing_portal")),
            "listing_id": _blank_to_none(row.get("listing.listing_id") or row.get("listing_id")),
            "url": _blank_to_none(row.get("listing.url") or row.get("listing_url")),
            "title": _blank_to_none(row.get("listing.title") or row.get("listing_title")),
        }

    extra_contacts = row.get("contacts")
    if isinstance(extra_contacts, list):
        cleaned = []
        for item in extra_contacts:
            if isinstance(item, Mapping) and _blank_to_none(item.get("name")):
                cleaned.append(
                    {
                        "name": str(item["name"]).strip(),
                        "role": _blank_to_none(item.get("role")),
                        "phone": _blank_to_none(item.get("phone")),
                        "email": _blank_to_none(item.get("email")),
                    }
                )
        record["contacts"] = cleaned

    suppression = row.get("suppression_checked")
    if suppression in (True, "true", "1", 1):
        record["consent"]["suppression_checked"] = {
            "list": _blank_to_none(row.get("suppression_list")) or "campaign_dedup",
            "status": "clear",
            "checked_at": collected,
        }
    lawful = _blank_to_none(row.get("consent.lawful_basis") or row.get("lawful_basis"))
    if lawful:
        record["consent"]["lawful_basis"] = lawful

    return record


def _hiring_enum(value: Any) -> Optional[str]:
    text = (_blank_to_none(value) or "").lower()
    if text in {"yes", "no", "unknown"}:
        return text
    return None


def _schema_validator():
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource

    lead = json.loads(LEAD_RECORD_SCHEMA_PATH.read_text(encoding="utf-8"))
    common = json.loads(COMMON_SCHEMA_PATH.read_text(encoding="utf-8"))
    registry = Registry().with_resources(
        [
            (common["$id"], Resource.from_contents(common)),
            (lead["$id"], Resource.from_contents(lead)),
        ]
    )
    return Draft202012Validator(
        lead,
        registry=registry,
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )


def validate_lead_record(record: Mapping[str, Any]) -> None:
    validator = _schema_validator()
    errors = sorted(validator.iter_errors(record), key=lambda e: list(e.path))
    if errors:
        detail = "; ".join(f"{'/'.join(str(p) for p in err.path)}: {err.message}" for err in errors[:8])
        raise LeadRecordInvalid(detail)


def rows_to_lead_records(
    rows: Iterable[Mapping[str, Any]],
    *,
    client_id: str,
    campaign_id: Optional[str] = None,
    run_id: Optional[str] = None,
    language: Optional[str] = None,
    validate: bool = True,
) -> list[dict[str, Any]]:
    records = []
    for index, row in enumerate(rows, start=1):
        record = row_to_lead_record(
            row,
            client_id=client_id,
            index=index,
            campaign_id=campaign_id,
            run_id=run_id,
            language=language,
        )
        if validate:
            validate_lead_record(record)
        records.append(record)
    return records


def write_lead_records_jsonl(path: Path, records: Iterable[Mapping[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for record in records:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path
