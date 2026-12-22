"""Deterministic harness orchestrator.

Walks ``seed_scrape → enrich → score → dedupe → export`` in code. Each step
writes a validated payload. Hitting the tool-call cap kills the session and
keeps whatever partial outputs already exist.
"""
from __future__ import annotations

import csv
import json
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlparse

from agent.harness.demo import DEMO_ENRICHMENT, DEMO_SEEDS, DEMO_SENDER_TERMS
from agent.harness.fill import fill_step_schema
from agent.harness.guard import (
    SessionGuard,
    SessionKilled,
    harness_session,
    write_run_summary,
)
from agent.harness.schemas import SchemaRejected, validate_step_output
from agent.harness.status import put_status
from agent.harness.steps import HARNESS_STEPS, assert_step_order
from agent.integrations.llm_adapter import (
    Completer,
    LLMConfigError,
    MockAdapter,
    get_adapter,
    resolve_provider_config,
)
from agent.models import InputMode, Lead, LeadSource, SenderProfile
from agent.utils.keyword_score import score_lead
from agent.utils.logger import log

StepFn = Callable[[dict[str, Any], SessionGuard], dict[str, Any]]


def _root_domain(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url if str(url).startswith("http") else f"https://{url}")
    return parsed.netloc.lower().removeprefix("www.")


def _now_id() -> str:
    return f"harness_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"


def _output_dir(run_id: str, explicit: Optional[Path] = None) -> Path:
    if explicit is not None:
        path = explicit
    else:
        path = Path(os.environ.get("DATA_ROOT", "data")) / "harness_runs" / run_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames: list[str] = []
    for row in rows:
        for key in row:
            if key not in fieldnames:
                fieldnames.append(key)
    if not fieldnames:
        fieldnames = ["company_name"]
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    return path


