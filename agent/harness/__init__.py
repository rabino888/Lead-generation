"""Deterministic orchestration harness for the lead-gen funnel.

Step order, schema validation, provider routing, and the tool-call cap live
in this package. The LLM never chooses the next action.
"""
from agent.harness.steps import HARNESS_STEPS, next_step

__all__ = ["HARNESS_STEPS", "next_step"]
