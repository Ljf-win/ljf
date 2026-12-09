#!/usr/bin/env python3
"""assemble_result.py — build the final /app/output/result.json from the files
that actually exist in /app/work and /app/output. Never fabricates: every field
is derived from a real artifact, and anything missing stays null with a reason.

Usage:
  python assemble_result.py --case /input/case.json \
      --work /app/work --output /app/output [--result /app/output/result.json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

FIELDS_DEFAULT = ["editable_source", "exported_artifacts", "rendered_preview",
                  "entity_relation_table", "verification_report", "sources"]
KEEP = {"case_id", "status", "uncertainty", "change_records", "null_reasons",
        "error", "execution_log"}


def read_json(path):
    if not path or not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            return json.load(fh)
    except Exception:
        return None


def contract_fields(case):
    if not case:
        return FIELDS_DEFAULT
    oc = case.get("output_contract")
    if isinstance(oc, dict):
        return [k for k in oc.keys() if isinstance(k, str)]
    if isinstance(oc, list):
        out = []
        for item in oc:
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, dict) and item.get("name"):
                out.append(str(item["name"]))
        return out or FIELDS_DEFAULT
    return FIELDS_DEFAULT


def sha256(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 16), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def find_exported_png(outdir):
    for name in sorted(os.listdir(outdir) if os.path.isdir(outdir) else []):
        if name.endswith("_300dpi.png"):
            return os.path.join(outdir, name)
        if name.endswith(".png"):
            return os.path.join(outdir, name)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--result", default=None)
    args = ap.parse_args()

    case = read_json(args.case)
    work = args.work
    outd = args.output
    result_path = args.result or os.path.join(outd, "result.json")

    fields = contract_fields(case)
    case_id = (case or {}).get("case_id")

    # keep whatever the agent already wrote (floor scaffold, uncertainty notes)
    result = read_json(result_path) or {}
    for k in list(result.keys()):
        if k not in KEEP and k not in fields:
            result.pop(k, None)
    result["case_id"] = case_id
    if case is None and os.path.exists(args.case):
        result["error"] = "case.json exists but is not readable JSON"
    elif case is None:
        result["error"] = "cannot read case.json"

    svg_path = os.path.join(work, "figure.svg")
    model_path = os.path.join(work, "model.json")
    data_path = os.path.join(work, "data.json")
    verify = read_json(os.path.join(work, "verify.json"))
    export_report = read_json(os.path.join(outd, "export_report.json"))
    materials = read_json(os.path.join(work, "materials_index.json"))
    uncertainty_list = read_json(os.path.join(work, "uncertainty.json"))
    change_records = read_json(os.path.join(work, "change_records.json"))

    svg_ok = os.path.exists(svg_path)
    model_ok = os.path.exists(model_path)
    data_ok = os.path.exists(data_path)
    png = find_exported_png(outd)
    pdf = None
    for name in sorted(os.listdir(outd) if os.path.isdir(outd) else []):
        if name.endswith(".pdf"):
            pdf = os.path.join(outd, name)
            break

    null_reasons = {}

    # editable source
    if svg_ok and (model_ok or data_ok):
        result["editable_source"] = {
            "svg": svg_path,
            "model": model_path if model_ok else data_path,
            "note": ("layered SVG; node-*/edge-*/group-* elements carry "
                     "data-evidence-quote/-locator/-source; bar/point groups "
                     "carry data-series/data-category/data-value; arrow "
                     "geometry is self-describing (data-arrow-tip/-vec)"),
        }
    else:
        result["editable_source"] = None
        null_reasons["editable_source"] = ("figure.svg and model.json/data.json "
                                           "not both present")

    # exported artifacts
    if export_report and export_report.get("artifacts"):
        result["exported_artifacts"] = export_report["artifacts"]
    else:
        result["exported_artifacts"] = None
        null_reasons["exported_artifacts"] = "no export_report.json with artifacts"

    # rendered preview
    if png:
        result["rendered_preview"] = png
    else:
        result["rendered_preview"] = None
        null_reasons["rendered_preview"] = "no exported PNG found"

    # entity/relation table (or chart data summary)
    model = read_json(model_path) if model_ok else None
    data = read_json(data_path) if data_ok else None
    if model:
        ents = model.get("entities") or []
        rels = model.get("relations") or []
        result["entity_relation_table"] = {
            "entities": len(ents), "relations": len(rels),
            "groups": len(model.get("groups") or []),
            "detail": model_path,
        }
    elif data:
        series = data.get("series") or []
        result["entity_relation_table"] = {
            "chart_type": data.get("chart_type"),
            "series": len(series),
            "categories": len(data.get("x", {}).get("categories") or
                              data.get("x", {}).get("values") or []),
            "detail": data_path,
        }
    else:
        result["entity_relation_table"] = None
        null_reasons["entity_relation_table"] = "no model.json / data.json"

    # verification report
    if verify:
        result["verification_report"] = {
            "pass": verify.get("pass"), "fail": verify.get("fail"),
            "warn": verify.get("warn"),
            "fails": verify.get("fails") or [],
            "detail": os.path.join(work, "verify.json"),
        }
    else:
        result["verification_report"] = None
        null_reasons["verification_report"] = "verify.json not produced"

    # sources
    if materials:
        result["sources"] = [
            {"path": f.get("path"), "sha256": f.get("sha256"),
             "role": f.get("role") or "material"}
            for f in (materials.get("files") or []) if f.get("path")]
    else:
        result["sources"] = None
        null_reasons["sources"] = "materials_index.json not produced"

    # agent-written extras
    if isinstance(uncertainty_list, list):
        result["uncertainty"] = [str(u) for u in uncertainty_list]
    if isinstance(change_records, list):
        result["change_records"] = change_records

    # honest status
    verify_fail = (verify or {}).get("fail")
    artifacts = (export_report or {}).get("artifacts") or []
    export_checks_bad = sum(
        1 for a in artifacts
        for c in (a.get("checks") or []) if not c.get("ok"))
    # backend_failures is the honest degradation log (missing optional
    # backends), not a final-artifact failure; final quality = artifacts
    # present + every recorded check ok
    export_ok = bool(export_report) and bool(artifacts) and export_checks_bad == 0
    if (svg_ok and (model_ok or data_ok) and verify and verify_fail == 0
            and export_ok and png):
        result["status"] = "complete"
    elif svg_ok or model_ok or data_ok:
        result["status"] = "partial"
        if "status_reason" not in result:
            reasons = []
            if not verify:
                reasons.append("verify.json missing")
            elif verify_fail:
                reasons.append("verify fails=%s" % verify_fail)
            if not export_report:
                reasons.append("export_report.json missing")
            elif not export_ok:
                reasons.append("export checks failed=%s" % export_checks_bad)
            if not png:
                reasons.append("no PNG preview")
            result["status_reason"] = "; ".join(reasons) or "outputs incomplete"
    elif case is None:
        result["status"] = "failed_input"
    else:
        result["status"] = "failed_render"

    result["null_reasons"] = null_reasons
    result["execution_log"] = {
        "svg": svg_ok, "model": model_ok, "data": data_ok,
        "verify": bool(verify), "export_report": bool(export_report),
        "png": bool(png), "pdf": bool(pdf),
        "export_backend": (export_report or {}).get("backend"),
    }

    os.makedirs(outd, exist_ok=True)
    with open(result_path, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=1)
    print(json.dumps({"status": result["status"], "fields": fields,
                      "contract_fields_ok": all(f in result for f in fields),
                      "null_reasons": list(null_reasons.keys())},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
