"""
Run the deterministic lead-gen harness.

  python scripts/run_harness.py --demo
  python scripts/run_harness.py --demo --provider mock --max-tool-calls 20
  python scripts/run_harness.py --seeds path/to/seeds.csv --provider ollama --use-llm
  python scripts/run_harness.py --campaign {campaign_id} --max-tool-calls 40 --max-spend-usd 2.00

The LLM never chooses the next step. Hitting the tool-call or spend cap kills
the session and keeps partial outputs plus summary.json.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

load_dotenv(ROOT / ".env", override=True)

from agent.harness.orchestrator import run_harness
from agent.integrations.llm_adapter import LLMConfigError, SUPPORTED_PROVIDERS


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic lead-gen harness (save time and money per lead)"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true", help="Offline demo with fictional companies")
    mode.add_argument("--campaign", default="", help="Existing campaign id under data/")
    mode.add_argument("--seeds", default="", help="CSV of company_name,website seeds")
    parser.add_argument(
        "--provider",
        default="",
        help="LLM provider: " + ", ".join(p for p in SUPPORTED_PROVIDERS if p != "mock") + ", mock",
    )
    parser.add_argument("--use-llm", action="store_true", help="Ask the chosen LLM to fill step JSON")
    parser.add_argument("--live", action="store_true", help="Campaign mode: require existing enrich CSVs")
    parser.add_argument("--max-tool-calls", type=int, default=None)
    parser.add_argument("--max-spend-usd", type=float, default=None)
    parser.add_argument("--output-dir", default="", help="Where to write step JSON, CSV, and summary")
    args = parser.parse_args()

    if not (args.demo or args.campaign or args.seeds):
        args.demo = True

    provider = (args.provider or "").strip() or None
    use_llm = bool(args.use_llm)
    if use_llm and not provider:
        provider = None  # resolve_provider_config reads LLM_PROVIDER

    try:
        summary = run_harness(
            mode="campaign" if args.campaign else "demo",
            campaign_id=args.campaign or None,
            seeds_csv=args.seeds or None,
            provider=provider or ("mock" if args.demo and not use_llm else provider),
            max_tool_calls=args.max_tool_calls,
            max_spend_usd=args.max_spend_usd,
            use_llm=use_llm,
            live=args.live,
            output_dir=Path(args.output_dir) if args.output_dir else None,
        )
    except LLMConfigError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print(json.dumps({k: summary[k] for k in (
        "run_id", "status", "stop_reason", "calls_used", "max_tool_calls",
        "estimated_spend_usd", "estimated_savings_usd", "completed_steps", "output_dir",
    ) if k in summary}, indent=2))
    status = summary.get("status")
    if status == "complete":
        return 0
    if status == "killed":
        return 3
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
