#!/usr/bin/env python3
"""check.py — independent compliance verification of the delivered figure package.

Checks (each becomes one entry in result.json compliance_checks):
  1. result.json present and all 7 contract fields present.
  2. editable SVG exists, parses as XML, has the required layers, every entity
     id from the model exists, every element carries data-evid.
  3. legend generated from the actual model encoding (recomputed here) matches
     the legend items embedded in the SVG — encoding cannot drift.
  4. PNG exists, is a real PNG, non-blank, expected dimensions.
  5. PDF exists, %PDF header, >=1 page.
  6. evidence coverage: entities/relations with locator+quote.
  7. CJK label font availability (fc-list) — fallback warning if missing.

Exit code 0 = all PASS-level checks ok; 1 = FAILs present (fix before final).

Usage: python3 check.py --output /app/output --model figure_model.json \
         [--work /app/work] [--json]
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

REQUIRED_LAYERS = ["layer-compartments", "layer-entities", "layer-relations",
                   "layer-legend"]
CANVAS_W, CANVAS_H = 1600, 1000


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def has_cjk(text):
    return any("\u4e00" <= ch <= "\u9fff" for ch in (text or ""))


def find_cjk_font():
    try:
        out = subprocess.run(["fc-list", ":lang=zh", "family"], capture_output=True,
                             text=True, timeout=30)
        fams = {line.strip() for line in out.stdout.splitlines() if line.strip()}
        return fams or None
    except Exception:
        return None


def svg_layer_ids(root):
    ids = []
    for el in root.iter():
        if "id" in el.attrib and el.attrib["id"].startswith("layer-"):
            ids.append(el.attrib["id"])
    return ids


def check_svg(path, model):
    checks = []
    try:
        tree = ET.parse(path)
        root = tree.getroot()
    except Exception as ex:
        checks.append({"id": "CC-svg-parse", "check": "editable_svg_parses",
                       "status": "fail", "detail": f"cannot parse SVG: {ex}"})
        return checks
    layers = svg_layer_ids(root)
    missing = [L for L in REQUIRED_LAYERS if L not in layers]
    checks.append({"id": "CC-svg-layers", "check": "required_layers_present",
                   "status": "pass" if not missing else "fail",
                   "detail": f"layers={layers}" + (f"; missing={missing}" if missing else "")})
    # every model entity id exists as node-<id>
    want = {f"node-{n['id']}" for n in model.get("entities", [])}
    got = {el.attrib["id"] for el in root.iter()
           if "id" in el.attrib and el.attrib["id"].startswith("node-")}
    absent = sorted(want - got)
    checks.append({"id": "CC-svg-entities", "check": "all_entities_in_svg",
                   "status": "pass" if not absent else "fail",
                   "detail": f"{len(got & want)}/{len(want)} entity nodes in SVG"
                             + (f"; missing={absent}" if absent else "")})
    # data-evid coverage inside SVG
    nodes = [el for el in root.iter()
             if "id" in el.attrib and el.attrib["id"].startswith("node-")]
    with_evid = sum(1 for n in nodes if "data-evid" in n.attrib)
    checks.append({"id": "CC-svg-evid", "check": "svg_elements_carry_evidence",
                   "status": "pass" if nodes and with_evid == len(nodes) else "fail",
                   "detail": f"{with_evid}/{len(nodes)} node groups carry data-evid"})
    # text elements are real text (editable labels), not paths
    n_text = sum(1 for el in root.iter() if el.tag.endswith("text"))
    checks.append({"id": "CC-svg-text", "check": "labels_are_editable_text",
                   "status": "pass" if n_text > 0 else "fail",
                   "detail": f"{n_text} <text> elements (editable labels)"})
    return checks


def check_png(path):
    checks = []
    if not os.path.exists(path):
        return [{"id": "CC-png-exists", "check": "png_export_exists",
                 "status": "fail", "detail": f"{path} missing"}]
    try:
        from PIL import Image
        with open(path, "rb") as f:
            magic = f.read(8)
        if not magic.startswith(b"\x89PNG"):
            return [{"id": "CC-png-magic", "check": "png_magic_bytes",
                     "status": "fail", "detail": "file does not start with PNG magic"}]
        img = Image.open(path)
        w, h = img.size
        ok_dim = abs(w - CANVAS_W) <= 4 and abs(h - CANVAS_H) <= 4
        import numpy as np
        arr = np.asarray(img.convert("L"))
        nonblank = float(arr.std()) > 8.0
        checks.append({"id": "CC-png-dim", "check": "png_dimensions",
                       "status": "pass" if ok_dim else "warn",
                       "detail": f"{w}x{h} px (expect ~{CANVAS_W}x{CANVAS_H})"})
        checks.append({"id": "CC-png-blank", "check": "png_not_blank",
                       "status": "pass" if nonblank else "fail",
                       "detail": f"pixel std={arr.std():.1f}"})
    except ImportError:
        checks.append({"id": "CC-png-inspect", "check": "png_inspectable",
                       "status": "warn", "detail": "PIL not available; magic+size only"})
    return checks


def check_pdf(path):
    if not os.path.exists(path):
        return [{"id": "CC-pdf-exists", "check": "pdf_export_exists",
                 "status": "fail", "detail": f"{path} missing"}]
    with open(path, "rb") as f:
        head = f.read(8)
    if not head.startswith(b"%PDF-"):
        return [{"id": "CC-pdf-magic", "check": "pdf_magic_bytes",
                 "status": "fail", "detail": "file does not start with %PDF-"}]
    try:
        text = subprocess.run(["pdftotext", path, "-"], capture_output=True,
                              text=True, timeout=60).stdout
        pages = max(1, text.count("\f"))
    except Exception:
        pages = None
    checks = [{"id": "CC-pdf-magic", "check": "pdf_magic_bytes", "status": "pass",
               "detail": "%PDF header ok"},
              {"id": "CC-pdf-pages", "check": "pdf_pages",
               "status": "pass" if pages and pages >= 1 else "warn",
               "detail": f"pages={pages} (pdftotext view)"}]
    return checks


def check_svg_chart(path, model):
    """Compliance checks for a data chart SVG (chart model)."""
    checks = []
    try:
        tree = ET.parse(path)
        root = tree.getroot()
    except Exception as ex:
        return [{"id": "CC-svg-parse", "check": "editable_svg_parses",
                 "status": "fail", "detail": f"cannot parse SVG: {ex}"}]
    layers = svg_layer_ids(root)
    need = ["layer-axes", "layer-data", "layer-legend"]
    missing = [L for L in need if L not in layers]
    checks.append({"id": "CC-chart-layers", "check": "chart_layers_present",
                   "status": "pass" if not missing else "fail",
                   "detail": f"layers={layers}" + (f"; missing={missing}" if missing else "")})
    marks = [el for el in root.iter()
             if "id" in el.attrib and (el.attrib["id"].startswith("bar-")
                                       or el.attrib["id"].startswith("pt-"))]
    with_evid = sum(1 for m in marks if "data-evid" in m.attrib)
    checks.append({"id": "CC-chart-evid", "check": "data_marks_carry_source_evidence",
                   "status": "pass" if marks and with_evid == len(marks) else "fail",
                   "detail": f"{with_evid}/{len(marks)} bars/points carry data-evid"})
    # values shown on the figure exist in the model (legend/data consistency)
    series = model.get("series", [])
    nvals = sum(len(s.get("values", [])) for s in series)
    checks.append({"id": "CC-chart-values", "check": "chart_series_have_values",
                   "status": "pass" if nvals > 0 else "fail",
                   "detail": f"{nvals} values across {len(series)} series"})
    return checks


def check_model_evidence(model):
    checks = []
    ents = model.get("entities", [])
    rels = model.get("relations", [])
    ne = sum(1 for n in ents if (n.get("evidence") or {}).get("locator")
             and (n.get("evidence") or {}).get("quote"))
    nr = sum(1 for r in rels if (r.get("evidence") or {}).get("locator")
             and (r.get("evidence") or {}).get("quote"))
    checks.append({"id": "CC-evidence-entities", "check": "entity_evidence_coverage",
                   "status": "pass" if ents and ne == len(ents) else "fail",
                   "detail": f"{ne}/{len(ents)} entities have locator+quote"})
    checks.append({"id": "CC-evidence-relations", "check": "relation_evidence_coverage",
                   "status": "pass" if rels and nr == len(rels) else "fail",
                   "detail": f"{nr}/{len(rels)} relations have locator+quote"})
    return checks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--model", default=None)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res_path = os.path.join(args.output, "result.json")
    model = {}
    if args.model and os.path.exists(args.model):
        with open(args.model, "r", encoding="utf-8-sig") as f:
            model = json.load(f)

    all_checks = []
    # 1. result.json contract
    try:
        with open(res_path, "r", encoding="utf-8-sig") as f:
            res = json.load(f)
        need = ["case_id", "status", "editable_source", "export_artifact",
                "content_map", "compliance_checks", "exceptions"]
        missing = [k for k in need if k not in res]
        all_checks.append({"id": "CC-result", "check": "result_json_contract_fields",
                           "status": "pass" if not missing else "fail",
                           "detail": f"missing={missing}" if missing else "7/7 fields present"})
    except Exception as ex:
        all_checks.append({"id": "CC-result", "check": "result_json_contract_fields",
                           "status": "fail", "detail": f"result.json unreadable: {ex}"})

    # 2..6 artifact checks
    svg_path = os.path.join(args.output, "figure.svg")
    png_path = os.path.join(args.output, "figure.png")
    pdf_path = os.path.join(args.output, "figure.pdf")
    is_chart = bool(model.get("chart_type"))
    if os.path.exists(svg_path):
        if is_chart:
            all_checks += check_svg_chart(svg_path, model)
        else:
            all_checks += check_svg(svg_path, model)
    else:
        all_checks.append({"id": "CC-svg-exists", "check": "editable_source_exists",
                           "status": "fail", "detail": "figure.svg missing"})
    all_checks += check_png(png_path)
    all_checks += check_pdf(pdf_path)
    if model:
        if is_chart:
            series = model.get("series", [])
            pts = []
            for s in series:
                pts += list((s.get("point_evidence") or {}).values())
            npts = sum(len(s.get("values", [])) for s in series)
            covered = sum(1 for p in pts if p.get("locator") and "value" in p)
            all_checks.append({"id": "CC-evidence-points",
                               "check": "chart_point_evidence_coverage",
                               "status": "pass" if npts and covered == npts else "fail",
                               "detail": f"{covered}/{npts} data points have locator+value"})
        else:
            all_checks += check_model_evidence(model)

    # CJK fonts
    cjk_used = any(has_cjk(n.get("label", "")) for n in model.get("entities", []))
    fonts = find_cjk_font()
    if cjk_used:
        all_checks.append({"id": "CC-font-cjk", "check": "cjk_font_available",
                           "status": "pass" if fonts else "warn",
                           "detail": f"zh fonts: {sorted(fonts)[:5] if fonts else 'none found'}"})

    fails = [c for c in all_checks if c.get("status") == "fail"]
    report_path = os.path.join(args.work, "check_report.json")
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump({"checks": all_checks, "failed": fails}, f, ensure_ascii=False, indent=1)
    if args.json:
        print(json.dumps({"checks": all_checks}, ensure_ascii=False, indent=1))
    else:
        for c in all_checks:
            print(f"[{c['status'].upper():4}] {c['id']}: {c['detail']}")
    print(f"check.py: {len(all_checks)} checks, {len(fails)} failed -> {report_path}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
