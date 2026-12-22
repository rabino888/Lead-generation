"""Ask the chosen LLM to fill the current step schema — never to pick a step."""
from __future__ import annotations

import json
from typing import Any, Optional

from agent.harness.guard import SessionGuard, current_guard
from agent.harness.schemas import (
    LLM_FILLABLE_FIELDS,
    SchemaRejected,
    merge_llm_fields,
    reject_control_keys,
    validate_step_output,
)
from agent.integrations.llm_adapter import Completer, parse_json_payload

_SYSTEM = (
    "You fill structured fields for ONE lead-generation step. "
    "Return a single JSON object that matches the schema. "
    "Do not choose the next step. Do not call tools. Do not search. "
    "Do not include keys named next_step, action, tool_calls, or search."
)


def fill_step_schema(
    step: str,
    base: dict[str, Any],
    adapter: Completer,
    *,
    context: Optional[dict[str, Any]] = None,
    guard: Optional[SessionGuard] = None,
) -> dict[str, Any]:
    """Validate ``base``, optionally asking the LLM to fill allowed fields.

    Schema-repair retries are bounded (max 1–2) and each attempt counts
    against the run tool-call cap.
    """
    session = guard or current_guard()
    repairs = session.max_schema_repairs if session is not None else 2
    allowed = sorted(LLM_FILLABLE_FIELDS.get(step, frozenset()))
    prompt = (
        f"Current step: {step}\n"
        f"Fill only these fields: {allowed}\n"
        f"Deterministic context (do not invent contacts or emails):\n"
        f"{json.dumps(context or base, default=str)[:6000]}\n"
        "Return JSON only."
    )

    last_error = ""
    raw = adapter.complete(prompt, system=_SYSTEM, max_tokens=800)
    for attempt in range(repairs + 1):
        try:
            parsed = parse_json_payload(raw)
            if not isinstance(parsed, dict):
                raise SchemaRejected(step, "LLM output must be a JSON object")
            reject_control_keys(parsed, path=step)
            merged = merge_llm_fields(step, base, parsed)
            validated = validate_step_output(step, merged)
            return validated.model_dump()
        except (SchemaRejected, ValueError, json.JSONDecodeError) as exc:
            last_error = str(exc)
            if attempt >= repairs:
                break
            repair_prompt = (
                f"The previous JSON failed validation for step {step}: {last_error}\n"
                f"Return a corrected JSON object with only {allowed}. "
                "Do not add next_step, tool_calls, or search."
            )
            raw = adapter.complete(repair_prompt, system=_SYSTEM, max_tokens=800)

    raise SchemaRejected(step, f"invalid after {repairs} repair attempt(s): {last_error}")
