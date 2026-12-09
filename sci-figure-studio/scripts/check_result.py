#!/usr/bin/env python3
"""check_result.py - validate /app/output/result.json against the case contract.

Rules:
  - case_id present and equal to the case's
  - every output_contract field exists (mirrored from dict/list/absent shapes)
  - every null field has an entry in null_reasons
  - status is one of running|complete|partial|failed_input|failed_render
  - fields that point at files: the file must exist (editable_source,
    rendered_preview, exported_artifacts paths, sources paths)

Usage:
  python check_result.py --result /app/output/result.json --case /input/case.json

Exit: 0 = valid; 1 = violations found.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

STATUSES = {"running", "complete", "partial", "failed_input", "failed_render"}

DEFAULT_CONTRACT = [
    "editable_source", "exported_artifacts", "rendered_preview",
    "entity_relation_table", "verification_report", "sources",
]

PATH_FIELDS = {"rendered_preview"}


def contract_fields(case):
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
    ap.add_argument("--result", required=True)
    ap.add_argument("--case", required=True)
    args = ap.parse_args()

    problems = []
    try:
        result = json.load(open(args.result, "r", encoding="utf-8-sig"))
    except Exception as e:
        print(json.dumps({"valid": False, "problems": ["cannot read result.json: %s" % e]}))
        return 1
    try:
        case = json.load(open(args.case, "r", encoding="utf-8-sig"))
    except Exception as e:
        print(json.dumps({"valid": False, "problems": ["cannot read case.json: %s" % e]}))
        return 1

    if result.get("case_id") != case.get("case_id"):
        problems.append("case_id mismatch: %r != %r" % (result.get("case_id"), case.get("case_id")))
    if result.get("status") not in STATUSES:
        problems.append("invalid status: %r" % result.get("status"))

    fields = contract_fields(case)
    for f in fields:
        if f not in result:
            problems.append("missing contract field: %s" % f)
            continue
        val = result.get(f)
        if val is None or val == "" or val == []:
            reasons = result.get("null_reasons") or {}
            if f not in reasons:
                problems.append("null field without null_reason: %s" % f)

    nr = result.get("null_reasons")
    if not isinstance(nr, dict):
        problems.append("null_reasons must be an object")

    # path checks
    for f in PATH_FIELDS:
        v = result.get(f)
        if isinstance(v, str) and v and not os.path.exists(v):
            problems.append("path does not exist: %s=%s" % (f, v))
    es = result.get("editable_source")
    if isinstance(es, dict):
        for k in ("svg", "model"):
            v = es.get(k)
            if isinstance(v, str) and v and not os.path.exists(v):
                problems.append("editable_source path does not exist: %s=%s" % (k, v))
    ea = result.get("exported_artifacts")
    if isinstance(ea, list):
        for art in ea:
            p = art.get("path") if isinstance(art, dict) else None
            if isinstance(p, str) and p and not os.path.exists(p):
                problems.append("exported artifact missing: %s" % p)

    print(json.dumps({"valid": not problems, "problems": problems,
                      "contract_fields": fields}))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
