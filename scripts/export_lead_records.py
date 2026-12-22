"""
Export schema-validated lead records and the standardized 5-tab workbook.

  python scripts/export_lead_records.py --demo
  python scripts/export_lead_records.py --input path/to/export.csv --client-id demo
  python scripts/run_harness.py --demo   # harness export step writes the same artifacts
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent.harness.demo import DEMO_ENRICHMENT, DEMO_SEEDS
from agent.utils.standard_sheet import export_delivery


def _demo_rows() -> list[dict]:
    rows = []
    seen = set()
    for seed in DEMO_SEEDS:
        name = seed["company_name"]
        if name in seen:
            continue
        seen.add(name)
        extra = DEMO_ENRICHMENT.get(name) or {}
        rows.append({**seed, **extra, "lead_source": "manual"})
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Export lead_record JSONL and 5-tab sheet")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--input", default="", help="Flat CSV of funnel rows")
    parser.add_argument("--client-id", default="demo")
    parser.add_argument("--campaign-id", default="")
    parser.add_argument("--output-dir", default="")
    args = parser.parse_args()

    if args.demo:
        rows = _demo_rows()
    elif args.input:
        with Path(args.input).open(encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
    else:
        print("ERROR: pass --demo or --input", file=sys.stderr)
        return 2

    out = Path(args.output_dir) if args.output_dir else Path("outputs") / "lead_export"
    result = export_delivery(
        rows,
        out,
        client_id=args.client_id,
        campaign_id=args.campaign_id or None,
    )
    printable = {k: v for k, v in result.items() if k != "records"}
    print(json.dumps(printable, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
