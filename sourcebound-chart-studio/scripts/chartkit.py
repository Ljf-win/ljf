#!/usr/bin/env python3
"""Source-bound scientific chart builder and verifier.

Public entry points: init, build, verify, lookup, edit-svg.
Python >=3.10. init/edit-svg/structural checks use only the standard library;
build additionally needs matplotlib and numpy. No network access is used.
"""
from __future__ import annotations

import argparse
import copy
import csv
import datetime as _dt
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

VERSION = "1.2.3"
SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")
MISSING = {"", "na", "n/a", "nan", "null", "none", "-", "—"}


class ChartError(Exception):
    pass


def now():
    return _dt.datetime.now(_dt.timezone.utc).isoformat()


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def dump(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")
    os.replace(tmp, path)


def load(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def rel_or_abs(path, base):
    try:
        return str(Path(path).resolve().relative_to(Path(base).resolve()))
    except (ValueError, OSError):
        return str(path)


def finite_number(value, where):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ChartError(f"{where}: expected a JSON number, got {value!r}")
    if not math.isfinite(value):
        raise ChartError(f"{where}: non-finite values cannot be plotted")
    return float(value)


def find_case_file(input_dir):
    root = Path(input_dir)
    direct = root / "case.json"
    if direct.is_file():
        return direct
    matches = sorted(root.rglob("case.json"))
    if matches:
        return matches[0]
    raise ChartError(f"No case.json found under {root}")


def contract_and_case(case):
    if not isinstance(case, dict):
        raise ChartError("case.json must contain a JSON object")
    case_id = case.get("case_id", case.get("id"))
    if case_id is None or case_id == "":
        raise ChartError("case.json has no non-empty case_id (or id)")
    contract = case.get("output_contract", {})
    if contract is None:
        contract = {}
    if not isinstance(contract, dict):
        # Preserve unusual contracts rather than silently replacing them.
        contract = {"_original_output_contract": contract}
    return case_id, contract


def blank_value(value):
    if isinstance(value, dict):
        return {k: blank_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return []
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return None
    return None


def instantiate_contract(contract):
    """Retain contract keys and, for JSON Schema objects, instantiate properties."""
    out = {}
    if "properties" in contract and isinstance(contract["properties"], dict):
        required = set(contract.get("required", []))
        for key, schema in contract["properties"].items():
            if "default" in schema:
                out[key] = copy.deepcopy(schema["default"])
            elif "const" in schema:
                out[key] = copy.deepcopy(schema["const"])
            elif isinstance(schema, dict) and "properties" in schema:
                out[key] = instantiate_contract(schema)
            else:
                typ = schema.get("type") if isinstance(schema, dict) else None
                out[key] = [] if typ == "array" else ({} if typ == "object" else None)
            if key not in required and out[key] is None:
                # Optional unknown fields remain present and explicit.
                out[key] = None
        for key, value in contract.items():
            if key not in {"properties", "required", "type", "$schema", "$id", "title", "description", "additionalProperties"}:
                out.setdefault(key, copy.deepcopy(value))
        return out
    for key, value in contract.items():
        if key in {"editable_source", "editable_sources", "source_files", "artifacts", "exports", "sources", "change_records", "changes", "uncertainties", "errors", "evidence"}:
            out[key] = []
        else:
            out[key] = blank_value(value)
    return out


def initial_result(case_id, contract):
    result = instantiate_contract(contract)
    result["case_id"] = case_id
    # Additive keys are intentional; original keys are never renamed or removed.
    result.setdefault("status", "partial")
    if not result.get("status"):
        result["status"] = "partial"
    result.setdefault("artifacts", [])
    result.setdefault("sources", [])
    result.setdefault("evidence", [])
    result.setdefault("uncertainty", [])
    result.setdefault("uncertainties", [])
    result.setdefault("change_records", [])
    result.setdefault("errors", [])
    result.setdefault("degradations", [])
    result.setdefault("pending_human", [])
    result.setdefault("runtime", {"skill": "sourcebound-chart-studio", "skill_version": VERSION})
    result["runtime"].update({"phase": "initialized", "updated_at": now(), "python": sys.version.split()[0]})
    result.setdefault("limitations", ["Initialized before extraction; no chart has been validated yet."])
    return result


def flatten_errors(errors):
    out=[]
    for e in errors or []:
        if isinstance(e,str): out.append(e)
        elif isinstance(e,dict):
            out.append(": ".join(str(e.get(k)) for k in ("stage","type","message","error","path") if e.get(k)) or json.dumps(e,ensure_ascii=False))
        else: out.append(str(e))
    return out


def merge_result(output, case_id, contract, **updates):
    path = Path(output) / "result.json"
    if path.is_file():
        try:
            old = load(path)
        except Exception:
            old = initial_result(case_id, contract)
    else:
        old = initial_result(case_id, contract)
    # Reassert required original fields without discarding useful runtime additions.
    for k, v in initial_result(case_id, contract).items():
        old.setdefault(k, v)
    if "errors" in updates: updates["errors"]=flatten_errors(updates["errors"])
    old.update(updates)
    old["case_id"] = case_id
    old.setdefault("runtime", {})["updated_at"] = now()
    dump(path, old)
    return old


def populate_contract_artifacts(result, contract, output, stem="figure"):
    """Populate recognizable original contract fields with actual existing artifacts.

    Additive generic fields never replace the original contract. Types are inferred
    from JSON Schema or from an original example value; unknown fields are untouched.
    """
    if not isinstance(contract,dict): return result
    output=Path(output)
    def artifact(name,role):
        p=output/name
        if not p.is_file(): return None
        return {"path":name,"role":role,"bytes":p.stat().st_size,"sha256":sha256(p)}
    editable=artifact(f"{stem}.svg","editable vector source")
    editable_items=[]
    if stem!="figure":
        original_editable=artifact("figure.svg","original generated editable vector source")
        if original_editable: editable_items.append(original_editable)
    if editable: editable_items.append(editable)
    exports=[x for x in [artifact(f"{stem}.png","rendered PNG export"),artifact(f"{stem}.pdf","vector PDF export"),artifact(f"{stem}_pdf_preview.png","rendered PDF-page preview")] if x]
    mapping=artifact("mapping.json","bidirectional source mapping")
    changes=artifact("change_log.json","source and modification record")
    def schema_for(key):
        if isinstance(contract.get("properties"),dict):
            return contract["properties"].get(key,{})
        return {}
    def put(key,items,primary=None):
        if key not in contract and key not in contract.get("properties",{}): return
        if not items: return
        items=[x for x in items if x]
        if not items: return
        schema=schema_for(key);typ=schema.get("type");original=contract.get(key)
        if typ=="array" or isinstance(original,list):
            item_schema=schema.get("items",{}) if isinstance(schema,dict) else {}
            use_objects=item_schema.get("type")=="object" or (isinstance(original,list) and original and isinstance(original[0],dict))
            result[key]=items if use_objects else [x["path"] for x in items]
        elif typ=="object" or isinstance(original,dict):
            chosen=primary or items[0]
            if isinstance(schema.get("properties"),dict):
                obj=instantiate_contract(schema)
                for prop in obj:
                    if prop in chosen: obj[prop]=chosen[prop]
                    elif prop in {"file","file_path","filename"}: obj[prop]=chosen["path"]
                result[key]=obj
            else:
                result[key]=chosen
        else:
            chosen=primary or items[0]
            result[key]=chosen["path"]
    contract_keys=set(contract)|set(contract.get("properties",{}))
    for key in sorted(contract_keys):
        norm=key.lower()
        if norm in {"editable_source","editable_sources","editable_source_file","editable_source_files","main_editable_source"} and editable_items:
            put(key,editable_items,editable)
        elif norm in {"export","exports","exported_file","exported_files","export_files","target_exports"} and exports:
            primary=next((x for x in exports if x["path"].endswith(".pdf")),exports[0])
            put(key,exports,primary)
        elif norm in {"source_mapping","data_mapping","field_mapping","mapping_file","source_map","source_mapping_file"} and mapping:
            put(key,[mapping],mapping)
        elif norm in {"change_record","modification_record","change_log"} and changes:
            put(key,[changes],changes)
        # Plural change_records/modification_records retain the actual structured records
        # produced by build/finalize-edit; do not replace them with a log-file path.
    return result


def read_task(input_dir):
    root = Path(input_dir)
    candidates = [root / "task.md"] + sorted(root.rglob("task.md"))
    for p in candidates:
        if p.is_file():
            return p.read_text(encoding="utf-8-sig", errors="replace")
    return ""


def resource_candidates(input_dir, work):
    return [Path("/app/environment/resources.yaml"), Path("/input/environment/resources.yaml"),
            Path(input_dir) / "environment/resources.yaml", Path(work) / "environment/resources.yaml",
            Path("environment/resources.yaml")]


def environment_report(input_dir, work):
    tools = {}
    for name in ["pdftotext", "pdftoppm", "pdfinfo", "fc-list", "rsvg-convert", "inkscape", "libreoffice", "soffice", "tesseract"]:
        exe = shutil.which(name)
        tools[name] = {"available": bool(exe), "path": exe}
    modules = {}
    for name in ["matplotlib", "numpy", "openpyxl", "fontTools", "PIL", "cairosvg"]:
        try:
            module = __import__(name)
            modules[name] = {"available": True, "version": str(getattr(module, "__version__", "unknown"))}
        except Exception as exc:
            modules[name] = {"available": False, "error": type(exc).__name__}
    try:
        fonts = font_environment()
    except Exception as exc:
        fonts = {"available": False, "error": type(exc).__name__, "message": str(exc)}
    resources = None
    for p in resource_candidates(input_dir, work):
        if p.is_file():
            resources = {"path": str(p), "text": p.read_text(encoding="utf-8-sig", errors="replace")[:60000]}
            break
    return {"checked_at": now(), "tools": tools, "python_modules": modules,
            "fonts": fonts, "resources_yaml": resources, "matplotlib_backend": "Agg (build)",
            "note": "Availability is observed locally; no claim is made about unobserved tools."}


def font_environment():
    """Report which declared families exist and which actually cover common CJK glyphs."""
    from matplotlib import font_manager
    from matplotlib.ft2font import FT2Font
    declared = default_style()["font_family"]
    available = {f.name for f in font_manager.fontManager.ttflist}
    present, missing = [], []
    for fam in declared:
        if fam in {"sans-serif", "serif", "monospace"}:
            continue
        (present if fam in available else missing).append(fam)
    probe = "合成组别任意单位对照处理基因蛋白表达误差"
    cjk_capable, covered_probe, uncovered_probe = [], [], []
    for fam in present:
        try:
            path = font_manager.findfont(font_manager.FontProperties(family=fam), fallback_to_default=False)
            font = FT2Font(path)
        except Exception:
            continue
        covered = [ch for ch in probe if font.get_char_index(ord(ch)) != 0]
        if covered == list(probe):
            cjk_capable.append(fam)
        elif covered:
            covered_probe.append({"family": fam, "covered": covered})
        if not covered:
            uncovered_probe.append(fam)
    return {"declared_families_present": present, "declared_families_missing": missing,
            "cjk_capable_families": cjk_capable, "partial_cjk_coverage": covered_probe,
            "probe_characters": probe, "note": "Presence is an environment fact; rendered-glyph inspection of the final figure remains mandatory."}


def cmd_init(args):
    input_dir, output, work = Path(args.input), Path(args.output), Path(args.work)
    output.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    try:
        case_path = find_case_file(input_dir)
        case = load(case_path)
        case_id, contract = contract_and_case(case)
    except Exception as exc:
        result={"case_id":"unknown","status":"input_error","artifacts":[],"sources":[],"evidence":[],
                "uncertainties":[],"uncertainty":[],"change_records":[],"pending_human":["Provide a readable case.json with case_id and the task materials."],
                "errors":[{"stage":"init","type":type(exc).__name__,"message":str(exc)}],"degradations":[],
                "limitations":["No scientific extraction or rendering was attempted."],
                "runtime":{"skill":"sourcebound-chart-studio","skill_version":VERSION,"phase":"input_error","updated_at":now()}}
        dump(output/"result.json",result)
        print(json.dumps({"status":"input_error","error":str(exc),"result":str(output/"result.json")},ensure_ascii=False))
        return 0
    dump(work / "output_contract.snapshot.json", contract)
    dump(work / "case.snapshot.json", case)
    inventory, errors = [], []
    for p in sorted(input_dir.rglob("*")):
        if not p.is_file() or p.is_symlink():
            continue
        try:
            size = p.stat().st_size
            item = {"path": str(p), "relative_path": str(p.relative_to(input_dir)),
                    "bytes": size, "sha256": sha256(p), "suffix": p.suffix.lower()}
            if size > 20 * 1024 * 1024:
                item["note"] = "Large file: inspect selectively; do not load indiscriminately."
            inventory.append(item)
        except Exception as exc:
            errors.append(f"cannot stat {p}: {type(exc).__name__}: {exc}")
    task = read_task(input_dir)
    (work / "task.snapshot.md").write_text(task, encoding="utf-8")
    env = environment_report(input_dir, work)
    dump(work / "input_inventory.json", {"case_id": case_id, "case_file": str(case_path), "files": inventory, "errors": errors})
    dump(work / "environment.json", env)
    dump(work / "extraction.template.json", extraction_template(case_id))
    result = initial_result(case_id, contract)
    result["sources"] = [{"source_id": f"SRC_{i+1:03d}", "path": x["path"], "sha256": x["sha256"], "bytes": x["bytes"]} for i, x in enumerate(inventory)]
    result["errors"] = errors
    result["runtime"]["phase"] = "inventory_complete"
    result["runtime"]["input_inventory"] = str(work / "input_inventory.json")
    result["runtime"]["environment_report"] = str(work / "environment.json")
    result["runtime"]["resources_yaml_found"] = bool(env["resources_yaml"])
    result["pending_human"] = ["Extract actual source cells and task constraints; replace the template only with source-supported values."]
    dump(output / "result.json", result)
    print(json.dumps({"status": "partial", "case_id": case_id, "input_files": len(inventory),
                      "output_contract_keys": sorted(contract), "template": str(work / "extraction.template.json"),
                      "resources_yaml_found": bool(env["resources_yaml"])}, ensure_ascii=False))


def extraction_template(case_id):
    return {
        "example_status": "TEMPLATE ONLY — replace all synthetic values with actual source evidence; not an official case.",
        "schema_version": "1.0", "case_id": case_id,
        "sources": [{"source_id": "S1", "path": "/input/REPLACE_WITH_ACTUAL_FILE", "kind": "table", "sha256": "COMPUTE_ACTUAL_SHA256"}],
        "tables": [{"table_id": "T1", "source_id": "S1", "locator": "ACTUAL sheet/table",
                    "columns": [{"name": "group", "source_column": "A", "label": "Group", "unit": "unitless"},
                                {"name": "value", "source_column": "B", "label": "Value", "unit": "ACTUAL_UNIT"}],
                    "rows": [{"row_id": "R1", "source_row": "1", "cells": {
                        "group": {"raw": "ACTUAL_CATEGORY", "value": "ACTUAL_CATEGORY", "unit": "unitless", "status": "present"},
                        "value": {"raw": "ACTUAL_RAW_LITERAL", "value": None, "unit": "ACTUAL_UNIT", "status": "missing"}}}]}],
        "requirements": {"title": None, "caption": None, "width_in": 7.0, "height_in": 4.5,
                         "dpi": 300, "formats": ["svg", "png", "pdf"], "language": "source"},
        "panels": [{"panel_id": "P1", "kind": "bar", "x": {"label": "Group", "unit": "unitless", "scale": "band"},
                    "y": {"label": "Value (ACTUAL_UNIT)", "unit": "ACTUAL_UNIT", "scale": "linear"},
                    "series": [{"series_id": "SER1", "label": "ACTUAL_SERIES", "table_id": "T1", "row_ids": ["R1"],
                                "x_field": "group", "y_field": "value", "error": None}]}],
        "annotations": [], "uncertainties": [], "style": {"preset": "journal_color"}
    }


def default_style():
    return {
        "font_family": ["Arial", "Helvetica", "Noto Sans CJK SC", "Noto Sans CJK JP", "Source Han Sans SC", "WenQuanYi Zen Hei", "DejaVu Sans", "sans-serif"],
        "font_size": 8.0, "title_size": 9.0, "line_width": 1.2, "axis_width": 0.75,
        "error_width": 0.75, "error_cap": 3.0, "marker_size": 4.5,
        "colors": ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#56B4E9", "#E69F00", "#666666", "#000000"],
        "markers": ["o", "s", "^", "D", "v", "P", "X", "<"],
        "dashes": ["solid", "dashed", "dotted", "dashdot"],
        "hatches": ["", "//", "\\\\", "..", "xx", "--", "++", "oo"],
        "grid": False, "legend": True, "legend_location": "best", "background": "#FFFFFF",
        "transparent": False, "spines_top_right": False, "value_labels": False,
        "constrained_layout": True, "cmap": "viridis", "panel_label_size": 10.0
    }


def visible_spec_text(spec):
    values=[]
    req=spec.get("requirements",{})
    values += [req.get("title")]
    for panel in spec.get("panels",[]):
        values += [panel.get("title"),panel.get("panel_label"),panel.get("value_label")]
        for axis in ["x","y"]:
            a=panel.get(axis,{})
            values += [a.get("label")]
            if a.get("scale") in {"band","categorical"}: values += [str(x) for x in a.get("domain",[])]
        for ser in panel.get("series",[]):
            values += [ser.get("label"),ser.get("colorbar_label")]
    values += [a.get("text") for a in spec.get("annotations",[])]
    return sorted({str(v) for v in values if v})


def audit_font_coverage(spec, style):
    """Check visible Unicode code points against actually discoverable font files."""
    from matplotlib import font_manager
    from matplotlib.ft2font import FT2Font
    families=style.get("font_family",default_style()["font_family"])
    fonts=[];missing_fonts=[];errors=[];warnings=[]
    for family in families:
        if family in {"sans-serif","serif","monospace"}: continue
        try:
            path=font_manager.findfont(font_manager.FontProperties(family=family),fallback_to_default=False)
            if path not in [f["path"] for f in fonts]:
                fonts.append({"family":family,"path":path,"font":FT2Font(path)})
        except Exception:
            missing_fonts.append(family)
    # Missing fallback candidates are environment facts, not failures by themselves;
    # uncovered visible characters and actual renderer warnings are failures.
    chars=sorted({ch for text in visible_spec_text(spec) for ch in text if not ch.isspace()})
    uncovered=[];coverage={}
    for ch in chars:
        matched=[]
        for f in fonts:
            try:
                if f["font"].get_char_index(ord(ch))!=0: matched.append(f["family"])
            except Exception:
                pass
        if matched: coverage[ch]=matched
        else: uncovered.append(ch)
    if not fonts:
        errors.append("No concrete font file could be resolved; glyph coverage is unknown")
    if uncovered:
        errors.append("No declared font contains visible character(s): "+" ".join(f"U+{ord(c):04X} {c}" for c in uncovered))
    return {"status":"pass" if not errors else "fail","errors":errors,"warnings":warnings,
            "fonts":[{"family":f["family"],"path":f["path"]} for f in fonts],
            "missing_font_families":missing_fonts,"visible_text":visible_spec_text(spec),
            "uncovered_characters":[{"character":c,"codepoint":f"U+{ord(c):04X}"} for c in uncovered],
            "covered_codepoint_count":len(coverage),"note":"Coverage reduces tofu risk; final rendered-image inspection remains mandatory."}


def validate_spec(spec):
    errors, warnings = [], []
    if not isinstance(spec, dict):
        raise ChartError("Spec must be a JSON object")
    for key in ["case_id", "sources", "tables", "panels"]:
        if key not in spec:
            errors.append(f"Missing top-level field: {key}")
    if errors:
        raise ChartError("; ".join(errors))
    sources = {s.get("source_id"): s for s in spec.get("sources", []) if isinstance(s, dict)}
    tables = {t.get("table_id"): t for t in spec.get("tables", []) if isinstance(t, dict)}
    if len(sources) != len(spec.get("sources", [])) or None in sources:
        errors.append("sources must have unique non-empty source_id values")
    if len(tables) != len(spec.get("tables", [])) or None in tables:
        errors.append("tables must have unique non-empty table_id values")
    for sid, src in sources.items():
        if not ID_RE.match(str(sid)):
            errors.append(f"Invalid source_id: {sid}")
        if src.get("kind") != "synthetic" and not src.get("path"):
            errors.append(f"{sid}: actual sources require path")
        if src.get("kind") != "synthetic" and not str(src.get("path","")).startswith("synthetic:") and not src.get("sha256"):
            errors.append(f"{sid}: actual sources require sha256 (the immutable source version)")
    all_series = []
    for ti, table in enumerate(spec.get("tables", [])):
        tid = table.get("table_id", f"table[{ti}]")
        if table.get("source_id") not in sources:
            errors.append(f"{tid}: unknown source_id {table.get('source_id')}")
        columns = table.get("columns", [])
        cnames = [c.get("name") for c in columns]
        if len(cnames) != len(set(cnames)) or any(not c for c in cnames):
            errors.append(f"{tid}: column names must be present and unique")
        cunits={c.get("name"):c.get("unit") for c in columns}
        for cname,unit in cunits.items():
            if not unit or unit=="REVIEW_REQUIRED": errors.append(f"{tid}/{cname}: unit is REVIEW_REQUIRED; resolve it from actual evidence before build")
        rows = table.get("rows", [])
        rids = [r.get("row_id") for r in rows]
        if len(rids) != len(set(rids)) or any(not r for r in rids):
            errors.append(f"{tid}: row_id values must be present and unique")
        for row in rows:
            cells = row.get("cells", {})
            for cname in cnames:
                cell = cells.get(cname)
                if not isinstance(cell, dict):
                    errors.append(f"{tid}/{row.get('row_id')}/{cname}: missing cell record")
                    continue
                if cell.get("unit") != cunits.get(cname):
                    errors.append(f"{tid}/{row.get('row_id')}/{cname}: cell unit differs from reviewed column unit")
                status = cell.get("status", "present")
                if status not in {"present", "missing", "not_applicable"}:
                    errors.append(f"{tid}/{row.get('row_id')}/{cname}: invalid status {status}")
                if status == "present":
                    if cell.get("value") is None:
                        errors.append(f"{tid}/{row.get('row_id')}/{cname}: present cell needs non-null value")
                    if "raw" not in cell:
                        errors.append(f"{tid}/{row.get('row_id')}/{cname}: present cell needs raw literal")
                elif cell.get("value") is not None:
                    errors.append(f"{tid}/{row.get('row_id')}/{cname}: missing cell must have value:null")
    if not spec.get("panels"):
        errors.append("At least one panel is required")
    panel_ids=[p.get("panel_id",f"P{i+1}") for i,p in enumerate(spec.get("panels",[]))]
    if any(not pid for pid in panel_ids) or len(panel_ids)!=len(set(panel_ids)):
        errors.append("panel_id values must be present and unique")
    panel_id_set=set(panel_ids)
    for pi, panel in enumerate(spec.get("panels", [])):
        pid = panel.get("panel_id", f"P{pi+1}")
        kind = panel.get("kind")
        if kind not in {"bar", "line", "scatter", "heatmap", "band", "box", "violin", "histogram"}:
            errors.append(f"{pid}: unsupported kind {kind}")
        if kind in {"heatmap", "box", "violin", "histogram"}:
            # Their specialized field checks are performed during model building.
            pass
        for axis in ["x", "y"]:
            a = panel.get(axis, {})
            if axis == "y" and not a.get("label") and kind not in {"heatmap", "histogram"}:
                warnings.append(f"{pid}: y-axis label is empty")
            unit=a.get("unit")
            if unit and unit!="unitless":
                label=str(a.get("label",""))
                unit_label=str(a.get("unit_label",""))
                if unit not in label and unit_label not in label:
                    errors.append(f"{pid}: {axis}-axis unit {unit!r} must appear literally in its label (or via unit_label)")
            if not a.get("source_locators"):
                warnings.append(f"{pid}: add {axis}.source_locators for the axis label/unit/scale evidence")
            if a.get("scale") == "log" and a.get("domain") and min(a["domain"]) <= 0:
                errors.append(f"{pid}: log {axis} domain must be positive")
        series = panel.get("series", [])
        labels=[s.get("label") for s in series]
        if len(labels)!=len(set(labels)):
            errors.append(f"{pid}: series labels must be unique to prevent legend/series mismatch")
        if kind=="band":
            for ser in series:
                if not ser.get("interval",{}).get("kind"):
                    warnings.append(f"{pid}/{ser.get('series_id')}: declare interval.kind and interval.meaning_source for the band")
        for si, ser in enumerate(series):
            sid = ser.get("series_id", f"{pid}_S{si+1}")
            all_series.append((pid, sid, ser))
            table = tables.get(ser.get("table_id"))
            if table is None:
                errors.append(f"{pid}/{sid}: unknown table_id")
                continue
            colnames = {c.get("name") for c in table.get("columns", [])}
            for field_key in ["x_field", "y_field", "value_field", "low_field", "high_field"]:
                field = ser.get(field_key)
                if field and field not in colnames:
                    errors.append(f"{pid}/{sid}: {field_key}={field} is absent from source table")
            rowmap = {r.get("row_id"): r for r in table.get("rows", [])}
            for rid in ser.get("row_ids", []):
                if rid not in rowmap:
                    errors.append(f"{pid}/{sid}: unknown row_id {rid}")
            err = ser.get("error")
            if err:
                if not err.get("kind") or err.get("kind") == "unknown":
                    warnings.append(f"{pid}/{sid}: error-bar meaning is unknown; disclose in caption/uncertainty")
                fields = [err.get("field"), err.get("low_field"), err.get("high_field")]
                if not any(fields):
                    errors.append(f"{pid}/{sid}: error definition has no source field")
                for f in fields:
                    if f and f not in colnames:
                        errors.append(f"{pid}/{sid}: error field {f} absent")
                if panel.get("y", {}).get("scale") == "log" and not (err.get("low_field") and err.get("high_field")):
                    errors.append(f"{pid}/{sid}: a log-scale y axis accepts only explicit low/high error endpoints; symmetric additive errors are ambiguous on a log scale")
    seen = set()
    for pid, sid, _ in all_series:
        if (pid, sid) in seen:
            errors.append(f"Duplicate series_id within panel: {pid}/{sid}")
        seen.add((pid, sid))
    annotation_ids=[]
    for ai,ann in enumerate(spec.get("annotations", []),1):
        aid=ann.get("annotation_id",f"A{ai}");annotation_ids.append(aid)
        if not ann.get("source_locators"):
            warnings.append(f"Annotation {aid} has no source_locators; explain its basis")
        if ann.get("panel_id",panel_ids[0] if panel_ids else None) not in panel_id_set:
            errors.append(f"Annotation {aid}: unknown panel_id {ann.get('panel_id')}")
        kind=ann.get("type","text")
        if kind not in {"text","significance"}:
            errors.append(f"Annotation {aid}: unsupported type {kind}")
        if not ann.get("text"):
            errors.append(f"Annotation {aid}: visible text is required")
        if kind=="significance":
            missing=[k for k in ["x1","x2","y"] if k not in ann]
            if missing: errors.append(f"Annotation {aid}: missing significance geometry {missing}")
            else:
                try:
                    x1,x2,y=float(ann["x1"]),float(ann["x2"]),float(ann["y"])
                    if not all(math.isfinite(v) for v in [x1,x2,y]) or x1==x2:
                        errors.append(f"Annotation {aid}: significance geometry must be finite with x1 != x2")
                except Exception:
                    errors.append(f"Annotation {aid}: significance geometry must be numeric")
    if len(annotation_ids)!=len(set(annotation_ids)):
        errors.append("annotation_id values must be unique")
    if errors:
        raise ChartError("Spec validation failed:\n- " + "\n- ".join(errors))
    return warnings


def cell_key(table_id, row_id, field):
    return f"{table_id}|{row_id}|{field}"


def cell_for(spec, table_id, row_id, field):
    table = next(t for t in spec["tables"] if t["table_id"] == table_id)
    row = next(r for r in table["rows"] if r["row_id"] == row_id)
    return table, row, row["cells"][field]


def locator(spec, table, row, field):
    col = next((c for c in table["columns"] if c["name"] == field), {})
    return {"source_id": table["source_id"],
            "locator": f"{table.get('locator', table['table_id'])}; row {row.get('source_row', row['row_id'])}, column {col.get('source_column', field)} ({field})",
            "quote": str(row["cells"][field].get("raw", ""))}


def make_mapping(spec, table, row, field, mark_id, series_id, channel, mapping_id=None):
    cell = row["cells"][field]
    if cell.get("status", "present") != "present":
        raise ChartError(f"Cannot map missing cell {cell_key(table['table_id'], row['row_id'], field)}; omit that mark and record an exclusion")
    mid = mapping_id or "MAP_" + hashlib.sha1(f"{mark_id}|{channel}|{field}".encode()).hexdigest()[:12]
    return {"mapping_id": mid, "table_id": table["table_id"], "row_id": row["row_id"], "field": field,
            "raw": cell.get("raw"), "value": cell.get("value"), "unit": cell.get("unit"),
            "series_id": series_id, "mark_id": mark_id, "channel": channel,
            "source_locators": [locator(spec, table, row, field)]}


def get_numeric_cell(spec, table_id, row_id, field, where):
    _, _, cell = cell_for(spec, table_id, row_id, field)
    if cell.get("status") != "present":
        raise ChartError(f"{where}: {cell_key(table_id,row_id,field)} is {cell.get('status')}; do not convert it to zero")
    return finite_number(cell.get("value"), where)


def mark_record(marks, mappings, mark_id, mark_type, panel_id, series_id, row, mapping):
    marks.append({"mark_id": mark_id, "svg_id": f"mark-{mark_id}", "mark_type": mark_type,
                  "panel_id": panel_id, "series_id": series_id, "row_id": row["row_id"],
                  "table_id": mapping[0]["table_id"] if mapping else None})
    mappings.extend(mapping)


def build_model(spec):
    """Generate marks, mappings and both indexes solely from frozen cells."""
    marks, mappings, legends, exclusions = [], [], [], []
    for panel in spec["panels"]:
        pid, kind = panel["panel_id"], panel["kind"]
        for ser in panel.get("series", []):
            sid, tid = ser["series_id"], ser["table_id"]
            table = next(t for t in spec["tables"] if t["table_id"] == tid)
            rowmap = {r["row_id"]: r for r in table["rows"]}
            legends.append({"legend_id": f"LEG_{pid}_{sid}", "svg_id": f"legend-{pid}-{sid}",
                            "panel_id": pid, "series_id": sid, "label": ser.get("label", sid),
                            "source_locators": ser.get("source_locators", [])})
            for ri, rid in enumerate(ser.get("row_ids", [])):
                row = rowmap[rid]
                mid = f"{pid}_{sid}_{rid}"
                maps = []
                fields = {"x": ser.get("x_field"), "y": ser.get("y_field"), "color": ser.get("value_field")}
                if kind == "heatmap":
                    fields = {"x": ser.get("x_field"), "y": ser.get("y_field"), "color": ser.get("value_field")}
                elif kind == "band":
                    fields = {"x": ser.get("x_field"), "y": ser.get("y_field")}
                for channel, field in fields.items():
                    if field:
                        maps.append(make_mapping(spec, table, row, field, mid, sid, channel))
                if kind == "band":
                    for channel, key in [("error_low","low_field"),("error_high","high_field")]:
                        if ser.get(key):
                            maps.append(make_mapping(spec,table,row,ser[key],mid,sid,channel))
                err = ser.get("error")
                if err:
                    if err.get("field"):
                        maps.append(make_mapping(spec, table, row, err["field"], mid, sid, "error"))
                    for channel, key in [("error_low", "low_field"), ("error_high", "high_field")]:
                        if err.get(key):
                            maps.append(make_mapping(spec, table, row, err[key], mid, sid, channel))
                if kind in {"box", "violin"}:
                    # Raw replicates are aggregated by matplotlib for display only.
                    maps = [make_mapping(spec, table, row, ser["y_field"], mid, sid, "y")]
                    if ser.get("x_field"):
                        maps.insert(0, make_mapping(spec, table, row, ser["x_field"], mid, sid, "x"))
                if kind == "histogram":
                    maps = [make_mapping(spec, table, row, ser["y_field"], mid, sid, "y")]
                mark_record(marks, mappings, mid, kind, pid, sid, row, maps)
            plotted = set(ser.get("row_ids", []))
            for row in table["rows"]:
                if row["row_id"] not in plotted:
                    exclusions.append({"table_id": tid, "row_id": row["row_id"], "series_id": sid,
                                       "reason": "Row not assigned to this series; verify that this is intentional."})
    cell_to_marks, mark_to_cells = {}, {}
    for m in mappings:
        cell_to_marks.setdefault(cell_key(m["table_id"], m["row_id"], m["field"]), []).append(m["mapping_id"])
        mark_to_cells.setdefault(m["mark_id"], []).append(m["mapping_id"])
    cell_to_marks = {k: sorted(v) for k, v in sorted(cell_to_marks.items())}
    mark_to_cells = {k: sorted(v) for k, v in sorted(mark_to_cells.items())}
    return {"marks": marks, "mappings": mappings, "legend_entries": legends,
            "cell_to_marks": cell_to_marks, "mark_to_cells": mark_to_cells,
            "uncertainties": spec.get("uncertainties", []), "exclusions": exclusions}


def col_letter(index):
    out = ""
    n = int(index)
    while n:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


def parse_raw_typed(raw):
    text = str(raw).strip()
    if text.lower() in MISSING:
        return None, "missing"
    try:
        numeric_pattern=r"^[-+]?(?:\d[\d,]*(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?$"
        value = float(text.replace(",", "")) if re.match(numeric_pattern, text) else text
        if isinstance(value, float) and not math.isfinite(value):
            return None, "missing"
        return value, "present"
    except ValueError:
        return text, "present"


def read_csv_source(path, sheet=None):
    encodings = ["utf-8-sig", "utf-8", "gb18030"]
    last = None
    for enc in encodings:
        try:
            with open(path, "r", encoding=enc, newline="") as f:
                rows = list(csv.reader(f))
            return rows, enc
        except (UnicodeDecodeError, csv.Error) as exc:
            last = exc
    raise ChartError(f"Cannot decode CSV {path}: {last}")


def safe_field_names(header):
    names=[];used=set()
    for i,value in enumerate(header,1):
        base=re.sub(r"[^A-Za-z0-9_]+","_",str(value or "").strip()).strip("_").lower() or f"column_{i}"
        if base[0].isdigit(): base="c_"+base
        name=base;n=2
        while name in used:
            name=f"{base}_{n}";n+=1
        used.add(name);names.append(name)
    return names


def cmd_check_pdf_quote(args):
    """Verify transcribed literals against actual extracted PDF page text."""
    pdf = Path(args.pdf)
    if not pdf.is_file():
        raise ChartError(f"PDF not found: {pdf}")
    quotes = args.quote or []
    if not quotes:
        raise ChartError("Provide at least one --quote")
    exe = shutil.which("pdftotext")
    if not exe:
        raise ChartError("pdftotext unavailable; PDF literal evidence cannot be checked mechanically")
    pages = [args.page] if args.page else None
    texts = {}
    try:
        if pages:
            for page in pages:
                cmd = [exe, "-f", str(page), "-l", str(page)]
                if args.layout: cmd.append("-layout")
                cmd += [str(pdf), "-"]
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
                if proc.returncode: raise ChartError(f"pdftotext page {page} failed: {proc.stderr.strip()[:500]}")
                texts[page] = proc.stdout
        else:
            cmd = [exe]
            if args.layout: cmd.append("-layout")
            cmd += [str(pdf), "-"]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if proc.returncode: raise ChartError(f"pdftotext failed: {proc.stderr.strip()[:500]}")
            texts[None] = proc.stdout
    except subprocess.TimeoutExpired:
        raise ChartError("pdftotext timed out")
    norm = lambda s: " ".join(s.split())
    results = []
    for literal in quotes:
        entry = {"quote": literal, "normalized": norm(literal), "matched": False, "pages": [], "context": None}
        for page, raw in texts.items():
            needle = norm(literal)
            hay = norm(raw)
            idx = hay.find(needle)
            if idx >= 0:
                entry["matched"] = True
                entry["pages"].append(page)
                if entry["context"] is None:
                    lo = max(0, idx - 40); hi = min(len(hay), idx + len(needle) + 60)
                    entry["context"] = hay[lo:hi]
        if not entry["matched"] and len(quotes) == 1 and pages is None:
            # A multi-line literal can be broken by page boundaries even after normalization.
            entry["note"] = "literal not found in extracted text; check the transcription against the rendered page"
        results.append(entry)
    evidence = {"status": "pass" if all(r["matched"] for r in results) else "fail",
                "pdf": str(pdf), "pdf_sha256": sha256(pdf), "page_selection": pages or "all",
                "layout_mode": bool(args.layout), "quotes": results,
                "checked_at": now(), "note": "Extracted-text evidence only; rendered-page inspection remains mandatory."}
    if args.output: dump(args.output, evidence)
    print(json.dumps({"status": evidence["status"], "quotes": len(results),
                      "matched": sum(1 for r in results if r["matched"])}, ensure_ascii=False))
    return 0 if evidence["status"] == "pass" else 2


def cmd_freeze_table(args):
    """Mechanically freeze actual delimited/XLSX cells; units remain review-required."""
    source=Path(args.source)
    if not source.is_file(): raise ChartError(f"Actual table source not found: {source}")
    unit_map={}
    for item in args.unit or []:
        if "=" not in item: raise ChartError("--unit must be FIELD=UNIT")
        field,unit=item.split("=",1);unit_map[field]=unit
    ext=source.suffix.lower();records=[];encoding=None
    if ext in {".csv",".tsv",".txt"}:
        if ext==".csv": rows,encoding=read_csv_source(source);delimiter=","
        else:
            with open(source,"r",encoding="utf-8-sig",newline="") as f:
                sample=f.read(4096);f.seek(0);delimiter="\t" if ext==".tsv" or sample.count("\t")>sample.count(",") else ","
                rows=list(csv.reader(f,delimiter=delimiter));encoding="utf-8-sig"
        if not rows: raise ChartError("Table has no header")
        header=rows[0];data=rows[1:]
        locator="header row 1; source_row counts data records excluding the header"
        sheet=None
    elif ext==".xlsx":
        import openpyxl
        wb=openpyxl.load_workbook(source,data_only=True,read_only=True)
        sheet=args.sheet or (wb.sheetnames[0] if len(wb.sheetnames)==1 else None)
        if not sheet: raise ChartError("Multi-sheet XLSX requires --sheet")
        ws=wb[sheet]
        matrix=list(ws.iter_rows(min_row=args.header_row,values_only=True))
        if not matrix: raise ChartError("XLSX sheet is empty")
        header=["" if v is None else str(v) for v in matrix[0]]
        data=matrix[1:];locator=f"sheet {sheet!r}; physical worksheet rows starting at {args.header_row+1}"
        wb.close()
    else:
        raise ChartError("freeze-table supports actual CSV/TSV/TXT/XLSX only; PDF/image values require evidence-guided transcription")
    if len(data)>args.max_rows: raise ChartError(f"{len(data)} rows exceed --max-rows {args.max_rows}; select/filter explicitly rather than truncating")
    names=safe_field_names(header)
    unknown_units=[f for f in unit_map if f not in names]
    if unknown_units: raise ChartError(f"--unit references unknown normalized fields: {unknown_units}; available={names}")
    columns=[{"name":names[i],"source_column":col_letter(i+1),"label":str(header[i] or names[i]),"unit":unit_map.get(names[i],"REVIEW_REQUIRED")} for i in range(len(names))]
    for ri,row in enumerate(data,1):
        cells={}
        for ci,name in enumerate(names):
            raw="" if ci>=len(row) or row[ci] is None else str(row[ci])
            value,status=parse_raw_typed(raw)
            cells[name]={"raw":raw,"value":value,"unit":unit_map.get(name,"REVIEW_REQUIRED"),"status":status}
        source_row=str(args.header_row+ri) if ext==".xlsx" else str(ri)
        records.append({"row_id":f"R{ri}","source_row":source_row,"cells":cells})
    table={"table_id":args.table_id,"source_id":args.source_id,"locator":locator,
           "columns":columns,"rows":records,"read_source":True,
           "provenance_note":"Mechanical cell freeze. REVIEW_REQUIRED units and all chart semantics must be resolved from actual task/source evidence before build."}
    if sheet: table["sheet"]=sheet
    src={"source_id":args.source_id,"path":str(source.resolve()),"kind":"table","sha256":sha256(source),
         "version":"sha256:"+sha256(source),"encoding_observed":encoding}
    if args.spec and Path(args.spec).is_file():
        spec=load(args.spec)
    else:
        case_id="unknown"
        if Path("/input/case.json").is_file(): case_id=contract_and_case(load("/input/case.json"))[0]
        spec={"schema_version":"1.0","case_id":case_id,"sources":[],"tables":[],"requirements":{"width_in":7.0,"height_in":4.5,"dpi":300,"formats":["svg","png","pdf"]},"panels":[],"annotations":[],"uncertainties":[],"style":{"preset":"journal_color"}}
    if any(s.get("source_id")==args.source_id for s in spec["sources"]) or any(t.get("table_id")==args.table_id for t in spec["tables"]):
        raise ChartError("source_id/table_id already exists in the spec; choose new IDs or explicitly review a replacement")
    spec["sources"].append(src);spec["tables"].append(table)
    unresolved_units=[c["name"] for c in columns if c["unit"]=="REVIEW_REQUIRED"]
    if unresolved_units:
        spec.setdefault("uncertainties",[]).append({"id":f"U_{args.table_id}_UNITS","issue":"Frozen table units require source/task review","impact":unresolved_units,"status":"open"})
    dump(args.output,spec)
    print(json.dumps({"status":"partial","output":args.output,"source_sha256":src["sha256"],"columns":len(columns),"rows":len(records),
                      "unresolved_units":unresolved_units,
                      "next":"Resolve every REVIEW_REQUIRED unit, remove the unit uncertainty when resolved, and define panels from actual task evidence."},ensure_ascii=False))
    return 0


def audit_sources(spec):
    checks, errors, warnings = [], [], []
    for table in spec.get("tables", []):
        src = next((s for s in spec["sources"] if s["source_id"] == table.get("source_id")), None)
        if not src:
            errors.append(f"{table.get('table_id')}: source not declared")
            continue
        if src.get("kind") == "synthetic" or str(src.get("path", "")).startswith("synthetic:"):
            warnings.append(f"{table.get('table_id')}: synthetic source; interface demonstration only")
            continue
        path = Path(src.get("path", ""))
        if not path.is_file():
            errors.append(f"{src.get('source_id')}: source file missing: {path}")
            continue
        actual_hash = sha256(path)
        if src.get("sha256") and src["sha256"] != actual_hash:
            errors.append(f"{src['source_id']}: SHA-256 differs from frozen record; re-extract rather than overwriting silently")
        ext = path.suffix.lower()
        columns = {c["name"]: c for c in table.get("columns", [])}
        if ext in {".csv", ".tsv", ".txt"} and table.get("read_source", True):
            try:
                if ext == ".csv":
                    rows, encoding = read_csv_source(path)
                    delimiter = ","
                else:
                    encoding = "utf-8-sig"
                    with open(path, "r", encoding=encoding, newline="") as f:
                        sample = f.read(4096); f.seek(0)
                        delimiter = "\t" if ext == ".tsv" or sample.count("\t") > sample.count(",") else ","
                        rows = list(csv.reader(f, delimiter=delimiter))
                header = rows[0] if rows else []
                if len(header) != len(set(header)):
                    warnings.append(f"{path}: duplicate/blank CSV headers; column letters are authoritative")
                for row in table.get("rows", []):
                    # source_row is one-based data record excluding the header.
                    idx = int(row["source_row"])
                    if idx < 1 or idx >= len(rows) + 0:
                        errors.append(f"{table['table_id']}/{row['row_id']}: source_row {idx} outside data records")
                        continue
                    actual_row = rows[idx]
                    for field, cell in row.get("cells", {}).items():
                        col = columns[field].get("source_column")
                        try:
                            ci = 0
                            if isinstance(col, str) and col.isalpha():
                                n = 0
                                for ch in col.upper(): n = n * 26 + ord(ch) - 64
                                ci = n - 1
                            else:
                                ci = header.index(col)
                            raw = actual_row[ci] if ci < len(actual_row) else ""
                        except Exception:
                            errors.append(f"{table['table_id']}/{row['row_id']}/{field}: cannot resolve source column {col}")
                            continue
                        typed, status = parse_raw_typed(raw)
                        expected_raw = str(cell.get("raw", ""))
                        raw_ok = expected_raw == raw or (expected_raw.strip() == raw.strip() and bool(expected_raw.strip()))
                        value_ok = (cell.get("value") == typed)
                        if isinstance(typed, float) and isinstance(cell.get("value"), (int, float)):
                            value_ok = math.isclose(float(cell["value"]), typed, rel_tol=0, abs_tol=1e-12)
                        passed = raw_ok and value_ok and cell.get("status") == status
                        checks.append({"cell": cell_key(table["table_id"], row["row_id"], field), "source": str(path),
                                       "locator": f"data row {idx}, column {col}", "expected_raw": expected_raw,
                                       "actual_raw": raw, "expected_value": cell.get("value"), "actual_value": typed,
                                       "encoding": encoding, "pass": passed})
                        if not passed:
                            errors.append(f"Cell reread mismatch: {checks[-1]['cell']} expected raw={expected_raw!r} value={cell.get('value')!r}; actual raw={raw!r} value={typed!r}")
            except Exception as exc:
                errors.append(f"{table['table_id']}: CSV audit failed: {type(exc).__name__}: {exc}")
        elif ext == ".xlsx" and table.get("read_source", True):
            try:
                import openpyxl
                wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
                sheet = table.get("sheet") or (wb.sheetnames[0] if len(wb.sheetnames) == 1 else None)
                if not sheet:
                    raise ChartError("multi-sheet XLSX requires table.sheet")
                ws = wb[sheet]
                for row in table.get("rows", []):
                    for field, cell in row.get("cells", {}).items():
                        col = columns[field].get("source_column")
                        address = f"{col}{row['source_row']}"
                        actual = ws[address].value
                        actual_raw = "" if actual is None else str(actual)
                        typed, status = parse_raw_typed(actual_raw)
                        value_ok = cell.get("value") == typed
                        if isinstance(typed, float) and isinstance(cell.get("value"), (int, float)):
                            value_ok = math.isclose(float(cell["value"]), typed, rel_tol=0, abs_tol=1e-12)
                        raw_ok = str(cell.get("raw", "")) == actual_raw or (cell.get("value") == actual)
                        passed = value_ok and raw_ok and cell.get("status") == status
                        checks.append({"cell": cell_key(table["table_id"], row["row_id"], field), "source": str(path),
                                       "locator": f"sheet {sheet}, {address}", "expected_raw": cell.get("raw"),
                                       "actual_raw": actual_raw, "expected_value": cell.get("value"), "actual_value": actual, "pass": passed})
                        if not passed:
                            errors.append(f"XLSX reread mismatch {checks[-1]['cell']}: expected {cell.get('raw')!r}/{cell.get('value')!r}, actual {actual_raw!r}/{actual!r}")
                wb.close()
            except Exception as exc:
                errors.append(f"{table['table_id']}: XLSX audit failed: {type(exc).__name__}: {exc}")
        else:
            warnings.append(f"{table['table_id']}: {ext or 'non-tabular'} cells require direct agent review; automatic reread not applicable")
    return {"checked_at": now(), "status": "pass" if not errors else "fail", "checks": checks,
            "errors": errors, "warnings": warnings,
            "scope": "Exact reread is implemented for delimited text and XLSX; PDF/image evidence still requires page/region inspection."}


def set_gid(artist, gid):
    try:
        artist.set_gid(gid)
    except Exception:
        pass


def tag_errorbar(container, panel_id, series_id):
    """Matplotlib containers do not serialize gid; tag their actual child artists."""
    set_gid(container, f"errors-{panel_id}-{series_id}")
    try:
        data_line, caplines, barlinecols = container.lines
    except Exception:
        return
    if data_line is not None:
        set_gid(data_line, f"errors-{panel_id}-{series_id}-data")
    for i, artist in enumerate(caplines or []):
        set_gid(artist, f"errors-{panel_id}-{series_id}-cap{i}")
    for i, artist in enumerate(barlinecols or []):
        set_gid(artist, f"errors-{panel_id}-{series_id}-stem{i}")


def assign_common_gids(fig, axes, spec):
    set_gid(fig, "figure-root")
    for idx, ax in enumerate(axes):
        pid = spec["panels"][idx]["panel_id"] if idx < len(spec["panels"]) else f"P{idx+1}"
        set_gid(ax, f"panel-{pid}")
        for name, spine in ax.spines.items():
            set_gid(spine, f"axes-{pid}-spine-{name}")
        set_gid(ax.xaxis.label, f"axis-{pid}-x-label")
        set_gid(ax.yaxis.label, f"axis-{pid}-y-label")
        set_gid(ax.title, f"title-{pid}")
        for i, tick in enumerate(ax.get_xticklabels()): set_gid(tick, f"axis-{pid}-xtick-{i}")
        for i, tick in enumerate(ax.get_yticklabels()): set_gid(tick, f"axis-{pid}-ytick-{i}")


def panel_values(spec, panel, ser):
    tid = ser["table_id"]
    values = {"x": [], "y": [], "rows": [], "raw": []}
    for rid in ser["row_ids"]:
        _, row, _ = cell_for(spec, tid, rid, ser.get("y_field") or ser.get("value_field"))
        values["rows"].append(row)
        for ch, fk in [("x", "x_field"), ("y", "y_field")]:
            field = ser.get(fk)
            if not field:
                values[ch].append(None); continue
            cell = row["cells"][field]
            if cell.get("status") != "present":
                raise ChartError(f"{panel['panel_id']}/{ser['series_id']}: missing {cell_key(tid,rid,field)} cannot be plotted")
            values[ch].append(cell["value"])
        values["raw"].append({k: v.get("raw") for k, v in row["cells"].items()})
    return values


def error_arrays(spec, panel, ser, vals):
    err = ser.get("error")
    if not err:
        return None
    tid = ser["table_id"]
    rows = vals["rows"]
    ys = [float(v) for v in vals["y"]]
    rep = err.get("representation", "symmetric")
    if err.get("field"):
        ev = [get_numeric_cell(spec, tid, r["row_id"], err["field"], "error") for r in rows]
        if rep == "bounds":
            low, high = ys, ev
        else:
            low = [y - e for y, e in zip(ys, ev)]
            high = [y + e for y, e in zip(ys, ev)]
        return [low, high]
    if err.get("low_field") and err.get("high_field"):
        lo = [get_numeric_cell(spec, tid, r["row_id"], err["low_field"], "error_low") for r in rows]
        hi = [get_numeric_cell(spec, tid, r["row_id"], err["high_field"], "error_high") for r in rows]
        if rep == "magnitudes":
            return [[y - e for y, e in zip(ys, lo)], [y + e for y, e in zip(ys, hi)]]
        return [lo, hi]
    raise ChartError(f"{ser['series_id']}: incomplete error definition")


def check_domains(panel, xs, ys, error=None):
    """Reject silent clipping of source values or supplied uncertainty endpoints."""
    for axis, values in [("x", xs), ("y", ys)]:
        domain=panel.get(axis,{}).get("domain")
        scale=panel.get(axis,{}).get("scale")
        if not domain or scale in {"band","categorical"}: continue
        numeric=[float(v) for v in values if v is not None]
        if numeric and (min(numeric)<min(domain)-1e-12 or max(numeric)>max(domain)+1e-12):
            raise ChartError(f"{panel['panel_id']}: {axis} values [{min(numeric)},{max(numeric)}] exceed declared domain {domain}; fix the domain from task/source rather than clipping")
    if error:
        domain=panel.get("y",{}).get("domain")
        flat=list(error[0])+list(error[1])
        if domain and (min(flat)<min(domain)-1e-12 or max(flat)>max(domain)+1e-12):
            raise ChartError(f"{panel['panel_id']}: error endpoints [{min(flat)},{max(flat)}] exceed declared y domain {domain}; expand explicitly and record the change")
        if panel.get("y",{}).get("scale")=="log" and any(v<=0 for v in flat):
            raise ChartError(f"{panel['panel_id']}: nonpositive error endpoint on log scale")


def audit_layout(fig, axes):
    """Measure actual renderer text extents; flag clipping and x-tick collisions."""
    from matplotlib.text import Text
    # Constrained layout may update axes on its first draw; measure the settled layout.
    fig.canvas.draw();fig.canvas.draw()
    renderer=fig.canvas.get_renderer();frame=fig.bbox
    clipped=[];text_items=[]
    for artist in fig.findobj(match=Text):
        text=artist.get_text()
        if not text or not artist.get_visible(): continue
        outside_view=False
        for ax in axes:
            try:
                if artist in ax.get_xticklabels():
                    x=artist.get_position()[0];outside_view=not (min(ax.get_xlim())<=x<=max(ax.get_xlim()))
                if artist in ax.get_yticklabels():
                    y=artist.get_position()[1];outside_view=not (min(ax.get_ylim())<=y<=max(ax.get_ylim()))
            except Exception:
                pass
        if outside_view: continue
        try:
            box=artist.get_window_extent(renderer=renderer)
            item={"text":text,"bbox_px":[float(box.x0),float(box.y0),float(box.x1),float(box.y1)]}
            text_items.append(item)
            if box.x0 < frame.x0-2 or box.y0 < frame.y0-2 or box.x1 > frame.x1+2 or box.y1 > frame.y1+2:
                clipped.append(item)
        except Exception:
            pass
    collisions=[]
    for ax in axes:
        ticks=[t for t in ax.get_xticklabels() if t.get_visible() and t.get_text() and min(ax.get_xlim())<=t.get_position()[0]<=max(ax.get_xlim())]
        boxes=[]
        for t in ticks:
            try: boxes.append((t.get_text(),t.get_window_extent(renderer=renderer)))
            except Exception: pass
        for i in range(len(boxes)):
            for j in range(i+1,len(boxes)):
                a,b=boxes[i][1],boxes[j][1]
                iw=max(0,min(a.x1,b.x1)-max(a.x0,b.x0));ih=max(0,min(a.y1,b.y1)-max(a.y0,b.y0))
                if iw*ih>4:
                    collisions.append({"first":boxes[i][0],"second":boxes[j][0],"overlap_px2":iw*ih})
    errors=[f"Text extends beyond figure canvas: {x['text'][:80]!r}" for x in clipped]
    warnings=[f"X-tick labels overlap: {x['first']!r} / {x['second']!r}" for x in collisions]
    return {"status":"fail" if errors else "pass","errors":errors,"warnings":warnings,
            "clipped_text":clipped,"xtick_collisions":collisions,"measured_text_count":len(text_items),
            "note":"Geometry-based layout audit; visual inspection also checks data/legend/annotation collisions."}


def draw_chart(spec, model, work):
    import matplotlib
    matplotlib.use("Agg", force=True)
    from matplotlib import pyplot as plt
    from matplotlib import font_manager
    import numpy as np
    style = default_style()
    style.update(spec.get("style", {}))
    # A preset is expanded here, never silently overrides explicit style values.
    preset = style.get("preset")
    if preset == "presentation":
        for k, v in {"font_size": 15.0, "title_size": 17.0, "line_width": 2.0, "axis_width": 1.2,
                     "error_width": 1.2, "error_cap": 5.0, "marker_size": 7.0, "panel_label_size": 18.0}.items():
            if k not in spec.get("style", {}): style[k] = v
    elif preset == "journal_monochrome":
        for k,v in {"colors":["#000000","#555555","#888888","#BBBBBB"],
                    "markers":["o","s","^","D"],"dashes":["solid","dashed","dotted","dashdot"],
                    "hatches":["","//","\\\\",".."],"noncolor_cues":True}.items():
            if k not in spec.get("style",{}): style[k]=v
    plt.rcParams.update({
        "font.family": "sans-serif", "font.sans-serif": style["font_family"],
        "font.size": style["font_size"], "axes.titlesize": style["title_size"],
        "axes.labelsize": style["font_size"], "xtick.labelsize": style["font_size"],
        "ytick.labelsize": style["font_size"], "legend.fontsize": style["font_size"],
        "axes.linewidth": style["axis_width"], "lines.linewidth": style["line_width"],
        "svg.fonttype": "none", "pdf.fonttype": 42, "ps.fonttype": 42,
        "savefig.facecolor": style["background"], "savefig.edgecolor": style["background"],
        "savefig.transparent": bool(style.get("transparent", False)),
        "axes.unicode_minus": False, "figure.dpi": 100,
    })
    # Resolve fonts explicitly and record fallbacks actually present. Matplotlib 3.x performs
    # per-glyph fallback only when font.family is an explicit list of real family names, so the
    # resolved list is passed directly instead of relying on the generic sans-serif indirection.
    available = {f.name for f in font_manager.fontManager.ttflist}
    resolved_fonts = []
    for fam in style["font_family"]:
        if fam in {"sans-serif", "serif", "monospace"} or fam in resolved_fonts:
            continue
        if fam in available: resolved_fonts.append(fam)
    if "DejaVu Sans" in available and "DejaVu Sans" not in resolved_fonts:
        resolved_fonts.append("DejaVu Sans")
    if not resolved_fonts: resolved_fonts = ["DejaVu Sans"]
    plt.rcParams.update({"font.family": resolved_fonts, "font.sans-serif": resolved_fonts})
    font_coverage = audit_font_coverage(spec, style)
    requirements = spec.get("requirements", {})
    width = float(requirements.get("width_in", 7.0)); height = float(requirements.get("height_in", 4.5))
    dpi = int(requirements.get("dpi", 300))
    n = len(spec["panels"])
    layout = requirements.get("layout", {})
    cols = int(layout.get("cols", min(n, 2) if n > 1 else 1))
    rows = int(math.ceil(n / cols))
    fig, axarr = plt.subplots(rows, cols, figsize=(width, height), squeeze=False,
                              constrained_layout=bool(style.get("constrained_layout", True)))
    axes = list(axarr.flat)
    for ax in axes[n:]: ax.set_visible(False)
    if requirements.get("title"):
        suptitle=fig.suptitle(requirements["title"],fontsize=style["title_size"])
        set_gid(suptitle,"figure-title")
    geometry, legend_map = [], []
    for pi, panel in enumerate(spec["panels"]):
        ax = axes[pi]; pid = panel["panel_id"]; kind = panel["kind"]
        xspec, yspec = panel.get("x", {}), panel.get("y", {})
        if xspec.get("scale") == "log": ax.set_xscale("log")
        if yspec.get("scale") == "log": ax.set_yscale("log")
        if xspec.get("domain") and xspec.get("scale") not in {"band", "categorical"}: ax.set_xlim(*xspec["domain"])
        if yspec.get("domain") and yspec.get("scale") not in {"band", "categorical"}: ax.set_ylim(*yspec["domain"])
        # Matplotlib's bar baseline is zero; do not force a nonnegative y-limit,
        # because negative measurements and their error endpoints can be valid.
        ax.set_xlabel(xspec.get("label", "")); ax.set_ylabel(yspec.get("label", ""))
        ax.set_title(panel.get("title", ""))
        if panel.get("panel_label"):
            t = ax.text(-0.12, 1.05, panel["panel_label"], transform=ax.transAxes,
                        fontweight="bold", fontsize=style["panel_label_size"], va="top", ha="left")
            set_gid(t, f"panel-label-{pid}")
        if style.get("grid"):
            ax.grid(True, which="major", alpha=0.25, linewidth=0.5)
            ax.set_axisbelow(True)
        if not style.get("spines_top_right", True):
            ax.spines["top"].set_visible(False); ax.spines["right"].set_visible(False)
        series = panel.get("series", [])
        nser = max(1, len(series)); group_width = 0.8 / nser
        for si, ser in enumerate(series):
            color = ser.get("style", {}).get("color", style["colors"][si % len(style["colors"])])
            marker = ser.get("style", {}).get("marker", style["markers"][si % len(style["markers"])])
            dash = ser.get("style", {}).get("line_dash", style["dashes"][si % len(style["dashes"])])
            hatch = ser.get("style", {}).get("hatch", style["hatches"][si % len(style["hatches"])] if style.get("noncolor_cues", True) else "")
            sid = ser["series_id"]
            if kind in {"box", "violin", "histogram"}:
                vals = panel_values(spec, panel, ser)
                y = [float(v) for v in vals["y"]]
                if kind == "histogram":
                    artists = ax.hist(y, bins=ser.get("bins", 10), color=color, alpha=0.75, label=ser.get("label", sid))
                    for j, patch in enumerate(artists[2]): set_gid(patch, f"mark-{pid}_{sid}_bin{j}")
                else:
                    data = [y]
                    positions = ser.get("positions", [si + 1])
                    if kind == "box":
                        art = ax.boxplot(data, positions=positions, patch_artist=True, widths=0.55,
                                         medianprops={"color": "black"}, flierprops={"marker": marker, "markersize": style["marker_size"]})
                        for j, b in enumerate(art["boxes"]):
                            b.set_facecolor(color); b.set_alpha(0.6); set_gid(b, f"mark-{pid}_{sid}_box{j}")
                    else:
                        art = ax.violinplot(data, positions=positions, widths=0.65, showmedians=True)
                        for j, b in enumerate(art["bodies"]):
                            b.set_facecolor(color); b.set_alpha(0.6); set_gid(b, f"mark-{pid}_{sid}_violin{j}")
                    set_gid(ax.scatter([positions[0]] * len(y), y, s=style["marker_size"] ** 2 / 2,
                                       color=color, alpha=0.35, zorder=2), f"marks-{pid}-{sid}-raw")
                    if ser.get("x_field"):
                        cats=list(dict.fromkeys(str(v) for v in vals["x"] if v is not None))
                        category_label=cats[0] if len(cats)==1 else ser.get("label",sid)
                        ax.set_xticks(positions,[category_label])
                geometry.append({"panel_id": pid, "series_id": sid, "kind": kind, "raw_n": len(y),
                                 "statistical_note": "Box/violin/histogram summaries are computed by Matplotlib from supplied raw observations; no inferential statistic is recomputed."})
                continue
            if kind == "heatmap":
                vals = panel_values(spec, panel, ser)
                # Pivot frozen cells into the declared x/y category order.
                xdom = xspec.get("domain") or list(dict.fromkeys(str(v) for v in vals["x"]))
                ydom = yspec.get("domain") or list(dict.fromkeys(str(v) for v in vals["y"]))
                matrix = np.full((len(ydom), len(xdom)), np.nan)
                seen_cells=set()
                for row, xv, yv in zip(vals["rows"], vals["x"], vals["y"]):
                    pair=(str(yv),str(xv))
                    if pair in seen_cells: raise ChartError(f"{pid}/{sid}: duplicate heatmap coordinate {pair}; do not overwrite one source cell with another")
                    seen_cells.add(pair)
                    value = row["cells"][ser["value_field"]]["value"]
                    matrix[ydom.index(str(yv)), xdom.index(str(xv))] = float(value)
                # Vector quadrilaterals preserve editable heatmap cells; imshow would
                # silently embed a raster image inside the SVG.
                xedges=np.arange(len(xdom)+1)-0.5;yedges=np.arange(len(ydom)+1)-0.5
                im = ax.pcolormesh(xedges,yedges,matrix,cmap=ser.get("cmap",style["cmap"]),shading="flat")
                ax.set_xlim(-0.5,len(xdom)-0.5);ax.set_ylim(-0.5,len(ydom)-0.5)
                ax.set_aspect("auto")
                set_gid(im, f"marks-{pid}-{sid}-heatmap")
                ax.set_xticks(range(len(xdom)), xdom); ax.set_yticks(range(len(ydom)), ydom)
                cbar = fig.colorbar(im, ax=ax)
                cbar.set_label(ser.get("colorbar_label", panel.get("value_label", "Value")))
                set_gid(cbar.ax, f"colorbar-{pid}-{sid}")
                if ser.get("value_labels", True):
                    for yi in range(len(ydom)):
                        for xi in range(len(xdom)):
                            if np.isfinite(matrix[yi, xi]):
                                t = ax.text(xi, yi, f"{matrix[yi,xi]:g}", ha="center", va="center", fontsize=style["font_size"]-0.5)
                                set_gid(t, f"heatmap-label-{pid}-{sid}-{yi}-{xi}")
                missing_pairs=[{"x":xdom[xi],"y":ydom[yi]} for yi in range(len(ydom)) for xi in range(len(xdom)) if not np.isfinite(matrix[yi,xi])]
                geometry.append({"panel_id": pid, "series_id": sid, "kind": kind,
                                 "x_domain": xdom, "y_domain": ydom,
                                 "matrix": [[None if not np.isfinite(v) else float(v) for v in row] for row in matrix],
                                 "missing_pairs":missing_pairs})
                continue
            vals = panel_values(spec, panel, ser)
            xs, ys = vals["x"], [float(v) for v in vals["y"]]
            xcat = xspec.get("scale") in {"band", "categorical"} or any(isinstance(x, str) for x in xs)
            if xcat:
                xdom = xspec.get("domain") or list(dict.fromkeys(str(x) for x in xs))
                base_x = [xdom.index(str(x)) for x in xs]
                ax.set_xticks(range(len(xdom)), xdom)
            else:
                xdom = None; base_x = [float(x) for x in xs]
            check_domains(panel, base_x, ys)
            label = ser.get("label", sid)
            if kind == "bar":
                if xcat and len(base_x)!=len(set(base_x)):
                    raise ChartError(f"{pid}/{sid}: duplicate categories in one bar series would overlap; aggregate only when the task explicitly requests it")
                positions = [x + (si - (nser - 1) / 2) * group_width for x in base_x] if xcat else base_x
                bars = ax.bar(positions, ys, width=group_width if xcat else ser.get("width", 0.8),
                              color=color, edgecolor="black", linewidth=0.45, hatch=hatch,
                              alpha=0.88, label=label, zorder=2)
                err = error_arrays(spec, panel, ser, vals)
                if err: check_domains(panel, base_x, ys, err)
                if err:
                    low, high = err
                    if any(l > y + 1e-12 or h < y - 1e-12 for y,l,h in zip(ys,low,high)):
                        raise ChartError(f"{pid}/{sid}: error bounds do not bracket the central value")
                    if yspec.get("scale") == "log" and any(v <= 0 for v in low+high):
                        raise ChartError(f"{pid}/{sid}: nonpositive error endpoints cannot be shown on a log scale; disclose or request a supported scale")
                    yerr = [[y-l for y, l in zip(ys, low)], [h-y for y, h in zip(ys, high)]]
                    cap = ax.errorbar(positions, ys, yerr=yerr, fmt="none", ecolor=color,
                                      elinewidth=style["error_width"], capsize=style["error_cap"], capthick=style["error_width"], zorder=3)
                    tag_errorbar(cap, pid, sid)
                for j, (bar, row) in enumerate(zip(bars, vals["rows"])):
                    rid = row["row_id"]; mid = f"{pid}_{sid}_{rid}"
                    set_gid(bar, f"mark-{mid}")
                    if style.get("value_labels"):
                        lo,hi=ax.get_ylim();offset=(hi-lo)*0.015
                        upper=err[1][j] if err else ys[j]
                        lower=err[0][j] if err else ys[j]
                        label_y=upper+offset if ys[j]>=0 else lower-offset
                        va="bottom" if ys[j]>=0 else "top"
                        ydomain=yspec.get("domain")
                        if ydomain and not (min(ydomain)<=label_y<=max(ydomain)):
                            # Keep an explicit source/requested domain; place inside the bar
                            # rather than silently expanding or clipping the annotation.
                            label_y=ys[j]-offset if ys[j]>=0 else ys[j]+offset
                            va="top" if ys[j]>=0 else "bottom"
                        t = ax.text(bar.get_x()+bar.get_width()/2, label_y, str(row["cells"][ser["y_field"]].get("raw")),
                                    ha="center", va=va, fontsize=style["font_size"]-0.5)
                        set_gid(t, f"value-label-{mid}")
                    geometry.append({"mark_id": mid, "panel_id": pid, "series_id": sid, "row_id": rid,
                                     "kind": "bar", "x": positions[j], "y": ys[j], "baseline": 0.0,
                                     "error_low": err[0][j] if err else None, "error_high": err[1][j] if err else None})
            elif kind == "scatter":
                coll = ax.scatter(base_x, ys, s=style["marker_size"] ** 2 * 2, marker=marker,
                                  facecolors=color, edgecolors="black", linewidths=0.4, label=label, zorder=3)
                set_gid(coll, f"marks-{pid}-{sid}")
                err = error_arrays(spec, panel, ser, vals)
                if err: check_domains(panel, base_x, ys, err)
                if err:
                    low, high = err
                    yerr = [[y-l for y,l in zip(ys,low)], [h-y for y,h in zip(ys,high)]]
                    cap = ax.errorbar(base_x, ys, yerr=yerr, fmt="none", ecolor=color,
                                      elinewidth=style["error_width"], capsize=style["error_cap"], zorder=2)
                    tag_errorbar(cap, pid, sid)
                for j, row in enumerate(vals["rows"]):
                    geometry.append({"mark_id": f"{pid}_{sid}_{row['row_id']}", "panel_id": pid, "series_id": sid,
                                     "row_id": row["row_id"], "kind": "point", "x": base_x[j], "y": ys[j],
                                     "error_low": err[0][j] if err else None, "error_high": err[1][j] if err else None})
            elif kind in {"line", "band"}:
                order = sorted(range(len(base_x)), key=lambda i: base_x[i])
                px, py = [base_x[i] for i in order], [ys[i] for i in order]
                line, = ax.plot(px, py, marker=marker, markersize=style["marker_size"], color=color,
                                linestyle=dash, label=label, zorder=3)
                set_gid(line, f"line-{pid}-{sid}")
                if kind == "band":
                    lowf, highf = ser.get("low_field"), ser.get("high_field")
                    if not (lowf and highf):
                        raise ChartError(f"{pid}/{sid}: band requires low_field and high_field")
                    lows = [get_numeric_cell(spec, ser["table_id"], r["row_id"], lowf, "band_low") for r in vals["rows"]]
                    highs = [get_numeric_cell(spec, ser["table_id"], r["row_id"], highf, "band_high") for r in vals["rows"]]
                    check_domains(panel,base_x,ys,[lows,highs])
                    poly = ax.fill_between(px, [lows[i] for i in order], [highs[i] for i in order], color=color, alpha=0.18)
                    set_gid(poly, f"band-{pid}-{sid}")
                err = error_arrays(spec, panel, ser, vals)
                if err: check_domains(panel, base_x, ys, err)
                if err:
                    low, high = err
                    cap = ax.errorbar(base_x, ys, yerr=[[y-l for y,l in zip(ys,low)],[h-y for y,h in zip(ys,high)]],
                                      fmt="none", ecolor=color, elinewidth=style["error_width"], capsize=style["error_cap"])
                    tag_errorbar(cap, pid, sid)
                for j, row in enumerate(vals["rows"]):
                    geometry.append({"mark_id": f"{pid}_{sid}_{row['row_id']}", "panel_id": pid, "series_id": sid,
                                     "row_id": row["row_id"], "kind": kind, "x": base_x[j], "y": ys[j],
                                     "error_low": err[0][j] if err else None, "error_high": err[1][j] if err else None})
        tick_labels=[t.get_text() for t in ax.get_xticklabels() if t.get_text()]
        rotation=style.get("x_tick_rotation","auto")
        if rotation=="auto":
            rotation=30 if tick_labels and (max(map(len,tick_labels))>12 or len(tick_labels)>8) else 0
        if rotation:
            for tick in ax.get_xticklabels():
                tick.set_rotation(float(rotation));tick.set_ha("right");tick.set_rotation_mode("anchor")
        handles, labels = ax.get_legend_handles_labels()
        if style.get("legend", True) and any(labels) and kind not in {"heatmap", "histogram"}:
            leg = ax.legend(loc=style.get("legend_location", "best"), frameon=False)
            set_gid(leg, f"legend-{pid}")
            for txt in leg.get_texts():
                for ser in series:
                    if txt.get_text() == ser.get("label", ser["series_id"]):
                        set_gid(txt, f"legend-{pid}-{ser['series_id']}")
                        legend_map.append({"panel_id": pid, "series_id": ser["series_id"], "label": txt.get_text(),
                                           "svg_id": f"legend-{pid}-{ser['series_id']}"})
    # Significance and n annotations are transcribed, never calculated here.
    for ai, ann in enumerate(spec.get("annotations", [])):
        pid = ann.get("panel_id", spec["panels"][0]["panel_id"])
        idx = next((i for i,p in enumerate(spec["panels"]) if p["panel_id"] == pid), 0)
        ax = axes[idx]
        aid = ann.get("annotation_id", f"A{ai+1}")
        if ann.get("type", "text") == "text":
            t = ax.text(float(ann.get("x_axes", 0.5)), float(ann.get("y_axes", 0.95)), ann.get("text", ""),
                        transform=ax.transAxes, ha=ann.get("ha", "center"), va=ann.get("va", "top"),
                        fontsize=ann.get("font_size", style["font_size"]))
            set_gid(t, f"annotation-{aid}")
        elif ann["type"] == "significance":
            x1, x2, y = float(ann["x1"]), float(ann["x2"]), float(ann["y"])
            h = float(ann.get("height", (ax.get_ylim()[1]-ax.get_ylim()[0])*0.025))
            line, = ax.plot([x1,x1,x2,x2], [y,y+h,y+h,y], color="black", linewidth=style["axis_width"], clip_on=False)
            set_gid(line, f"annotation-{aid}-bracket")
            t = ax.text((x1+x2)/2, y+h, ann.get("text", ""), ha="center", va="bottom")
            set_gid(t, f"annotation-{aid}-text")
    assign_common_gids(fig, axes[:n], spec)
    layout_audit=audit_layout(fig,axes[:n])
    # Constrained layout emits a layout engine but no random geometry.
    return fig, axes[:n], {"geometry": geometry, "legend_map": legend_map,
                           "resolved_style": style, "available_font_families": resolved_fonts,
                           "font_coverage": font_coverage,"layout_audit":layout_audit,
                           "matplotlib_version": matplotlib.__version__, "numpy_version": np.__version__}


def save_figure(fig, stem, output, requirements):
    formats = requirements.get("formats", ["svg", "png", "pdf"])
    dpi = int(requirements.get("dpi", 300))
    written = []
    for fmt in formats:
        if fmt not in {"svg", "png", "pdf"}:
            raise ChartError(f"Unsupported export format: {fmt}")
        path = Path(output) / f"{stem}.{fmt}"
        kwargs = {"format": fmt}
        if fmt == "png":
            kwargs["dpi"] = dpi
            kwargs["metadata"] = {"Software": f"sourcebound-chart-studio {VERSION}"}
        elif fmt == "svg":
            kwargs["metadata"] = {"Date": None, "Creator": f"sourcebound-chart-studio {VERSION}"}
        elif fmt == "pdf":
            kwargs["metadata"] = {"CreationDate": None, "Creator": f"sourcebound-chart-studio {VERSION}"}
        # Fixed metadata avoids timestamps; SVG postprocessing normalizes remaining IDs.
        fig.savefig(path, **kwargs)
        if not path.is_file() or path.stat().st_size == 0:
            raise ChartError(f"Renderer produced no usable {fmt}: {path}")
        written.append(path)
    return written


def register_svg_namespaces():
    """Stable conventional prefixes keep re-serialized SVG namespaces recognizable."""
    for pfx, uri in [("", "http://www.w3.org/2000/svg"),
                     ("xlink", "http://www.w3.org/1999/xlink"),
                     ("inkscape", "http://www.inkscape.org/namespaces/inkscape"),
                     ("sodipodi", "http://sodipodi.sourceforge.net/DTD/sodipodi-0.0.dtd"),
                     ("rdf", "http://www.w3.org/1999/02/22-rdf-syntax-ns#"),
                     ("dc", "http://purl.org/dc/elements/1.1/"),
                     ("cc", "http://creativecommons.org/ns#")]:
        ET.register_namespace(pfx, uri)


def add_svg_provenance(svg_path, spec, model, draw_info):
    """Attach stable evidence attributes without altering visible SVG geometry."""
    register_svg_namespaces()
    tree = ET.parse(svg_path)
    root = tree.getroot()
    ns = {"s": SVG_NS}
    by_id = {e.get("id"): e for e in root.iter() if e.get("id")}
    mapping_by_mark = {}
    for m in model["mappings"]: mapping_by_mark.setdefault(m["mark_id"], []).append(m)
    source_by_id = {s["source_id"]: s for s in spec["sources"]}
    attached = []
    for mark in model["marks"]:
        gid = mark["svg_id"]
        el = by_id.get(gid)
        # Collection/box/violin/heatmap groups are attached at the series level below.
        if el is None:
            continue
        el.set("data-mark-id", mark["mark_id"])
        el.set("data-panel-id", mark.get("panel_id", ""))
        el.set("data-series-id", mark.get("series_id", ""))
        el.set("data-row-id", mark.get("row_id", ""))
        el.set("data-table-id", mark.get("table_id", ""))
        maps = mapping_by_mark.get(mark["mark_id"], [])
        el.set("data-mapping-ids", " ".join(m["mapping_id"] for m in maps))
        sources = sorted({loc["source_id"] for m in maps for loc in m["source_locators"]})
        el.set("data-source-ids", " ".join(sources))
        for channel in ["x", "y", "color", "error", "error_low", "error_high"]:
            mm = next((m for m in maps if m["channel"] == channel), None)
            if mm:
                el.set(f"data-{channel}-raw", str(mm["raw"]))
                el.set(f"data-{channel}-value", str(mm["value"]))
                el.set(f"data-{channel}-unit", str(mm.get("unit") or ""))
        attached.append(gid)
    # Record series-level attributes for collection/line/error/band artists.
    # Iterate declared IDs rather than splitting on '-' (IDs may contain hyphens).
    for panel in spec["panels"]:
        pid=panel["panel_id"]
        for ser in panel.get("series",[]):
            sid=ser["series_id"]
            related=[m for m in model["marks"] if m.get("panel_id")==pid and m.get("series_id")==sid]
            related_ids={m["mark_id"] for m in related}
            related_maps=[m for m in model["mappings"] if m["mark_id"] in related_ids]
            if not related: continue
            gids=[f"marks-{pid}-{sid}",f"marks-{pid}-{sid}-raw",f"marks-{pid}-{sid}-heatmap",f"line-{pid}-{sid}",f"band-{pid}-{sid}",
                  f"errors-{pid}-{sid}-data",f"errors-{pid}-{sid}-stem0"]
            gids += [f"errors-{pid}-{sid}-cap{i}" for i in range(2)]
            gids += [f"mark-{pid}_{sid}_box{i}" for i in range(4)]
            gids += [f"mark-{pid}_{sid}_violin{i}" for i in range(4)]
            gids += [gid for gid in by_id if gid.startswith(f"mark-{pid}_{sid}_bin")]
            for gid in gids:
                el=by_id.get(gid)
                if el is None: continue
                el.set("data-series-id",sid);el.set("data-panel-id",pid)
                el.set("data-mark-ids"," ".join(m["mark_id"] for m in related))
                el.set("data-mapping-ids"," ".join(m["mapping_id"] for m in related_maps))
                el.set("data-source-ids"," ".join(sorted({l["source_id"] for m in related_maps for l in m["source_locators"]})))
                attached.append(gid)
    # Remove timestamp metadata text if a backend/version ignored metadata Date=None.
    for metadata in root.findall("s:metadata", ns):
        for date in list(metadata.iter()):
            if date.tag.endswith("}date"):
                date.text = "1970-01-01T00:00:00"
    # Do not rewrite IDs or paths: only evidence attributes and date metadata change.
    tree.write(svg_path, encoding="utf-8", xml_declaration=True)
    return attached


def svg_structure(svg_path):
    path = Path(svg_path)
    errors, warnings = [], []
    try:
        tree = ET.parse(path)
        root = tree.getroot()
    except Exception as exc:
        return {"status": "fail", "errors": [f"SVG parse error: {exc}"], "warnings": []}
    ids = [e.get("id") for e in root.iter() if e.get("id")]
    from collections import Counter
    duplicates = sorted(i for i,n in Counter(ids).items() if n>1)
    if duplicates: errors.append(f"Duplicate SVG IDs: {duplicates[:10]}")
    texts = [e for e in root.iter() if e.tag.endswith("}text")]
    text_values = ["".join(e.itertext()).strip() for e in texts]
    if not texts: warnings.append("No editable SVG text nodes found")
    images = [e for e in root.iter() if e.tag.endswith("}image")]
    if images: warnings.append(f"SVG contains {len(images)} raster image element(s); inspect whether these are preserved source assets")
    scripts = [e for e in root.iter() if e.tag.endswith("}script")]
    if scripts: errors.append("SVG contains script elements")
    external = []
    for e in root.iter():
        for k,v in e.attrib.items():
            if k.endswith("href") and (v.startswith("http:") or v.startswith("https:") or v.startswith("file:")):
                external.append(v)
    if external: errors.append("SVG contains external resource references")
    paths = sum(1 for e in root.iter() if e.tag.endswith("}path"))
    glyphs = sum(1 for e in root.iter() if e.tag.endswith("}use"))
    marks = [{"id": e.get("id"), "mark_id": e.get("data-mark-id"), "row_id": e.get("data-row-id"),
              "mapping_ids": (e.get("data-mapping-ids") or "").split(),
              "x_value": e.get("data-x-value"), "y_value": e.get("data-y-value"),
              "y_raw": e.get("data-y-raw"), "y_unit": e.get("data-y-unit")}
             for e in root.iter() if e.get("data-mark-id") or e.get("data-mapping-ids")]
    return {"status": "pass" if not errors else "fail", "errors": errors, "warnings": warnings,
            "svg_bytes": path.stat().st_size, "svg_sha256": sha256(path), "editable_text_nodes": len(texts),
            "text_sample": [t for t in text_values if t][:80], "path_elements": paths, "use_elements": glyphs,
            "raster_images": len(images), "identified_marks": marks, "duplicate_ids": duplicates,
            "width": root.get("width"), "height": root.get("height"), "viewBox": root.get("viewBox")}


def png_info(path):
    import struct
    data = Path(path).read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ChartError("PNG signature is invalid")
    if len(data) < 33: raise ChartError("PNG is truncated")
    w,h = struct.unpack(">II", data[16:24])
    bit_depth, color_type = data[24], data[25]
    pos, chunks, crc_ok, dpi = 8, [], True, None
    while pos + 12 <= len(data):
        length = struct.unpack(">I", data[pos:pos+4])[0]
        typ = data[pos+4:pos+8]
        end = pos + 12 + length
        if end > len(data): raise ChartError("PNG chunk exceeds file length")
        chunk = data[pos+8:pos+8+length]
        crc = struct.unpack(">I", data[end-4:end])[0]
        import zlib
        if zlib.crc32(typ+chunk) & 0xffffffff != crc: crc_ok = False
        chunks.append(typ.decode("latin1"))
        if typ == b"pHYs" and length == 9:
            ppux, ppuy, unit = struct.unpack(">IIB", chunk)
            if unit == 1: dpi = [ppux*0.0254, ppuy*0.0254]
        pos = end
        if typ == b"IEND": break
    if not crc_ok: raise ChartError("PNG CRC validation failed")
    if "IEND" not in chunks: raise ChartError("PNG lacks IEND")
    return {"width_px": w, "height_px": h, "bit_depth": bit_depth, "png_color_type": color_type,
            "chunks": chunks, "crc_valid": crc_ok, "dpi_from_pHYs": dpi}


def pdf_info(path):
    data = Path(path).read_bytes()
    if not data.startswith(b"%PDF-"): raise ChartError("PDF signature is invalid")
    info = {"header": data[:8].decode("latin1"), "bytes": len(data), "has_eof": b"%%EOF" in data[-2048:],
            "page_markers": len(re.findall(rb"/Type\s*/Page\b", data)),
            "font_descriptors": len(re.findall(rb"/FontDescriptor\b", data)),
            "embedded_font_files": len(re.findall(rb"/FontFile[23]?\b", data)),
            "images": len(re.findall(rb"/Subtype\s*/Image\b", data))}
    boxes = re.findall(rb"/MediaBox\s*\[\s*([\d.+-]+)\s+([\d.+-]+)\s+([\d.+-]+)\s+([\d.+-]+)\s*\]", data)
    info["media_boxes_uncompressed"] = [[float(x) for x in b] for b in boxes]
    if not info["has_eof"]: raise ChartError("PDF EOF marker not found near file end")
    return info


def artifact_checks(spec, output, stem):
    req = spec.get("requirements", {})
    formats = req.get("formats", ["svg","png","pdf"])
    checks, errors, warnings = [], [], []
    for fmt in formats:
        path = Path(output) / f"{stem}.{fmt}"
        item = {"format": fmt, "path": str(path), "exists": path.is_file()}
        if not path.is_file() or path.stat().st_size == 0:
            errors.append(f"Missing or empty export: {path}"); checks.append(item); continue
        try:
            item["bytes"] = path.stat().st_size; item["sha256"] = sha256(path)
            if fmt == "svg":
                item.update(svg_structure(path))
                if item["status"] != "pass": errors.extend(item["errors"])
                warnings.extend(item.get("warnings", []))
                try:
                    wi,hi=svg_physical_size(path)
                    item["physical_size_in"]=[wi,hi]
                    item["expected_size_in"]=[float(req.get("width_in",wi)),float(req.get("height_in",hi))]
                    item["physical_size_match"]=abs(wi-item["expected_size_in"][0])<0.002 and abs(hi-item["expected_size_in"][1])<0.002
                    if not item["physical_size_match"]: errors.append("SVG physical dimensions differ from requirements")
                except Exception as exc:
                    warnings.append(f"SVG physical size could not be checked: {exc}")
                item["editable_source_note"]="Text remains SVG <text>; individual/collection marks carry source attributes. No text-to-path conversion is applied."
            elif fmt == "png":
                item.update(png_info(path))
                ew = int(round(float(req.get("width_in", 7))*int(req.get("dpi",300))))
                eh = int(round(float(req.get("height_in", 4.5))*int(req.get("dpi",300))))
                item["expected_dimensions_px"] = [ew,eh]
                item["dimension_match"] = [item["width_px"],item["height_px"]] == [ew,eh]
                if not item["dimension_match"]:
                    warnings.append(f"PNG dimensions {item['width_px']}x{item['height_px']} differ from nominal {ew}x{eh}; inspect layout backend rounding")
                if item.get("dpi_from_pHYs"):
                    item["requested_dpi"]=int(req.get("dpi",300))
                    item["dpi_match"]=all(abs(v-item["requested_dpi"])<0.02 for v in item["dpi_from_pHYs"])
                    if not item["dpi_match"]: errors.append("PNG pHYs DPI differs from requested DPI")
                else:
                    warnings.append("PNG has no readable pHYs DPI; pixel dimensions are checked but print DPI is unknown")
                item["color_space_note"] = "Matplotlib PNG is RGB/RGBA (color_type recorded); CMYK is not claimed."
            elif fmt == "pdf":
                item.update(pdf_info(path))
                expected_pt=[float(req.get("width_in",7))*72,float(req.get("height_in",4.5))*72]
                item["expected_media_box_pt"]=[0,0,*expected_pt]
                if item.get("media_boxes_uncompressed"):
                    box=item["media_boxes_uncompressed"][0]
                    actual=[box[2]-box[0],box[3]-box[1]]
                    item["media_box_match"]=abs(actual[0]-expected_pt[0])<1.0 and abs(actual[1]-expected_pt[1])<1.0
                    if not item["media_box_match"]: errors.append("PDF MediaBox differs from required physical dimensions")
                else:
                    item["media_box_match"]=None
                    warnings.append("PDF MediaBox is compressed/indirect; physical dimensions require rendered-page or pdfinfo inspection")
                item["color_space_note"] = "PDF is vector output with RGB colors unless a source renderer states otherwise; CMYK is not claimed."
        except Exception as exc:
            item["error"] = str(exc); errors.append(f"{fmt}: {exc}")
        checks.append(item)
    # Independent real rendered PDF page preview, not a renamed source image.
    pdftoppm = shutil.which("pdftoppm")
    if "pdf" in formats and pdftoppm and (Path(output)/f"{stem}.pdf").is_file():
        preview = Path(output) / f"{stem}_pdf_preview.png"
        cmd = [pdftoppm, "-f", "1", "-singlefile", "-png", "-r", "150", str(Path(output)/f"{stem}.pdf"), str(preview.with_suffix(""))]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        rec = {"tool": "pdftoppm", "command": cmd, "exit_code": proc.returncode, "stderr": proc.stderr[-2000:]}
        if proc.returncode == 0 and preview.is_file():
            rec.update({"path": str(preview), "sha256": sha256(preview), **png_info(preview)})
        else:
            errors.append(f"PDF page rendering failed: {proc.stderr.strip()}")
        checks.append({"format":"pdf_rendered_preview", **rec})
    elif "pdf" in formats:
        warnings.append("pdftoppm unavailable: PDF exists but no independent PDF-page preview was produced")
    return {"checked_at": now(), "status": "pass" if not errors else "fail", "checks": checks,
            "errors": errors, "warnings": warnings,
            "visual_review": {"status": "required", "instruction": "Open final PNG and PDF-page preview; compare marks, units, legends, errors, labels, clipping and glyph rendering against sources. Record honest findings in review.json."}}


def mapping_audit(spec, model):
    errors, warnings = [], []
    ids = [m["mapping_id"] for m in model["mappings"]]
    if len(ids) != len(set(ids)): errors.append("Duplicate mapping IDs")
    c2m, m2c = {}, {}
    for m in model["mappings"]:
        try:
            table, row, cell = cell_for(spec, m["table_id"], m["row_id"], m["field"])
        except StopIteration:
            errors.append(f"{m['mapping_id']}: source cell does not exist"); continue
        for key in ["raw", "value", "unit"]:
            if m.get(key) != cell.get(key): errors.append(f"{m['mapping_id']}: {key} differs from frozen cell")
        c2m.setdefault(cell_key(m["table_id"],m["row_id"],m["field"]),[]).append(m["mapping_id"])
        m2c.setdefault(m["mark_id"],[]).append(m["mapping_id"])
    if {k: sorted(v) for k, v in c2m.items()} != {k: sorted(v) for k, v in model["cell_to_marks"].items()}: errors.append("cell_to_marks is stale")
    if {k: sorted(v) for k, v in m2c.items()} != {k: sorted(v) for k, v in model["mark_to_cells"].items()}: errors.append("mark_to_cells is stale")
    for mark in model["marks"]:
        if mark["mark_id"] not in m2c: errors.append(f"{mark['mark_id']}: mark has no source mapping")
    for panel in spec["panels"]:
        for ser in panel.get("series",[]):
            if not ser.get("label"): warnings.append(f"{panel['panel_id']}/{ser['series_id']}: empty series label")
            err=ser.get("error")
            if err and not err.get("meaning_source"):
                warnings.append(f"{panel['panel_id']}/{ser['series_id']}: add error.meaning_source with the source locator for SD/SEM/CI meaning")
    return {"checked_at":now(),"status":"pass" if not errors else "fail","errors":errors,"warnings":warnings,
            "mapping_count":len(model["mappings"]),"mark_count":len(model["marks"]),
            "cell_to_marks_count":len(model["cell_to_marks"]),"mark_to_cells_count":len(model["mark_to_cells"])}


def plot_script_text():
    return '''#!/usr/bin/env python3
"""Delivered reproducible entry point. Uses only this directory's frozen inputs."""
import argparse, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))
import chartkit
p=argparse.ArgumentParser()
p.add_argument("--spec", default=str(Path(__file__).resolve().parent / "chart_spec.json"))
p.add_argument("--output", default=str(Path(__file__).resolve().parent))
p.add_argument("--work", default=str(Path(__file__).resolve().parent / "rerender_work"))
p.add_argument("--no-source-audit", action="store_true", help="Only when original inputs are intentionally unavailable; disclosed as a degradation")
a=p.parse_args()
raise SystemExit(chartkit.main(["build","--spec",a.spec,"--output",a.output,"--work",a.work,"--stem","figure"]+(["--skip-source-audit"] if a.no_source_audit else [])))
'''


def cmd_build(args):
    started=time.monotonic()
    output=Path(args.output); work=Path(args.work)
    output.mkdir(parents=True,exist_ok=True); work.mkdir(parents=True,exist_ok=True)
    case_id="unknown"
    try:
        try:
            spec=load(args.spec)
            case_id=spec.get("case_id") or "unknown"
        except Exception as exc:
            raise ChartError(f"Cannot read chart specification {args.spec}: {type(exc).__name__}: {exc}")
        spec_warnings=validate_spec(spec)
        source_audit=audit_sources(spec)
        dump(output/"source_audit.json",source_audit)
        if source_audit["errors"] and not args.skip_source_audit:
            raise ChartError("Source audit failed; fix frozen cells or use an explicitly disclosed partial build. "+"; ".join(source_audit["errors"][:6]))
        model=build_model(spec)
        mapaudit=mapping_audit(spec,model)
        if mapaudit["errors"]: raise ChartError("Mapping audit failed: "+"; ".join(mapaudit["errors"]))
        dump(output/"mapping.json",{"schema_version":"1.0","case_id":case_id,"sources":spec["sources"],"tables":spec["tables"],**model})
        dump(output/"chart_data.json",{"case_id":case_id,"sources":spec["sources"],"tables":spec["tables"]})
        dump(output/"style.json",default_style()|spec.get("style",{}))
        dump(output/"chart_spec.json",spec)
        dump(output/"mapping_audit.json",mapaudit)
        # Save a contract-complete partial result before invoking the renderer.
        contract={}
        cfile=work/"output_contract.snapshot.json"
        if cfile.is_file():
            contract=load(cfile)
        elif Path("/input/case.json").is_file():
            try:
                actual_case=load("/input/case.json")
                actual_id,contract=contract_and_case(actual_case)
                if actual_id!=case_id:
                    raise ChartError(f"Spec case_id {case_id!r} differs from actual case.json case_id {actual_id!r}")
                dump(cfile,contract)
            except ChartError:
                raise
            except Exception as exc:
                spec_warnings.append(f"Could not recover output_contract from /input/case.json: {exc}")
        merge_result(output,case_id,contract,status="partial",runtime={"phase":"rendering","skill_version":VERSION,"updated_at":now()},
                     artifacts=[],errors=source_audit["errors"],degradations=source_audit["warnings"]+spec_warnings)
        fig,axes,draw_info=draw_chart(spec,model,work)
        import warnings as _warnings
        with _warnings.catch_warnings(record=True) as caught:
            _warnings.simplefilter("always")
            try:
                written=save_figure(fig,args.stem,output,spec.get("requirements",{}))
            finally:
                import matplotlib.pyplot as plt
                plt.close(fig)
        draw_info["renderer_warnings"]=[{"category":w.category.__name__,"message":str(w.message)} for w in caught]
        if any("missing from font" in w["message"].lower() for w in draw_info["renderer_warnings"]):
            draw_info.setdefault("font_coverage",{}).setdefault("errors",[]).append("Matplotlib reported missing glyphs during export; see renderer_warnings")
        svg=output/f"{args.stem}.svg"
        attached=[]
        if svg.is_file(): attached=add_svg_provenance(svg,spec,model,draw_info)
        dump(output/"geometry.json",draw_info["geometry"])
        dump(output/"render_info.json",{k:v for k,v in draw_info.items() if k not in {"geometry","legend_map"}})
        export=artifact_checks(spec,output,args.stem)
        dump(output/"export_checks.json",export)
        # Re-render the delivered script in a separate directory and compare semantic SVG marks/text.
        rerender={"status":"not_run"}
        if svg.is_file():
            reroot=work/"rerender"
            reroot.mkdir(parents=True,exist_ok=True)
            try:
                fig2,axes2,di2=draw_chart(spec,model,work)
                try:
                    save_figure(fig2,args.stem,reroot,{"formats":["svg"],**spec.get("requirements",{})})
                finally:
                    import matplotlib.pyplot as plt
                    plt.close(fig2)
                rsvg=reroot/f"{args.stem}.svg"
                add_svg_provenance(rsvg,spec,model,di2)
                s1,s2=svg_structure(svg),svg_structure(rsvg)
                same=s1.get("text_sample")==s2.get("text_sample") and s1.get("identified_marks")==s2.get("identified_marks")
                rerender={"status":"pass" if same else "fail","semantic_svg_match":same,
                          "note":"Compares visible text and all mark/source attributes; backend path IDs or metadata may differ.",
                          "first_svg_sha256":sha256(svg),"rerender_svg_sha256":sha256(rsvg),
                          "byte_identical":sha256(svg)==sha256(rsvg)}
            except Exception as exc:
                rerender={"status":"fail","error":str(exc)}
        dump(output/"rerender_check.json",rerender)
        # Self-contained reproduction path: copy actual engine and delivered entry point.
        repro= output/"scripts"; repro.mkdir(exist_ok=True)
        engine_source=Path(__file__).resolve();engine_target=(repro/"chartkit.py").resolve()
        if engine_source!=engine_target:
            shutil.copyfile(engine_source,engine_target)
        (output/"plot_chart.py").write_text(plot_script_text(),encoding="utf-8")
        build_record={"operation":"build","recorded_at":now(),"spec_sha256":sha256(args.spec),
                      "source_audit":source_audit["status"],"mapping_audit":mapaudit["status"],
                      "export_checks":export["status"],"rerender":rerender.get("status")}
        change_path=output/"change_log.json"
        if change_path.is_file():
            try:
                previous_changes=load(change_path)
                previous_changes.setdefault("builds",[]).append(build_record)
                previous_changes["latest_build"]=build_record
                dump(change_path,previous_changes)
            except Exception:
                dump(change_path,{"builds":[build_record]})
        else:
            dump(change_path,{"builds":[build_record],"latest_build":build_record,"manual_confirmation":"No human author/approval is assumed; pending review is recorded separately."})
        lines=["# Source-cell to mark map","","Generated from the frozen specification; scientific review remains mandatory.","",
               "| Mapping | Source cell | Raw | Typed value | Unit | Mark | Source locator |","|---|---|---:|---:|---|---|---|"]
        for m in model["mappings"]:
            loc="; ".join(x.get("locator","") for x in m.get("source_locators",[])).replace("|","\\|")
            raw_text=str(m.get("raw")).replace("|","\\|")
            lines.append(f"| {m['mapping_id']} | {cell_key(m['table_id'],m['row_id'],m['field'])} | {raw_text} | {m.get('value')} | {m.get('unit') or ''} | {m['mark_id']} | {loc} |")
        (output/"source_map.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
        dump(output/"versions.json",{"skill_version":VERSION,"case_id":case_id,"created_at":now(),
                                     "source_versions":[{"source_id":s["source_id"],"path":s.get("path"),"sha256":s.get("sha256")} for s in spec["sources"]],
                                     "spec_sha256":sha256(args.spec),"mapping_sha256":sha256(output/"mapping.json"),
                                     "renderer":{"matplotlib":draw_info["matplotlib_version"],"numpy":draw_info["numpy_version"]},
                                     "reproduction_command":"python plot_chart.py --spec chart_spec.json --output /app/work/reproduction --work /app/work/reproduction_state"})
        artifacts=[]
        for p in sorted(output.rglob("*")):
            if p.is_file() and p.name not in {"result.json","manifest.json"}:
                artifacts.append({"path":rel_or_abs(p,output),"role":artifact_role(p.name),"bytes":p.stat().st_size,"sha256":sha256(p)})
        errors=list(export["errors"])+list(draw_info.get("font_coverage",{}).get("errors",[]))+list(draw_info.get("layout_audit",{}).get("errors",[]))
        for geo in draw_info.get("geometry",[]):
            if geo.get("missing_pairs"):
                spec_warnings.append(f"{geo.get('panel_id')}/{geo.get('series_id')}: {len(geo['missing_pairs'])} declared heatmap cells have no source value and are left blank")
        if rerender.get("status")=="fail": errors.append("Deterministic semantic rerender failed")
        review_state=check_visual_review(output,args.stem)
        if review_state["errors"]:
            errors.extend(review_state["errors"])
        status="ok" if not errors and not source_audit["errors"] else "partial"
        uncertainties=spec.get("uncertainties",[])
        evidence_records=list(model["mappings"])
        for panel in spec["panels"]:
            for axis in ["x","y"]:
                a=panel.get(axis,{})
                evidence_records.append({"kind":"axis","id":f"axis-{panel['panel_id']}-{axis}","label":a.get("label"),
                                         "unit":a.get("unit"),"scale":a.get("scale"),"domain":a.get("domain"),
                                         "source_locators":a.get("source_locators",[])})
        evidence_records += [{"kind":"legend",**x} for x in model["legend_entries"]]
        evidence_records += [{"kind":"annotation",**x} for x in spec.get("annotations",[])]
        prior_change_records=[]
        if (output/"result.json").is_file():
            try:
                prior_result=load(output/"result.json")
                prior_change_records=[x for x in prior_result.get("change_records",[]) if isinstance(x,dict)]
            except Exception:
                prior_change_records=[]
        current_change_record={"operation":"build","spec_sha256":sha256(args.spec),"mapping_sha256":sha256(output/"mapping.json"),
                               "source_audit":source_audit["status"],"export_checks":export["status"],"rerender":rerender.get("status")}
        result=merge_result(output,case_id,contract,status=status,artifacts=artifacts,sources=spec["sources"],
                            evidence=evidence_records,uncertainties=uncertainties,uncertainty=uncertainties,
                            export_parameters=spec.get("requirements",{}),
                            source_data_version={s["source_id"]:s.get("sha256") for s in spec["sources"]},
                            errors=errors,degradations=source_audit["warnings"]+spec_warnings+export["warnings"]+draw_info.get("font_coverage",{}).get("warnings",[])+draw_info.get("layout_audit",{}).get("warnings",[]),
                            pending_human=([] if review_state["status"]=="pass" else ["Perform visual source-to-chart review and save review.json before claiming final publication readiness."]),
                            limitations=["Automated checks establish file integrity and mapping consistency, not scientific truth or journal compliance.",
                                         "PDF/PNG are direct Matplotlib exports of the same figure; PDF-page preview uses pdftoppm when available."],
                            change_records=prior_change_records+[current_change_record],
                            runtime={"phase":"visual_review_required","skill_version":VERSION,"updated_at":now(),
                                     "elapsed_seconds":round(time.monotonic()-started,3),"source_audit":"source_audit.json",
                                     "mapping_audit":"mapping_audit.json","export_checks":"export_checks.json","rerender_check":"rerender_check.json"})
        populate_contract_artifacts(result,contract,output,args.stem)
        dump(output/"result.json",result)
        manifest={"case_id":case_id,"skill_version":VERSION,"created_at":now(),"spec_sha256":sha256(args.spec),
                  "reproduce":["python plot_chart.py --spec chart_spec.json --output /app/work/reproduction --work /app/work/reproduction_state"],
                  "artifacts":artifacts,"status":status}
        dump(output/"manifest.json",manifest)
        print(json.dumps({"status":status,"case_id":case_id,"artifacts":len(artifacts),"mappings":len(model["mappings"]),
                          "source_audit":source_audit["status"],"exports":export["status"],"rerender":rerender.get("status"),
                          "errors":errors,"warnings":result["degradations"]},ensure_ascii=False))
        return 0 if status=="ok" else 2
    except Exception as exc:
        err={"stage":"build","type":type(exc).__name__,"message":str(exc)}
        try:
            contract=load(work/"output_contract.snapshot.json") if (work/"output_contract.snapshot.json").is_file() else {}
            merge_result(output,case_id or "unknown",contract,status="partial",errors=[err],
                         pending_human=["Resolve the recorded extraction/specification/render error; do not invent missing values."],
                         runtime={"phase":"failed","skill_version":VERSION,"updated_at":now(),"elapsed_seconds":round(time.monotonic()-started,3)})
        except Exception:
            pass
        print(json.dumps({"status":"partial","errors":[err]},ensure_ascii=False),file=sys.stderr)
        return 2


def artifact_role(name):
    known={"chart_spec.json":"frozen chart specification","chart_data.json":"frozen exact source cells",
           "mapping.json":"bidirectional source-cell to mark mapping","plot_chart.py":"delivered reproduction entry point",
           "style.json":"resolved reusable style","source_audit.json":"actual source reread checks",
           "mapping_audit.json":"mapping consistency checks","export_checks.json":"export container checks",
           "rerender_check.json":"deterministic rerender comparison","geometry.json":"plotted geometry ledger",
           "render_info.json":"actual renderer, font and layout information","source_map.md":"human-readable source-cell to mark table",
           "versions.json":"actual source and artifact versions","change_log.json":"source and modification records",
           "review.json":"actual visual review record","validation_report.json":"final verification report",
           "reverse_lookup.json":"cell-to-mark reverse lookup","mark_lookup.json":"mark-to-cell reverse lookup"}
    if name in known: return known[name]
    if name.endswith("_pdf_preview.png"): return "real rendered PDF-page preview"
    if name.startswith("review_") and name.endswith(".json"): return "actual stem-specific visual review record"
    if name.endswith(".svg"): return "editable vector source"
    if name.endswith(".png"): return "rendered raster export"
    if name.endswith(".pdf"): return "vector PDF export"
    if name.endswith(".py"): return "reproduction source code"
    if "export" in name and name.endswith(".json"): return "export validation record"
    return "supporting evidence"


REVIEW_CHECKS = ["scientific_entities", "spatial_and_category_relations", "data_encoding", "axes_units_errors", "legend_labels_annotations", "editable_source_and_exports"]


def review_path(output, stem="figure"):
    return Path(output)/("review.json" if stem=="figure" else f"review_{stem}.json")


def check_visual_review(output, stem="figure"):
    path=review_path(output,stem)
    # Backward compatibility for a single edited review written by an older version,
    # accepted only when its declared stem or reviewed PNG identifies this exact stem.
    if stem!="figure" and not path.is_file() and (Path(output)/"review.json").is_file():
        try:
            legacy=load(Path(output)/"review.json")
            legacy_paths={x.get("path") for x in legacy.get("reviewed_artifacts",[])}
            if legacy.get("stem")==stem or f"{stem}.png" in legacy_paths: path=Path(output)/"review.json"
        except Exception:
            pass
    if not path.is_file():
        return {"status":"required","errors":[f"Visual review missing for {stem}: open the final PNG and PDF-page preview, then record {path.name} before final delivery."]}
    errors=[]
    try:
        review=load(path)
        if review.get("stem") not in {None,stem}: errors.append(f"Visual review belongs to {review.get('stem')}, not {stem}")
        if review.get("status") not in {"pass","pass_with_limitations"}:
            errors.append("Visual review status is not pass or pass_with_limitations")
        missing=[c for c in REVIEW_CHECKS if c not in review.get("checks_completed",[])]
        if missing: errors.append(f"Visual review checklist incomplete: {missing}")
        reviewed_paths={item.get("path") for item in review.get("reviewed_artifacts",[])}
        if f"{stem}.png" not in reviewed_paths: errors.append(f"Visual review does not include the required {stem}.png")
        for item in review.get("reviewed_artifacts",[]):
            p=Path(output)/item.get("path","")
            if not p.is_file(): errors.append(f"Reviewed artifact missing: {p}")
            elif item.get("sha256")!=sha256(p): errors.append(f"Visual review is stale for {p.name}; inspect the new render and record it again")
        if not review.get("notes"):
            errors.append("Visual review needs concrete notes, not an empty approval")
    except Exception as exc:
        errors.append(f"Cannot read {path.name}: {exc}")
    return {"status":"pass" if not errors else "fail","errors":errors,"path":str(path)}


def cmd_review(args):
    """Record a review only after the agent has actually opened the real previews."""
    output=Path(args.output)
    names=[f"{args.stem}.png",f"{args.stem}.svg",f"{args.stem}.pdf",f"{args.stem}_pdf_preview.png"]
    reviewed=[]
    for name in names:
        p=output/name
        if p.is_file(): reviewed.append({"path":name,"sha256":sha256(p),"bytes":p.stat().st_size})
    if not any(x["path"]==f"{args.stem}.png" for x in reviewed):
        raise ChartError("Cannot record review without the actual final PNG")
    checks=list(dict.fromkeys(args.check or []))
    unknown=[c for c in checks if c not in REVIEW_CHECKS]
    if unknown: raise ChartError(f"Unknown review checks: {unknown}")
    if args.status in {"pass","pass_with_limitations"} and set(checks)!=set(REVIEW_CHECKS):
        raise ChartError("A passing review requires every checklist item: "+", ".join(REVIEW_CHECKS))
    review={"status":args.status,"stem":args.stem,"reviewed_at":now(),"reviewer":"agent visual inspection (native image/PDF preview)",
            "checks_completed":checks,"reviewed_artifacts":reviewed,"notes":args.notes,
            "open_issues":args.issue or [],
            "declaration":"This record is valid only if the listed previews were actually opened and compared with source evidence; it is not automated scientific approval."}
    path=review_path(output,args.stem)
    dump(path,review)
    print(json.dumps({"status":review["status"],"reviewed_artifacts":len(reviewed),"review":str(path)},ensure_ascii=False))
    return 0


def cmd_verify(args):
    output=Path(args.output); errors=[]; reports={}
    required=["result.json","mapping.json","chart_data.json","chart_spec.json","figure.svg"]
    for name in required:
        if not (output/name).is_file(): errors.append(f"Missing required artifact: {name}")
    if errors:
        print(json.dumps({"status":"fail","errors":errors})); return 2
    try:
        spec=load(output/"chart_spec.json"); model=load(output/"mapping.json")
        reports["mapping"]=mapping_audit(spec,model)
        src=audit_sources(spec); reports["source"]=src
        if src["errors"]: errors.extend(src["errors"])
        stem=args.stem
        reports["exports"]=artifact_checks(spec,output,stem)
        errors.extend(reports["exports"]["errors"])
        svg=svg_structure(output/f"{stem}.svg")
        expected={m["svg_id"] for m in model["marks"]}
        # Series-level artist types may not have one SVG group per record; at least one identified source mark is required.
        actual={m["id"] for m in svg.get("identified_marks",[])}
        if not actual: errors.append("No SVG mark carries source provenance attributes")
        all_map_ids={m["mapping_id"] for m in model["mappings"]}
        used_map_ids={mid for m in svg.get("identified_marks",[]) for mid in m.get("mapping_ids",[])}
        unrepresented=sorted(all_map_ids-used_map_ids)
        if unrepresented:
            reports["mapping"]["warnings"].append(f"{len(unrepresented)} mappings are represented by series-level artists rather than individual SVG groups; see mark_to_cells for row-level reverse lookup")
        # All exact raw values must remain recoverable from mapping.json, even for collection artists.
        if not model.get("cell_to_marks") or not model.get("mark_to_cells"): errors.append("Bidirectional indexes are empty")
        result=load(output/"result.json")
        if result.get("case_id")!=spec.get("case_id"): errors.append("result.json case_id differs from chart_spec.json")
        review_state=check_visual_review(output,stem)
        reports["visual_review"]=review_state
        recorded_review=Path(review_state.get("path",""))
        if recorded_review.is_file():
            reports["visual_review"]["record"]=load(recorded_review)
        if not args.allow_pending_review:
            errors.extend(review_state["errors"])
    except Exception as exc:
        errors.append(f"Verification exception: {type(exc).__name__}: {exc}")
    # Map the six public rubric checkpoints to concrete retained evidence.
    checkpoints = {
        "scientific_entities": ["chart_spec.json", "source_map.md", "pdf_quote_evidence.json"],
        "spatial_and_category_relations": ["chart_spec.json", "geometry.json"],
        "data_encoding": ["mapping.json", "chart_data.json", "source_audit.json", "mapping_audit.json"],
        "axes_units_errors": ["chart_spec.json", "source_audit.json"],
        "legend_labels_annotations": ["chart_spec.json", "render_info.json"],
        "editable_source_and_exports": [f"{stem}.svg", f"{stem}.png", f"{stem}.pdf", "export_checks.json", "rerender_check.json"],
    }
    review_checks = set()
    recorded_review = Path(reports.get("visual_review", {}).get("path", ""))
    if recorded_review.is_file():
        review_checks = set(load(recorded_review).get("checks_completed", []))
    completeness = {}
    stem = getattr(args, "stem", "figure")
    for name, evidence in checkpoints.items():
        present = [e for e in evidence if (output / e).is_file()]
        reviewed = name in review_checks
        completeness[name] = {"evidence_present": present,
                              "missing_evidence": sorted(set(evidence) - set(present)),
                              "visual_reviewed": reviewed,
                              "status": "pass" if present and reviewed else "partial"}
    report = {"checked_at": now(), "status": "pass" if not errors else "fail", "errors": errors, "reports": reports,
              "completeness": completeness,
              "boundary": "Structural/source/export validation does not replace scientific or visual judgement."}
    dump(output/"validation_report.json",report)
    try:
        result=load(output/"result.json")
        delivery_ok=not errors and reports.get("visual_review",{}).get("status")=="pass"
        result["status"]="ok" if delivery_ok else "partial"
        phase="final_validated" if delivery_ok else ("visual_review_required" if not errors else "validation_failed")
        result.setdefault("runtime",{}).update({"phase":phase,"updated_at":now(),"validation_report":"validation_report.json"})
        result["errors"]=errors
        if delivery_ok:
            result["pending_human"]=[x for x in result.get("pending_human",[]) if not str(x).startswith("Perform visual source-to-chart review")]
        artifacts=[]
        for p in sorted(output.rglob("*")):
            if p.is_file() and p.name not in {"result.json","manifest.json"}:
                artifacts.append({"path":rel_or_abs(p,output),"role":artifact_role(p.name),"bytes":p.stat().st_size,"sha256":sha256(p)})
        result["artifacts"]=artifacts
        dump(output/"result.json",result)
        if (output/"manifest.json").is_file():
            manifest=load(output/"manifest.json")
            manifest.update({"status":result["status"],"artifacts":artifacts,"validation_report":"validation_report.json","validated_at":now()})
            dump(output/"manifest.json",manifest)
    except Exception as exc:
        errors.append(f"Could not update result.json: {exc}")
    print(json.dumps({"status":report["status"],"errors":errors,"report":str(output/"validation_report.json")},ensure_ascii=False))
    return 0 if not errors else 2


def svg_physical_size(svg_path):
    root=ET.parse(svg_path).getroot()
    def inches(value):
        if not value: return None
        m=re.match(r"^([0-9.]+)\s*(pt|px|in|mm|cm)?$",str(value))
        if not m: return None
        n=float(m.group(1));unit=m.group(2) or "px"
        return n/{"in":1,"pt":72,"px":96,"mm":25.4,"cm":2.54}[unit]
    w,h=inches(root.get("width")),inches(root.get("height"))
    if (not w or not h) and root.get("viewBox"):
        parts=[float(x) for x in root.get("viewBox").split()]
        if len(parts)==4: w,h=parts[2]/96,parts[3]/96
    if not w or not h: raise ChartError("Cannot determine physical SVG size; set explicit width and height")
    return w,h


def cmd_export_svg(args):
    """Render the final SVG itself using a discovered real renderer; never fake previews."""
    svg=Path(args.svg);output=Path(args.output);output.mkdir(parents=True,exist_ok=True)
    if not svg.is_file(): raise ChartError(f"Final SVG not found: {svg}")
    structure=svg_structure(svg)
    if structure["status"]!="pass": raise ChartError("SVG structural errors block export: "+"; ".join(structure["errors"]))
    formats=args.formats.split(",")
    if any(f not in {"png","pdf"} for f in formats): raise ChartError("export-svg formats must be png,pdf")
    renderer=args.renderer
    render_version=None
    commands=[]
    try:
        if renderer in {"auto","cairosvg"}:
            try:
                import cairosvg
                renderer="cairosvg"
                render_version=getattr(cairosvg,"__version__","unknown")
            except ImportError:
                if args.renderer=="cairosvg": raise ChartError("CairoSVG is not installed")
        if renderer=="auto" and shutil.which("rsvg-convert"):
            renderer="rsvg-convert";render_version=shutil.which("rsvg-convert")
        if renderer=="auto" and shutil.which("inkscape"):
            renderer="inkscape";render_version=shutil.which("inkscape")
        if renderer=="auto" and (shutil.which("libreoffice") or shutil.which("soffice")):
            renderer="libreoffice";render_version=shutil.which("libreoffice") or shutil.which("soffice")
        if renderer=="rsvg-convert":
            if not shutil.which("rsvg-convert"): raise ChartError("rsvg-convert requested but not found on PATH")
            render_version=shutil.which("rsvg-convert")
        if renderer=="inkscape":
            if not shutil.which("inkscape"): raise ChartError("Inkscape requested but not found on PATH")
            render_version=shutil.which("inkscape")
        if renderer=="libreoffice":
            exe=shutil.which("libreoffice") or shutil.which("soffice")
            if not exe: raise ChartError("LibreOffice requested but not found on PATH")
            if not shutil.which("pdftoppm"): raise ChartError("LibreOffice PNG export requires pdftoppm for a real rendered PDF page")
            render_version=exe
        if renderer=="auto":
            raise ChartError("No SVG renderer found (CairoSVG, rsvg-convert, Inkscape, or LibreOffice+pdftoppm). SVG retained; no preview fabricated.")
        width_in,height_in=svg_physical_size(svg)
        with tempfile.TemporaryDirectory(prefix="chartkit-export-") as td:
            stage=Path(td)
            libre_pdf=None
            if renderer=="libreoffice":
                exe=shutil.which("libreoffice") or shutil.which("soffice")
                profile=stage/"lo-profile"
                cmd=[exe,"--headless",f"-env:UserInstallation={profile.as_uri()}","--convert-to","pdf","--outdir",str(stage),str(svg)]
                commands.append(cmd)
                proc=subprocess.run(cmd,capture_output=True,text=True,timeout=90)
                produced=stage/f"{svg.stem}.pdf"
                if proc.returncode or not produced.is_file():
                    raise ChartError(f"LibreOffice SVG→PDF failed ({proc.returncode}): {proc.stderr[-1200:]} {proc.stdout[-1200:]}")
                libre_pdf=stage/f"{args.stem}.pdf"
                if produced!=libre_pdf: os.replace(produced,libre_pdf)
            for fmt in formats:
                target=stage/f"{args.stem}.{fmt}"
                if renderer=="cairosvg":
                    if fmt=="png": cairosvg.svg2png(url=str(svg),write_to=str(target),dpi=args.dpi)
                    else: cairosvg.svg2pdf(url=str(svg),write_to=str(target))
                    commands.append({"python":"cairosvg.svg2"+fmt,"dpi":args.dpi if fmt=="png" else None})
                elif renderer=="rsvg-convert":
                    cmd=[shutil.which("rsvg-convert"),"--format",fmt,"--output",str(target)]
                    if fmt=="png": cmd += ["--dpi-x",str(args.dpi),"--dpi-y",str(args.dpi)]
                    cmd.append(str(svg));commands.append(cmd)
                    proc=subprocess.run(cmd,capture_output=True,text=True,timeout=90)
                    if proc.returncode or not target.is_file(): raise ChartError(f"rsvg-convert failed ({proc.returncode}): {proc.stderr[-1500:]}")
                elif renderer=="inkscape":
                    exe=shutil.which("inkscape")
                    if not exe: raise ChartError("Inkscape requested but not found on PATH")
                    cmd=[exe,str(svg),f"--export-type={fmt}",f"--export-filename={target}"]
                    if fmt=="png": cmd.append(f"--export-dpi={args.dpi}")
                    commands.append(cmd)
                    proc=subprocess.run(cmd,capture_output=True,text=True,timeout=90)
                    if proc.returncode or not target.is_file(): raise ChartError(f"Inkscape failed ({proc.returncode}): {proc.stderr[-1500:]}")
                elif renderer=="libreoffice":
                    if fmt=="pdf":
                        if libre_pdf!=target: shutil.copyfile(libre_pdf,target)
                    else:
                        exe=shutil.which("pdftoppm")
                        cmd=[exe,"-f","1","-singlefile","-png","-r",str(args.dpi),str(libre_pdf),str(stage/args.stem)]
                        commands.append(cmd)
                        proc=subprocess.run(cmd,capture_output=True,text=True,timeout=90)
                        if proc.returncode or not target.is_file(): raise ChartError(f"pdftoppm preview failed ({proc.returncode}): {proc.stderr[-1200:]}")
                else:
                    raise ChartError(f"Unknown renderer {renderer}")
                if not target.is_file() or target.stat().st_size==0: raise ChartError(f"Renderer created no {fmt}")
                final=output/f"{args.stem}.{fmt}"
                tmp=output/f".{args.stem}.{fmt}.tmp"
                shutil.copyfile(target,tmp);os.replace(tmp,final)
        pseudo_spec={"requirements":{"formats":formats,"width_in":width_in,"height_in":height_in,"dpi":args.dpi}}
        report=artifact_checks(pseudo_spec,output,args.stem)
        report["renderer"]={"name":renderer,"version_or_path":render_version,"commands":commands,
                            "svg_path":str(svg),"svg_sha256":sha256(svg),"source_is_final_svg":True}
        dump(args.report or output/"export_checks.json",report)
        print(json.dumps({"status":report["status"],"renderer":renderer,"errors":report["errors"],
                          "report":str(args.report or output/"export_checks.json")},ensure_ascii=False))
        return 0 if report["status"]=="pass" else 2
    except Exception as exc:
        failure={"checked_at":now(),"status":"fail","renderer":renderer,"svg_path":str(svg),
                 "error":f"{type(exc).__name__}: {exc}","note":"No placeholder PNG/PDF was created; inspect retained SVG and renderer availability."}
        dump(args.report or output/"export_checks.json",failure)
        if isinstance(exc,ChartError): raise
        raise ChartError(str(exc))


def flatten_cells(spec):
    out={}
    for table in spec.get("tables",[]):
        for row in table.get("rows",[]):
            for field,cell in row.get("cells",{}).items():
                out[cell_key(table["table_id"],row["row_id"],field)]=cell
    return out


def flatten_dict(obj,prefix=""):
    out={}
    if isinstance(obj,dict):
        for k,v in obj.items(): out.update(flatten_dict(v,f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(obj,list):
        for i,v in enumerate(obj): out.update(flatten_dict(v,f"{prefix}[{i}]"))
    else: out[prefix]=obj
    return out


def cmd_diff_spec(args):
    before=load(args.before);after=load(args.after)
    if before.get("case_id")!=after.get("case_id"): raise ChartError("case_id changed between revisions")
    bcells,acells=flatten_cells(before),flatten_cells(after)
    allowed=set(args.allow_cell or [])
    cell_changes=[];unauthorized=[]
    for key in sorted(set(bcells)|set(acells)):
        b,a=bcells.get(key),acells.get(key)
        if b!=a:
            item={"cell":key,"before":b,"after":a,"authorized":key in allowed if allowed else None}
            cell_changes.append(item)
            if allowed and key not in allowed: unauthorized.append(key)
    bflat=flatten_dict({k:v for k,v in before.items() if k!="tables"})
    aflat=flatten_dict({k:v for k,v in after.items() if k!="tables"})
    other=[{"path":k,"before":bflat.get(k),"after":aflat.get(k)} for k in sorted(set(bflat)|set(aflat)) if bflat.get(k)!=aflat.get(k)]
    status="fail" if unauthorized else ("pass" if allowed or not cell_changes else "review_required")
    report={"status":status,"case_id":after.get("case_id"),"before_sha256":sha256(args.before),"after_sha256":sha256(args.after),
            "cell_changes":cell_changes,"other_changes":other,"unauthorized_cells":unauthorized,
            "review_required":"All cell/scale/series/annotation changes must match the actual task and evidence; an allowed cell is not scientific approval.",
            "next":"Rebuild from the after-spec, rerun source/export/rerender checks, inspect new previews, and retain both hashes."}
    dump(args.output,report)
    print(json.dumps({"status":status,"cell_changes":len(cell_changes),"other_changes":len(other),"unauthorized":unauthorized,"output":args.output},ensure_ascii=False))
    return 0 if status!="fail" else 2


def cmd_finalize_edit(args):
    output=Path(args.output);work=Path(args.work);errors=[]
    edited=output/f"{args.stem}.svg";original=Path(args.original)
    change=load(args.change_log);export=load(args.export_checks)
    if not edited.is_file(): errors.append(f"Edited SVG missing: {edited}")
    if not original.is_file(): errors.append(f"Original source missing: {original}")
    if not errors:
        if change.get("source_sha256")!=sha256(original): errors.append("Original source hash differs from change log")
        if change.get("output_sha256")!=sha256(edited): errors.append("Edited SVG hash differs from change log")
    if export.get("status")!="pass": errors.append("Real SVG export checks did not pass")
    if export.get("renderer",{}).get("svg_sha256") and edited.is_file() and export["renderer"]["svg_sha256"]!=sha256(edited):
        errors.append("Exports were not rendered from the final edited SVG")
    review=check_visual_review(output,args.stem);errors.extend(review["errors"])
    snapshot=work/"output_contract.snapshot.json"
    if snapshot.is_file():
        contract=load(snapshot)
        case_id=contract_and_case(load(work/"case.snapshot.json"))[0] if (work/"case.snapshot.json").is_file() else None
    elif Path("/input/case.json").is_file():
        case_id,contract=contract_and_case(load("/input/case.json"))
    else:
        case_id,contract=None,{}
        errors.append("No output-contract snapshot or /input/case.json")
    inventory=load(work/"input_inventory.json") if (work/"input_inventory.json").is_file() else {"files":[]}
    previous={}
    if (output/"result.json").is_file():
        try: previous=load(output/"result.json")
        except Exception: previous={}
    previous_evidence=previous.get("evidence",[]) if isinstance(previous.get("evidence",[]),list) else []
    if previous_evidence and args.stem!="figure" and (output/"figure.png").is_file():
        original_review=check_visual_review(output,"figure")
        errors.extend("Original generation: "+e for e in original_review["errors"])
    previous_changes=[x for x in previous.get("change_records",[]) if isinstance(x,dict)] if isinstance(previous.get("change_records",[]),list) else []
    edit_evidence={"kind":"source_preserving_svg_edit","original_sha256":change.get("source_sha256"),
                   "edited_sha256":change.get("output_sha256"),"changes":change.get("changes",[])}
    combined_uncertainties=list(previous.get("uncertainties",[]) if isinstance(previous.get("uncertainties",[]),list) else [])
    combined_uncertainties.append({"issue":"Source-preserving presentation/text edit only","status":"resolved","impact":"No source-data geometry was changed"})
    combined_limitations=list(previous.get("limitations",[]) if isinstance(previous.get("limitations",[]),list) else [])
    edit_limit="Only authorized text/presentation attributes were edited. Scientific/data changes require the frozen-spec build path."
    if edit_limit not in combined_limitations: combined_limitations.append(edit_limit)
    artifacts=[]
    for p in sorted(output.rglob("*")):
        if p.is_file() and p.name not in {"result.json","manifest.json"}:
            artifacts.append({"path":rel_or_abs(p,output),"role":artifact_role(p.name),"bytes":p.stat().st_size,"sha256":sha256(p)})
    status="ok" if not errors else "partial"
    result=merge_result(output,case_id or "unknown",contract,status=status,artifacts=artifacts,
                        sources=previous.get("sources") or [{"path":x["path"],"sha256":x["sha256"],"bytes":x["bytes"]} for x in inventory.get("files",[])],
                        evidence=previous_evidence+[edit_evidence],change_records=previous_changes+change.get("changes",[]),errors=errors,
                        uncertainties=combined_uncertainties,uncertainty=combined_uncertainties,
                        pending_human=[] if not errors else ["Resolve the recorded edit/export/review errors before final use."],
                        limitations=combined_limitations,
                        runtime={"phase":"final_validated" if not errors else "validation_failed","skill_version":VERSION,"updated_at":now(),
                                 "original_sha256":change.get("source_sha256"),"edited_sha256":change.get("output_sha256")})
    populate_contract_artifacts(result,contract,output,args.stem)
    dump(output/"result.json",result)
    print(json.dumps({"status":status,"errors":errors,"result":str(output/"result.json")},ensure_ascii=False))
    return 0 if not errors else 2


def cmd_lookup(args):
    model=load(args.mapping)
    hits=[]
    if args.cell:
        ids=model.get("cell_to_marks",{}).get(args.cell)
        if ids is None: raise ChartError(f"Cell not represented: {args.cell}")
        hits=[m for m in model["mappings"] if m["mapping_id"] in ids]
    elif args.mark:
        ids=model.get("mark_to_cells",{}).get(args.mark)
        if ids is None: raise ChartError(f"Mark not represented: {args.mark}")
        hits=[m for m in model["mappings"] if m["mapping_id"] in ids]
    elif args.row:
        hits=[m for m in model["mappings"] if m["row_id"]==args.row]
    else:
        raise ChartError("Specify exactly one of --cell TABLE|ROW|FIELD, --mark MARK_ID, --row ROW_ID")
    query={k:v for k,v in vars(args).items() if k not in {"func","command"}}
    out={"status":"ok","query":query,"matches":hits}
    if args.output: dump(args.output,out)
    print(json.dumps(out,ensure_ascii=False,indent=2))
    return 0


def cmd_edit_svg(args):
    """Source-preserving presentation edit; data values/geometry are immutable here."""
    before=Path(args.original); after=Path(args.output)
    if not before.is_file(): raise ChartError(f"Original SVG not found: {before}")
    if before.resolve()==after.resolve(): raise ChartError("Never overwrite the original input; choose another output path")
    changes=load(args.changes)
    register_svg_namespaces()
    tree=ET.parse(before); root=tree.getroot()
    byid={e.get("id"):e for e in root.iter() if e.get("id")}
    allowed_text={"text","font-size","font-family","fill","stroke","stroke-width","opacity","transform","style","x","y"}
    log=[]
    for ch in changes.get("changes",[]):
        eid=ch.get("element_id"); op=ch.get("operation","update")
        if op!="update": raise ChartError("This conservative editor supports update only; reconstruct additions/removals in a reviewed script")
        el=byid.get(eid)
        if el is None: raise ChartError(f"SVG element id not found: {eid}")
        attrs=ch.get("attributes",{})
        if not attrs and ch.get("text") is None: raise ChartError(f"{eid}: no attributes or text requested")
        for key,value in attrs.items():
            local=key.split("}")[-1]
            if local not in allowed_text: raise ChartError(f"Attribute {local} is not allowed by the presentation-only editor")
            if local in {"d","points","width","height","viewBox","data-value","data-y-value","data-x-value"}:
                raise ChartError("Data geometry/value edits must go through frozen cells and a rebuild")
            old=el.get(key)
            el.set(key,str(value))
            log.append({"element_id":eid,"attribute":local,"before":old,"after":str(value),
                        "source_locators":ch.get("source_locators",[]),"reason":ch.get("reason")})
        if ch.get("text") is not None:
            target=el
            if not target.tag.endswith("}text"):
                descendants=[x for x in target.iter() if x.tag.endswith("}text")]
                if len(descendants)!=1: raise ChartError(f"{eid}: expected one text element or a group containing exactly one text element")
                target=descendants[0]
            old="".join(target.itertext())
            # Replace text without introducing paths or raster content.
            target.text=str(ch["text"])
            for child in list(target): target.remove(child)
            log.append({"element_id":eid,"attribute":"text_content","before":old,"after":str(ch["text"]),
                        "source_locators":ch.get("source_locators",[]),"reason":ch.get("reason")})
    after.parent.mkdir(parents=True,exist_ok=True)
    tree.write(after,encoding="utf-8",xml_declaration=True)
    # Verify all unlisted identified subtrees are byte-equivalent canonically.
    t2=ET.parse(after); byid2={e.get("id"):e for e in t2.getroot().iter() if e.get("id")}
    changed_ids={c["element_id"] for c in changes.get("changes",[])}
    unrelated=[]
    for eid,el in byid.items():
        if eid in changed_ids: continue
        other=byid2.get(eid)
        if other is None or ET.tostring(el,encoding="unicode")!=ET.tostring(other,encoding="unicode"):
            unrelated.append(eid)
    if unrelated:
        after.unlink(missing_ok=True)
        raise ChartError(f"Unapproved elements changed: {unrelated[:10]}")
    report={"status":"pass","source_sha256":sha256(before),"output_sha256":sha256(after),
            "original_preserved":str(before),"output":str(after),"changes":log,
            "limit":"Presentation/text-only edit. Source-cell changes require chartkit build; no scientific correctness is inferred."}
    if args.log and Path(args.log).is_file():
        try:
            prior=load(args.log)
            if isinstance(prior,dict): report["previous_change_log"]=prior
        except Exception as exc:
            raise ChartError(f"Existing change log is unreadable; preserve it explicitly before editing: {exc}")
    if args.log: dump(args.log,report)
    print(json.dumps({"status":"pass","output":str(after),"changes":len(log),"source_sha256":report["source_sha256"]},ensure_ascii=False))
    return 0


def build_parser():
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    sub=p.add_subparsers(dest="command",required=True)
    q=sub.add_parser("init",help="Inventory actual inputs and write contract-complete partial result.json")
    q.add_argument("--input",default="/input");q.add_argument("--output",default="/app/output");q.add_argument("--work",default="/app/work");q.set_defaults(func=cmd_init)
    q=sub.add_parser("check-pdf-quote",help="Verify transcribed literals against actual PDF page text (pdftotext)")
    q.add_argument("--pdf",required=True);q.add_argument("--page",type=int);q.add_argument("--layout",action="store_true")
    q.add_argument("--quote",action="append",help="Exact literal to find in extracted text; repeat for each")
    q.add_argument("--output",help="Evidence JSON path");q.set_defaults(func=cmd_check_pdf_quote)
    q=sub.add_parser("freeze-table",help="Mechanically freeze actual CSV/TSV/XLSX cells without inferring units or chart type")
    q.add_argument("--source",required=True);q.add_argument("--source-id",default="S1");q.add_argument("--table-id",default="T1")
    q.add_argument("--spec",help="Existing spec to extend; otherwise a new skeleton is created");q.add_argument("--output",required=True)
    q.add_argument("--sheet");q.add_argument("--header-row",type=int,default=1);q.add_argument("--max-rows",type=int,default=10000)
    q.add_argument("--unit",action="append",help="Reviewed normalized FIELD=UNIT; repeat per column; use unitless for categories")
    q.set_defaults(func=cmd_freeze_table)
    q=sub.add_parser("build",help="Validate frozen source cells, draw and export a chart")
    q.add_argument("--spec",required=True);q.add_argument("--output",default="/app/output");q.add_argument("--work",default="/app/work");q.add_argument("--stem",default="figure")
    q.add_argument("--skip-source-audit",action="store_true",help="Disclosed fallback for reproduction without original source files")
    q.set_defaults(func=cmd_build)
    q=sub.add_parser("review",help="Record actual human/agent visual inspection of the final rendered files")
    q.add_argument("--output",default="/app/output");q.add_argument("--stem",default="figure")
    q.add_argument("--status",choices=["pass","pass_with_limitations","fail"],required=True)
    q.add_argument("--check",action="append",help="Repeat for each required checklist item")
    q.add_argument("--notes",required=True);q.add_argument("--issue",action="append");q.set_defaults(func=cmd_review)
    q=sub.add_parser("verify",help="Recheck actual sources, mappings, visual review and real exports")
    q.add_argument("--output",default="/app/output");q.add_argument("--stem",default="figure")
    q.add_argument("--allow-pending-review",action="store_true",help="Development-only structural check; final delivery must include visual review")
    q.set_defaults(func=cmd_verify)
    q=sub.add_parser("diff-spec",help="Compare frozen specifications and enforce authorized source-cell edits")
    q.add_argument("--before",required=True);q.add_argument("--after",required=True);q.add_argument("--output",required=True)
    q.add_argument("--allow-cell",action="append",help="Authorized TABLE|ROW|FIELD; repeat for each permitted data change")
    q.set_defaults(func=cmd_diff_spec)
    q=sub.add_parser("finalize-edit",help="Finalize a source-preserving SVG edit after real exports and visual review")
    q.add_argument("--output",default="/app/output");q.add_argument("--work",default="/app/work");q.add_argument("--stem",default="edited")
    q.add_argument("--original",required=True);q.add_argument("--change-log",required=True);q.add_argument("--export-checks",required=True)
    q.set_defaults(func=cmd_finalize_edit)
    q=sub.add_parser("export-svg",help="Render actual PNG/PDF previews from a final SVG with a discovered renderer")
    q.add_argument("--svg",required=True);q.add_argument("--output",default="/app/output");q.add_argument("--stem",default="figure")
    q.add_argument("--formats",default="png,pdf");q.add_argument("--dpi",type=int,default=300)
    q.add_argument("--renderer",choices=["auto","cairosvg","rsvg-convert","inkscape","libreoffice"],default="auto");q.add_argument("--report");q.set_defaults(func=cmd_export_svg)
    q=sub.add_parser("lookup",help="Bidirectional cell/mark/row lookup")
    q.add_argument("mapping");q.add_argument("--cell");q.add_argument("--mark");q.add_argument("--row");q.add_argument("--output");q.set_defaults(func=cmd_lookup)
    q=sub.add_parser("edit-svg",help="Preserve original SVG while applying authorized text/presentation edits")
    q.add_argument("--original",required=True);q.add_argument("--output",required=True);q.add_argument("--changes",required=True);q.add_argument("--log");q.set_defaults(func=cmd_edit_svg)
    return p


def main(argv=None):
    parser=build_parser();args=parser.parse_args(argv)
    try:
        return args.func(args) or 0
    except ChartError as exc:
        print(json.dumps({"status":"error","error":str(exc)},ensure_ascii=False),file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Interrupted",file=sys.stderr);return 130
    except Exception as exc:
        print(json.dumps({"status":"error","error":f"{type(exc).__name__}: {exc}"},ensure_ascii=False),file=sys.stderr)
        return 2


if __name__=="__main__":
    raise SystemExit(main())
