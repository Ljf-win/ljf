#!/usr/bin/env python3
"""init_result.py - write the contract-shaped result.json scaffold.

The scaffold is the floor deliverable: every output_contract field exists with
an explicit null and a reason, so a partially finished run is still a valid,
honest submission. Mirrors the three contract shapes the platform can send:

  - absent        -> default contract (see references/output-schema.md)
  - dict          -> use its keys
  - list          -> each item is a string or {"name": ...}

Usage:
  python init_result.py --case /input/case.json --work /app/work --output /app/output

Exit 0 on success; writes /app/output/result.json.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

DEFAULT_CONTRACT = [
    "editable_source",
    "exported_artifacts",
    "rendered_preview",
    "entity_relation_table",
    "verification_report",
    "sources",
]


def contract_fields(case: dict) -> list:
    oc = case.get("output_contract")
    if isinstance(oc, dict):
        return list(oc.keys())
    if isinstance(oc, list):
        out = []
        for item in oc:
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, dict) and item.get("name"):
                out.append(item["name"])
        return out
    return list(DEFAULT_CONTRACT)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--output", required=True)
    args = ap.parse_args()

    try:
        with open(args.case, "r", encoding="utf-8-sig") as fh:
            case = json.load(fh)
    except Exception as e:
        result = {
            "case_id": None,
            "status": "failed_input",
            "error": "cannot read case.json: %s" % e,
            "null_reasons": {},
        }
        os.makedirs(args.output, exist_ok=True)
        with open(os.path.join(args.output, "result.json"), "w", encoding="utf-8") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=1)
        print(json.dumps({"status": "failed_input"}))
        return 0  # floor written; honest failure state, not a crash

    fields = contract_fields(case)
    body = {"case_id": case.get("case_id")}
    null_reasons = {}
    for f in fields:
        body[f] = None
        null_reasons[f] = "not yet produced"
    body.update({
        "status": "running",
        "uncertainty": [],
        "null_reasons": null_reasons,
        "change_records": [],
    })
    os.makedirs(args.output, exist_ok=True)
    with open(os.path.join(args.output, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(body, fh, ensure_ascii=False, indent=1)
    print(json.dumps({"status": "running", "contract_fields": fields}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
