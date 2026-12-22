"""Code-defined harness step sequence.

The company funnel instantiates these five steps with extra gates (ICP match,
pre-Apollo, QA, segments). Those gates also live in code — never in a prompt.
"""
from __future__ import annotations

from typing import Optional

# Public contract from docs/lead-gen-workflow.md section 2.
HARNESS_STEPS: tuple[str, ...] = (
    "seed_scrape",
    "enrich",
    "score",
    "dedupe",
    "export",
)

# Existing company-funnel artifacts grouped under each harness step.
# Pre-Apollo dedupe stays inside enrich so paid contact reveal never runs first.
STEP_STAGE_MAP: dict[str, tuple[str, ...]] = {
    "seed_scrape": ("raw_seeds", "icp_matched"),
    "enrich": ("deduped", "apollo_contactable", "enriched"),
    "score": ("scored",),
    "dedupe": ("scored",),
    "export": ("qa_flags", "outreach_segments"),
}


def next_step(current: Optional[str]) -> Optional[str]:
    """Return the following harness step, or None after export.

    Transitions are a table lookup. Callers must not ask an LLM for this.
    """
    if current is None:
        return HARNESS_STEPS[0]
    try:
        idx = HARNESS_STEPS.index(current)
    except ValueError as exc:
        raise ValueError(
            f"Unknown harness step {current!r}. Expected one of: {', '.join(HARNESS_STEPS)}"
        ) from exc
    nxt = idx + 1
    if nxt >= len(HARNESS_STEPS):
        return None
    return HARNESS_STEPS[nxt]


def assert_step_order(observed: list[str]) -> None:
    """Raise if ``observed`` is not a prefix of the canonical sequence."""
    expected = list(HARNESS_STEPS[: len(observed)])
    if observed != expected:
        raise ValueError(
            f"Harness steps ran out of order: {observed!r}. Expected prefix {expected!r}."
        )
