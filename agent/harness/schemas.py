"""Strict Pydantic v2 output schemas for each harness step.

The LLM may fill structured fields for the *current* step only. Extra keys
such as ``next_step``, ``tool_calls``, or ``search`` are rejected.
"""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

FORBIDDEN_CONTROL_KEYS = frozenset(
    {
        "next_step",
        "next_action",
        "action",
        "tool",
        "tools",
        "tool_call",
        "tool_calls",
        "function_call",
        "function_calls",
        "search",
        "searches",
        "spawn",
        "goto",
        "transition",
    }
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SeedCompany(StrictModel):
    company_name: str = Field(min_length=1)
    website: Optional[str] = None
    location: Optional[str] = None
    industry: Optional[str] = None
    source_url: Optional[str] = None


class SeedScrapeOutput(StrictModel):
    step: str = "seed_scrape"
    companies: list[SeedCompany] = Field(default_factory=list)
    notes: Optional[str] = None

    @field_validator("step")
    @classmethod
    def _step_locked(cls, value: str) -> str:
        if value != "seed_scrape":
            raise ValueError("seed_scrape output cannot rename the step")
        return value


class EnrichLead(StrictModel):
    company_name: str = Field(min_length=1)
    website: Optional[str] = None
    website_summary: Optional[str] = None
    services_offered: list[str] = Field(default_factory=list)
    decision_maker_name: Optional[str] = None
    decision_maker_title: Optional[str] = None
    decision_maker_email: Optional[str] = None
    decision_maker_linkedin: Optional[str] = None
    qualification_notes: Optional[str] = None


class EnrichOutput(StrictModel):
    step: str = "enrich"
    leads: list[EnrichLead] = Field(default_factory=list)
    notes: Optional[str] = None

    @field_validator("step")
    @classmethod
    def _step_locked(cls, value: str) -> str:
        if value != "enrich":
            raise ValueError("enrich output cannot rename the step")
        return value


class ScoreLead(StrictModel):
    company_name: str = Field(min_length=1)
    lead_score: int = Field(ge=0, le=100)
    matched_terms: list[str] = Field(default_factory=list)
    score_method: str = "keyword_overlap"
    qualification_notes: Optional[str] = None


class ScoreOutput(StrictModel):
    step: str = "score"
    leads: list[ScoreLead] = Field(default_factory=list)
    notes: Optional[str] = None

    @field_validator("step")
    @classmethod
    def _step_locked(cls, value: str) -> str:
        if value != "score":
            raise ValueError("score output cannot rename the step")
        return value

    @field_validator("leads")
    @classmethod
    def _keyword_method(cls, leads: list[ScoreLead]) -> list[ScoreLead]:
        for lead in leads:
            if lead.score_method != "keyword_overlap":
                raise ValueError("score_method must stay keyword_overlap")
        return leads


class DedupeOutput(StrictModel):
    step: str = "dedupe"
    kept: list[dict[str, Any]] = Field(default_factory=list)
    dropped: list[dict[str, Any]] = Field(default_factory=list)
    notes: Optional[str] = None

    @field_validator("step")
    @classmethod
    def _step_locked(cls, value: str) -> str:
        if value != "dedupe":
            raise ValueError("dedupe output cannot rename the step")
        return value


class ExportOutput(StrictModel):
    step: str = "export"
    lead_count: int = Field(ge=0)
    csv_path: Optional[str] = None
    summary_path: Optional[str] = None
    lead_records_jsonl: Optional[str] = None
    standard_sheet_xlsx: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("step")
    @classmethod
    def _step_locked(cls, value: str) -> str:
        if value != "export":
            raise ValueError("export output cannot rename the step")
        return value


STEP_SCHEMAS: dict[str, type[StrictModel]] = {
    "seed_scrape": SeedScrapeOutput,
    "enrich": EnrichOutput,
    "score": ScoreOutput,
    "dedupe": DedupeOutput,
    "export": ExportOutput,
}

# Fields the LLM is allowed to fill. Control-flow keys are never in this set.
LLM_FILLABLE_FIELDS: dict[str, frozenset[str]] = {
    "seed_scrape": frozenset({"notes"}),
    "enrich": frozenset({"notes", "leads"}),
    "score": frozenset({"notes"}),
    "dedupe": frozenset({"notes"}),
    "export": frozenset({"notes"}),
}


class SchemaRejected(ValueError):
    """Raised when a step payload fails strict validation after bounded repairs."""

    def __init__(self, step: str, detail: str):
        self.step = step
        self.detail = detail
        super().__init__(f"Step {step!r} schema rejected: {detail}")


def reject_control_keys(payload: Any, *, path: str = "") -> None:
    if isinstance(payload, dict):
        for key, value in payload.items():
            lowered = str(key).strip().lower()
            if lowered in FORBIDDEN_CONTROL_KEYS:
                where = f"{path}.{key}" if path else str(key)
                raise SchemaRejected(
                    path.split(".")[0] or "payload",
                    f"forbidden control field {where!r} — the LLM cannot choose "
                    "the next action or spawn tool calls",
                )
            reject_control_keys(value, path=f"{path}.{key}" if path else str(key))
    elif isinstance(payload, list):
        for i, item in enumerate(payload):
            reject_control_keys(item, path=f"{path}[{i}]")


def validate_step_output(step: str, payload: Any) -> StrictModel:
    """Validate ``payload`` against the step schema. Extra/control keys fail."""
    schema = STEP_SCHEMAS.get(step)
    if schema is None:
        raise SchemaRejected(step, f"no schema registered for step {step!r}")
    if not isinstance(payload, dict):
        raise SchemaRejected(step, "step output must be a JSON object")
    reject_control_keys(payload, path=step)
    try:
        return schema.model_validate(payload)
    except ValidationError as exc:
        raise SchemaRejected(step, exc.errors(include_url=False).__repr__()) from exc


def merge_llm_fields(step: str, base: dict[str, Any], llm_payload: dict[str, Any]) -> dict[str, Any]:
    """Copy only fillable fields from the LLM onto the deterministic base."""
    allowed = LLM_FILLABLE_FIELDS.get(step, frozenset())
    merged = dict(base)
    for key, value in llm_payload.items():
        if key in allowed:
            merged[key] = value
    merged["step"] = step
    return merged
