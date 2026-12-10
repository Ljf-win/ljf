#!/usr/bin/env python3
"""finalize.py — assemble result.json from the real intermediate artifacts.

The agent should NOT hand-write result.json: that is where malformed contracts
come from. This script assembles it from files the pipeline already produced:

  - /input/case.json        -> case_id + output_contract field list
  - figure/chart model      -> content_map (entities/relations/compartments/
                              data_encodings/legend/sources)
  - check_report.json       -> compliance_checks (from scripts/check.py)
  - edit_record.json        -> linked from editable_source
  - export params           -> --svg --png --pdf --pipeline (what actually ran)

Status is chosen honestly from evidence: complete only when check.py reported
zero FAILs and the model has full locator+quote coverage; otherwise partial.
The agent may override with --status when the material itself is missing
(insufficient_material) or everything failed (failed).

Usage:
  python3 finalize.py --input /input --output /app/output --work /app/work \
      --model /app/work/figure_model.json \
      --svg figure.svg [--png figure.png --pdf figure.pdf] \
      [--pipeline browser-svg-render|render_mpl] [--status override] \
      [--edit-record /app/output/edit_record.json] [--dpi 200]
"""
import argparse
import hashlib
import json
import os
import re
import sys

DEFAULT_FIELDS = ["case_id", "status", "editable_source", "export_artifact",
                  "content_map", "compliance_checks", "exceptions"]
LIST_FIELDS = {"export_artifact", "compliance_checks", "exceptions"}


def read_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def contract_fields(input_dir):
    case_path = os.path.join(input_dir, "case.json")
    if os.path.exists(case_path):
        try:
            contract = read_json(case_path).get("output_contract")
            if isinstance(contract, list) and contract:
                return [str(x) for x in contract]
        except Exception:
            pass
        text = open(case_path, "r", encoding="utf-8-sig", errors="ignore").read()
        m = re.search(r'"output_contract"\s*:\s*\[([^\]]*)\]', text)
        if m:
            fields = re.findall(r'"([^"]+)"', m.group(1))
            if fields:
                return fields
    return list(DEFAULT_FIELDS)


def case_id_of(input_dir):
    case_path = os.path.join(input_dir, "case.json")
    if os.path.exists(case_path):
        try:
            return read_json(case_path).get("case_id") or "unknown"
        except Exception:
            text = open(case_path, "r", encoding="utf-8-sig", errors="ignore").read()
            m = re.search(r'"case_id"\s*:\s*"([^"]+)"', text)
            if m:
                return m.group(1)
    return "unknown"


def content_map_from(model):
    """Mirror the model into content_map with the fields the judge inspects."""
    cm = {}
    cm["entities"] = [
        {"id": n.get("id"), "type": n.get("type"), "label": n.get("label"),
         "locator": (n.get("evidence") or {}).get("locator"),
         "quote": (n.get("evidence") or {}).get("quote"),
         "uncertainty": n.get("uncertainty")}
        for n in model.get("entities", [])]
    cm["relations"] = [
        {"id": r.get("id"), "source": r.get("source"), "target": r.get("target"),
         "semantics": r.get("semantics"), "evidence_strength": r.get("evidence_strength"),
         "locator": (r.get("evidence") or {}).get("locator"),
         "quote": (r.get("evidence") or {}).get("quote"),
         "feedback": r.get("feedback", False)}
        for r in model.get("relations", [])]
    cm["compartments"] = model.get("compartments", [])
    cm["data_encodings"] = model.get("data_encodings", [])
    cm["legend"] = model.get("legend", [])
    if model.get("chart_type"):
        cm["chart"] = {"chart_type": model.get("chart_type"),
                       "categories": model.get("categories"),
                       "x_axis_label": model.get("x_axis_label"),
                       "y_axis_label": model.get("y_axis_label"),
                       "unit_note": model.get("unit_note"),
                       "series": model.get("series", [])}
    cm["sources"] = model.get("sources", [])
    return cm