def _publish(run_id: str, guard: SessionGuard, extra: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    payload = guard.snapshot()
    if extra:
        payload.update(extra)
    put_status(run_id, payload)
    return payload


def _maybe_llm_fill(
    step: str,
    base: dict[str, Any],
    adapter: Optional[Completer],
    guard: SessionGuard,
    *,
    use_llm: bool,
) -> dict[str, Any]:
    if not use_llm or adapter is None:
        return validate_step_output(step, base).model_dump()
    return fill_step_schema(step, base, adapter, context=base, guard=guard)


# ── Demo / CSV step handlers ─────────────────────────────────────────────────


def _demo_seed_scrape(state: dict[str, Any], guard: SessionGuard) -> dict[str, Any]:
    seeds = list(state.get("seeds") or DEMO_SEEDS)
    companies = []
    seen: set[str] = set()
    for row in seeds:
        name = (row.get("company_name") or "").strip()
        if not name:
            continue
        key = _root_domain(row.get("website") or "") or name.lower()
        if key in seen:
            continue
        seen.add(key)
        companies.append(
            {
                "company_name": name,
                "website": row.get("website"),
                "location": row.get("location"),
                "industry": row.get("industry"),
                "source_url": row.get("source_url"),
            }
        )
    return {"step": "seed_scrape", "companies": companies, "notes": None}


def _demo_enrich(state: dict[str, Any], guard: SessionGuard) -> dict[str, Any]:
    companies = (state.get("seed_scrape") or {}).get("companies") or []
    leads = []
    catalog = state.get("enrichment_catalog") or DEMO_ENRICHMENT
    for company in companies:
        name = company["company_name"]
        extra = dict(catalog.get(name) or {})
        leads.append(
            {
                "company_name": name,
                "website": company.get("website"),
                "website_summary": extra.get("website_summary")
                or f"{name} public website.",
                "services_offered": extra.get("services_offered") or [],
                "decision_maker_name": extra.get("decision_maker_name"),
                "decision_maker_title": extra.get("decision_maker_title"),
                "decision_maker_email": extra.get("decision_maker_email"),
                "decision_maker_linkedin": extra.get("decision_maker_linkedin"),
                "qualification_notes": extra.get("qualification_notes"),
            }
        )
    return {"step": "enrich", "leads": leads, "notes": None}


def _score_rows(leads: list[dict[str, Any]], sender: SenderProfile) -> list[dict[str, Any]]:
    scored = []
    for row in leads:
        lead = Lead(
            lead_id=row.get("lead_id") or f"lead_{row.get('company_name', 'x')}",
            company_name=row["company_name"],
            website=row.get("website"),
            lead_source=LeadSource.MANUAL,
            run_id="harness",
            client_id=sender.client_id,
            input_mode=InputMode.CURATED_SEEDS,
        )
        if row.get("website_summary"):
            from agent.models import WebsiteAnalysis

            lead.website_analysis = WebsiteAnalysis(
                website_summary=row.get("website_summary"),
                services_offered=list(row.get("services_offered") or []),
            )
        scored_lead = score_lead(lead, sender)
        out = dict(row)
        out["lead_score"] = int(scored_lead.lead_score or 0)
        out["matched_terms"] = list(scored_lead.matched_terms or [])
        out["score_method"] = "keyword_overlap"
        scored.append(out)
    return scored


def _demo_score(state: dict[str, Any], guard: SessionGuard) -> dict[str, Any]:
    leads = (state.get("enrich") or {}).get("leads") or []
    sender = state.get("sender") or SenderProfile(
        client_id="demo",
        name="Demo Operator",
        services=["workflow automation", "operations analytics"],
        target_pain_points=["manual intake", "slow operations"],
        core_offer="Save time and money per lead",
    )
    scored = _score_rows(leads, sender)
    slim = [
        {
            "company_name": row["company_name"],
            "lead_score": row["lead_score"],
            "matched_terms": row["matched_terms"],
            "score_method": "keyword_overlap",
            "qualification_notes": row.get("qualification_notes"),
        }
        for row in scored
    ]
    state["_scored_rows"] = scored
    return {"step": "score", "leads": slim, "notes": None}


def _demo_dedupe(state: dict[str, Any], guard: SessionGuard) -> dict[str, Any]:
    rows = list(state.get("_scored_rows") or (state.get("enrich") or {}).get("leads") or [])
    kept: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    seen_email: set[str] = set()
    seen_domain: set[str] = set()
    for row in rows:
        email = (row.get("decision_maker_email") or "").strip().lower()
        domain = _root_domain(row.get("website") or "")
        reason = None
        if email and email in seen_email:
            reason = f"duplicate_email:{email}"
        elif domain and domain in seen_domain:
            reason = f"duplicate_domain:{domain}"
        if reason:
            dropped.append({**row, "dedupe_reason": reason})
            continue
        if email:
            seen_email.add(email)
        if domain:
            seen_domain.add(domain)
        kept.append(row)
    state["_kept_rows"] = kept
    return {"step": "dedupe", "kept": kept, "dropped": dropped, "notes": None}


def _canonical_export(
    kept: list[dict[str, Any]],
    out_dir: Path,
    *,
    client_id: str,
    campaign_id: Optional[str] = None,
    run_id: Optional[str] = None,
) -> dict[str, Any]:
    from agent.utils.standard_sheet import export_delivery

    csv_path = _write_csv(out_dir / "export.csv", kept)
    delivery = export_delivery(
        kept,
        out_dir,
        client_id=client_id,
        campaign_id=campaign_id,
        run_id=run_id,
    )
    return {
        "step": "export",
        "lead_count": len(kept),
        "csv_path": str(csv_path),
        "summary_path": str(out_dir / "summary.json"),
        "lead_records_jsonl": delivery["lead_records_jsonl"],
        "standard_sheet_xlsx": delivery["standard_sheet_xlsx"],
        "notes": None,
    }


def _demo_export(state: dict[str, Any], guard: SessionGuard) -> dict[str, Any]:
    kept = list(state.get("_kept_rows") or (state.get("dedupe") or {}).get("kept") or [])
    out_dir: Path = state["output_dir"]
    sender = state.get("sender")
    client_id = getattr(sender, "client_id", None) or "demo"
    return _canonical_export(kept, out_dir, client_id=client_id, run_id=out_dir.name)


DEMO_HANDLERS: dict[str, StepFn] = {
    "seed_scrape": _demo_seed_scrape,
    "enrich": _demo_enrich,
    "score": _demo_score,
    "dedupe": _demo_dedupe,
    "export": _demo_export,
}


# ── Campaign handlers (existing stage CSVs / utils) ───────────────────────────


def _read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _campaign_seed_scrape(state: dict[str, Any], guard: SessionGuard) -> dict[str, Any]:
    from agent.utils.campaign_config import load_campaign
    from agent.utils.icp_match import match_company
    from agent.utils.icp_rules import ensure_stages_dir, load_icp_rules, stage_path
    from agent.utils.seed_sources import run_source
    from agent.utils.stage_artifacts import write_stage_csv

    campaign = load_campaign(state["campaign_id"])
    ensure_stages_dir(campaign)
    raw_path = stage_path(campaign, "raw_seeds")
    if not raw_path.exists():
        if campaign.seeds_csv.exists():
            run_source(campaign.campaign_id, "csv_ingest", csv_path=str(campaign.seeds_csv))
        else:
            raise FileNotFoundError(
                f"No stages/01_raw_seeds.csv or seeds.csv for campaign {campaign.campaign_id}. "
                "Add a seed CSV or run scripts/run_seed_source.py first."
            )
    rows = _read_csv(stage_path(campaign, "raw_seeds"))
    rules = load_icp_rules(campaign)
    matched = []
    rejected = []
    for row in rows:
        passed, reasons = match_company(row, rules)
        out = dict(row)
        out["icp_match"] = "pass" if passed else "fail"
        out["icp_match_reasons"] = "; ".join(reasons) if reasons else ""
        (matched if passed else rejected).append(out)
    if matched:
        write_stage_csv(campaign, "icp_matched", matched)
    companies = [
        {
            "company_name": r.get("company_name") or "",
            "website": r.get("website") or None,
            "location": r.get("location") or None,
            "industry": r.get("industry") or None,
            "source_url": r.get("source_url") or None,
        }
        for r in matched
        if (r.get("company_name") or "").strip()
    ]
    state["_campaign"] = campaign
    state["_matched_rows"] = matched
    return {"step": "seed_scrape", "companies": companies, "notes": None}


def _campaign_enrich(state: dict[str, Any], guard: SessionGuard) -> dict[str, Any]:
    from agent.utils.icp_rules import load_icp_rules, stage_path
    from agent.utils.pre_apollo_gate import filter_pre_apollo
    from agent.utils.stage_artifacts import dedupe_seed_rows, write_stage_csv
    from agent.utils.website_seed_check import apply_website_seed_gate

    campaign = state["_campaign"]
    matched = list(state.get("_matched_rows") or [])
    kept, _dropped = dedupe_seed_rows(matched)
    rules = load_icp_rules(campaign)
    kept, rejected = filter_pre_apollo(kept, rules, campaign.campaign_dir)
    kept, rejected = apply_website_seed_gate(kept, rejected)
    if kept:
        write_stage_csv(campaign, "deduped", kept)

    enriched_path = stage_path(campaign, "enriched")
    contactable_path = stage_path(campaign, "apollo_contactable")
    source_rows = _read_csv(enriched_path) or _read_csv(contactable_path)
    live = bool(state.get("live"))
    if not source_rows:
        if live:
            raise RuntimeError(
                "Live enrich needs existing 04_apollo_contactable.csv / 05_enriched.csv, "
                "or run scripts/stage_apollo.py and scripts/stage_enrich.py first. "
                "The harness does not let the LLM launch Apollo or crawl searches."
            )
        # Offline campaign path: carry seed rows forward with empty contact fields.
        source_rows = kept

    leads = []
    for row in source_rows:
        name = (row.get("company_name") or "").strip()
        if not name:
            continue
        leads.append(
            {
                "company_name": name,
                "website": row.get("website") or None,
                "website_summary": row.get("website_summary") or None,
                "services_offered": [
                    p.strip()
                    for p in str(row.get("services_offered") or "").split(";")
                    if p.strip()
                ],
                "decision_maker_name": row.get("decision_maker_name") or None,
                "decision_maker_title": row.get("decision_maker_title") or None,
                "decision_maker_email": row.get("decision_maker_email") or None,
                "decision_maker_linkedin": row.get("decision_maker_linkedin") or None,
                "qualification_notes": row.get("qualification_notes") or None,
            }
        )
    return {"step": "enrich", "leads": leads, "notes": None}


def _campaign_score(state: dict[str, Any], guard: SessionGuard) -> dict[str, Any]:
    from agent.utils.campaign_config import load_run_payload
    from agent.utils.stage_artifacts import write_stage_csv

    campaign = state["_campaign"]
    payload = {}
    try:
        payload = load_run_payload(campaign)
    except Exception:
        payload = {}
    sender_data = payload.get("sender") or {
        "client_id": campaign.campaign_id,
        "name": campaign.campaign_id,
        "services": [],
        "target_pain_points": [],
    }
    sender = SenderProfile(**{k: v for k, v in sender_data.items() if k in SenderProfile.model_fields})
    leads = (state.get("enrich") or {}).get("leads") or []
    scored = _score_rows(leads, sender)
    state["_scored_rows"] = scored
    if scored:
        write_stage_csv(campaign, "scored", scored)
    slim = [
        {
            "company_name": row["company_name"],
            "lead_score": int(row.get("lead_score") or 0),
            "matched_terms": row.get("matched_terms") or [],
            "score_method": "keyword_overlap",
            "qualification_notes": row.get("qualification_notes"),
        }
        for row in scored
    ]
    return {"step": "score", "leads": slim, "notes": None}


def _campaign_export(state: dict[str, Any], guard: SessionGuard) -> dict[str, Any]:
    campaign = state.get("_campaign")
    kept = list(state.get("_kept_rows") or [])
    out_dir: Path = state["output_dir"]
    client_id = campaign.campaign_id if campaign is not None else "campaign"
    exported = _canonical_export(
        kept,
        out_dir,
        client_id=client_id,
        campaign_id=campaign.campaign_id if campaign is not None else None,
        run_id=out_dir.name,
    )
    if campaign is not None:
        campaign_csv = campaign.stages_dir / "harness_export.csv"
        _write_csv(campaign_csv, kept)
    return exported


CAMPAIGN_HANDLERS: dict[str, StepFn] = {
    "seed_scrape": _campaign_seed_scrape,
    "enrich": _campaign_enrich,
    "score": _campaign_score,
    "dedupe": _demo_dedupe,
    "export": _campaign_export,
}


def _load_seeds_csv(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def run_harness(
    *,
    mode: str = "demo",
    campaign_id: Optional[str] = None,
    seeds_csv: Optional[str] = None,
    provider: Optional[str] = None,
    max_tool_calls: Optional[int] = None,
    max_spend_usd: Optional[float] = None,
    use_llm: bool = False,
    live: bool = False,
    output_dir: Optional[Path] = None,
    adapter: Optional[Completer] = None,
    handlers: Optional[dict[str, StepFn]] = None,
    run_id: Optional[str] = None,
) -> dict[str, Any]:
    """Run the five harness steps in code order. Returns the run summary."""
    run_id = run_id or _now_id()
    out_dir = _output_dir(run_id, output_dir)
    observed: list[str] = []

    resolved_provider = provider
    llm: Optional[Completer] = adapter
    if use_llm and llm is None:
        try:
            resolve_provider_config(resolved_provider)
        except LLMConfigError:
            raise
        llm = get_adapter(resolved_provider)
    elif llm is None and (resolved_provider or "").strip().lower() == "mock":
        llm = MockAdapter()

    if mode == "campaign":
        if not campaign_id:
            raise ValueError("campaign mode requires campaign_id")
        step_handlers = handlers or CAMPAIGN_HANDLERS
    else:
        step_handlers = handlers or DEMO_HANDLERS

    seeds = None
    if seeds_csv:
        seeds = _load_seeds_csv(Path(seeds_csv))
    elif mode == "demo":
        seeds = list(DEMO_SEEDS)

    state: dict[str, Any] = {
        "seeds": seeds,
        "campaign_id": campaign_id,
        "live": live,
        "output_dir": out_dir,
        "sender": SenderProfile(
            client_id="demo",
            name="Demo Operator",
            services=["workflow automation", "operations analytics"],
            target_pain_points=["manual intake", "slow operations"],
            core_offer="Save time and money per lead",
        ),
    }

    summary: dict[str, Any]
    with harness_session(
        run_id,
        max_tool_calls=max_tool_calls,
        max_spend_usd=max_spend_usd,
    ) as guard:
        _publish(run_id, guard, {"status": "running", "mode": mode, "provider": resolved_provider})
        try:
            for step in HARNESS_STEPS:
                guard.begin_step(step)
                handler = step_handlers[step]
                raw = handler(state, guard)
                filled = _maybe_llm_fill(step, raw, llm, guard, use_llm=use_llm)
                validated = validate_step_output(step, filled).model_dump()
                observed.append(step)
                assert_step_order(observed)
                state[step] = validated
                guard.save_partial(step, validated)
                (out_dir / f"{step}.json").write_text(
                    json.dumps(validated, indent=2, default=str), encoding="utf-8"
                )
                _publish(
                    run_id,
                    guard,
                    {
                        "status": "running",
                        "mode": mode,
                        "provider": resolved_provider,
                        "completed_steps": list(observed),
                    },
                )
            summary = guard.summary(status="complete")
        except SessionKilled as exc:
            summary = dict(exc.summary)
            summary["status"] = "killed"
            summary["partial_outputs"] = dict(guard.partial_outputs)
            log.warning("Harness session killed: %s", summary.get("stop_reason"))
        except SchemaRejected as exc:
            guard.kill(str(exc))
            summary = guard.summary(status="failed")
            summary["stop_reason"] = str(exc)
        except Exception as exc:
            guard.kill(f"{type(exc).__name__}: {exc}")
            summary = guard.summary(status="failed")
            summary["stop_reason"] = f"{type(exc).__name__}: {exc}"
            log.exception("Harness run failed")

        summary["mode"] = mode
        summary["provider"] = resolved_provider
        summary["completed_steps"] = list(observed)
        summary["output_dir"] = str(out_dir)
        summary["use_llm"] = use_llm
        write_run_summary(out_dir / "summary.json", summary)
        put_status(run_id, summary)
        return summary