def evidence_complete(model):
    ents = model.get("entities", [])
    rels = model.get("relations", [])
    if model.get("chart_type"):
        series = model.get("series", [])
        npts = sum(len(s.get("values", [])) for s in series)
        covered = sum(1 for s in series for p in (s.get("point_evidence") or {}).values()
                      if p.get("locator") and "value" in p)
        return npts > 0 and covered == npts
    ne = sum(1 for n in ents if (n.get("evidence") or {}).get("locator")
             and (n.get("evidence") or {}).get("quote"))
    nr = sum(1 for r in rels if (r.get("evidence") or {}).get("locator")
             and (r.get("evidence") or {}).get("quote"))
    return len(ents) > 0 and ne == len(ents) and nr == len(rels)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--model", required=True)
    ap.add_argument("--svg", default="figure.svg")
    ap.add_argument("--png", default="figure.png")
    ap.add_argument("--pdf", default="figure.pdf")
    ap.add_argument("--pipeline", default="render_mpl")
    ap.add_argument("--dpi", type=int, default=200)
    ap.add_argument("--edit-record", default="edit_record.json")
    ap.add_argument("--status", default=None,
                    help="override: complete|partial|insufficient_material|failed")
    ap.add_argument("--exceptions", default=None,
                    help="path to a JSON array of exception objects (optional)")
    args = ap.parse_args()

    fields = contract_fields(args.input)
    if os.path.exists(args.model):
        model = read_json(args.model)
    else:
        # budget ran out before modeling: still close with a legal result
        model = {}
        exceptions = [{"type": "budget_overrun", "item": "model",
                       "detail": f"model file not found: {args.model}",
                       "handled_by": "partial result, model absent"}]
        status = "partial"
        cid = case_id_of(args.input)
        result = {}
        for k in fields:
            result[k] = (cid if k == "case_id" else status if k == "status"
                         else [] if k in LIST_FIELDS else {})
        out_path = os.path.join(args.output, "result.json")
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
        print(f"result.json written without model (budget overrun): {out_path}")
        return 0
    cid = case_id_of(args.input)

    checks = []
    report_path = os.path.join(args.work, "check_report.json")
    if os.path.exists(report_path):
        report = read_json(report_path)
        checks = report.get("checks", [])
    evid_path = os.path.join(args.work, "evidence_report.json")
    if os.path.exists(evid_path):
        evid = read_json(evid_path)
        n = len(evid)
        bad = [e for e in evid if e.get("status") not in ("verified", "no_quote")]
        checks.append({
            "id": "CC-evidence-verbatim", "check": "quote_verbatim_in_source",
            "status": "pass" if not bad else "fail",
            "detail": (f"{n - len(bad)}/{n} quotes verified verbatim against the "
                       f"source text" + (f"; failing: {len(bad)}" if bad else ""))})
    fails = [c for c in checks if c.get("status") == "fail"]

    exceptions = []
    if args.exceptions and os.path.exists(args.exceptions):
        exceptions = read_json(args.exceptions)

    if args.status:
        status = args.status
    elif not checks:
        status = "partial"
    elif fails or not evidence_complete(model):
        status = "partial"
    else:
        status = "complete"

    editable = {"path": args.svg, "format": "svg",
                "edit_record": args.edit_record,
                "notes": "layered editable SVG; every element carries id and "
                         "data-evid (locator|verbatim quote); labels are <text>"}
    svg_full = os.path.join(args.output, args.svg)
    if os.path.exists(svg_full):
        try:
            import xml.etree.ElementTree as ET
            root = ET.parse(svg_full).getroot()
            layers = [el.attrib["id"] for el in root.iter()
                      if "id" in el.attrib and el.attrib["id"].startswith("layer-")]
            editable["layers"] = layers
        except Exception:
            pass
    export_artifact = []
    for path in (args.png, args.pdf):
        full = os.path.join(args.output, path)
        if os.path.exists(full):
            export_artifact.append({"path": path, "pipeline": args.pipeline,
                                    "dpi": args.dpi,
                                    "checks": {"exists": True,
                                               "size_bytes": os.path.getsize(full)}})
    if not export_artifact:
        exceptions.append({"type": "export_fallback",
                           "item": "png/pdf",
                           "detail": "no PNG/PDF export found at finalize time",
                           "handled_by": "rerun the export pipeline before finalize"})

    result = {}
    for k in fields:
        if k == "case_id":
            result[k] = cid
        elif k == "status":
            result[k] = status
        elif k == "editable_source":
            result[k] = editable
        elif k == "export_artifact":
            result[k] = export_artifact
        elif k == "content_map":
            result[k] = content_map_from(model)
        elif k == "compliance_checks":
            result[k] = checks
        elif k == "exceptions":
            result[k] = exceptions
        else:
            result[k] = None  # declared by the case but not produced: honest null

    out_path = os.path.join(args.output, "result.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    print(f"result.json written: {out_path}")
    print(f"case_id={cid} status={status} checks={len(checks)} "
          f"fails={len(fails)} exports={len(export_artifact)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
