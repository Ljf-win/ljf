#!/usr/bin/env python3
"""Assemble an honest /app/output/result.json from real case and report files."""
from __future__ import annotations
import argparse
import datetime as dt
import hashlib
import json
import platform
import shutil
import sys
from pathlib import Path

SKILL_VERSION = "1.0.0"


def read_json(path, default=None, required=False):
    p = Path(path)
    try:
        value = json.loads(p.read_text(encoding="utf-8-sig"))
        return value
    except FileNotFoundError:
        if required:
            raise
        return default


def sha256_file(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def find_case_id(case):
    if isinstance(case, dict):
        for key in ("case_id", "caseId", "id"):
            if isinstance(case.get(key), (str, int)):
                return str(case[key])
        for value in case.values():
            if isinstance(value, dict):
                found = find_case_id(value)
                if found:
                    return found
    return None


def find_contract(case):
    if isinstance(case, dict):
        if "output_contract" in case:
            return case["output_contract"]
        for value in case.values():
            if isinstance(value, dict):
                found = find_contract(value)
                if found is not None:
                    return found
    return None


def contract_fields(contract):
    """Return original top-level field names without inventing their values."""
    if contract is None:
        return []
    if isinstance(contract, list):
        result = []
        for item in contract:
            if isinstance(item, str):
                result.append(item)
            elif isinstance(item, dict):
                name = next((item[k] for k in ("name", "field", "key", "id") if isinstance(item.get(k), str)), None)
                if name:
                    result.append(name)
        return result
    if isinstance(contract, dict):
        for key in ("fields", "required_fields", "outputs"):
            if key in contract and isinstance(contract[key], (list, dict)):
                return contract_fields(contract[key])
        return [str(key) for key in contract.keys()]
    if isinstance(contract, str):
        try:
            return contract_fields(json.loads(contract))
        except json.JSONDecodeError:
            return [part.strip() for part in contract.replace("\n", ",").split(",") if part.strip()]
    return []


def scientific_sources(plan):
    rows = []
    for collection in ("panels", "entities", "relations", "texts", "charts"):
        for item in plan.get(collection, []) if isinstance(plan.get(collection, []), list) else []:
            if not isinstance(item, dict) or item.get("decorative") is True:
                continue
            source = item.get("source")
            if isinstance(source, dict):
                rows.append({"element_id": item.get("id"), "element_type": collection,
                             "file": source.get("file"), "page": source.get("page"),
                             "section": source.get("section"), "figure": source.get("figure"),
                             "record": source.get("record"), "mode": source.get("mode"),
                             "observation": (source.get("observation") or "")[:240] or None,
                             "quote": (source.get("quote") or "")[:240] or None})
    narrative = plan.get("narrative", {})
    if isinstance(narrative, dict):
        for key, item in narrative.items():
            if isinstance(item, dict) and isinstance(item.get("source"), dict):
                source = item["source"]
                rows.append({"element_id": "narrative:" + key, "element_type": "narrative",
                             "file": source.get("file"), "page": source.get("page"),
                             "section": source.get("section"), "figure": source.get("figure"),
                             "record": source.get("record"), "mode": source.get("mode"),
                             "observation": (source.get("observation") or "")[:240] or None,
                             "quote": (source.get("quote") or "")[:240] or None})
    return rows


def role_for(name):
    lower = name.lower()
    if lower.endswith(".pptx"):
        return "editable_office_source_with_speaker_notes"
    if lower.endswith(".svg"):
        return "editable_layered_vector_source"
    if lower == "plan.json":
        return "structured_source_bound_intermediate_representation"
    if lower.endswith(".png"):
        return "real_rendered_raster_preview"
    if lower.endswith(".pdf"):
        return "real_rendered_vector_preview"
    if "notes" in lower:
        return "speaker_notes_and_slide_evidence"
    if "report" in lower:
        return "verification_or_export_record"
    return "supporting_artifact"


def contract_alias(field, result):
    aliases = {
        "editable_source": "editable_sources", "editable_sources": "editable_sources",
        "source_file": "editable_sources", "source_files": "editable_sources",
        "source": "editable_sources", "vector_source": "editable_sources",
        "editable_figure": "editable_sources",
        "export": "exports", "export_file": "exports", "export_files": "exports",
        "preview": "exports", "previews": "exports", "rendered": "exports",
        "source_mapping": "evidence_map", "evidence": "evidence_map", "sources": "sources",
        "evidence_mapping": "evidence_map",
        "change_records": "change_record", "changes": "change_record",
        "change_log": "change_record",
        "uncertainties": "uncertainty", "running_status": "status", "state": "status",
        "main_result": "main_results", "outputs": "artifacts", "artifacts": "artifacts",
        "verification_report": "verification", "export_checks": "verification",
        "checks": "verification", "export_report": "verification",
        "speaker_notes": "speaker_notes", "notes": "speaker_notes",
        "summary": "task_summary", "case_id": "case_id",
        "graphical_abstract": "editable_sources", "figure": "editable_sources",
        "figures": "editable_sources",
    }
    target = aliases.get(field)
    return result.get(target) if target else None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--basename", default="graphical_abstract")
    parser.add_argument("--status", choices=("success", "partial", "failed"), default="success")
    parser.add_argument("--task-summary", default="Source-bound editable graphical abstract and rendered previews")
    parser.add_argument("--limits", action="append", default=[])
    parser.add_argument("--field", action="append", default=[],
                        help="actual output_contract value as FIELD=JSON; repeatable")
    parser.add_argument("--change-log")
    args = parser.parse_args(argv)
    out = args.out_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    try:
        case = read_json(args.case, required=True)
        plan_path = Path(args.plan).resolve()
        plan = read_json(plan_path, required=True)
        case_id = find_case_id(case) or plan.get("meta", {}).get("case_id")
        if not case_id:
            raise ValueError("case_id not found in case.json or plan.meta")
        contract = find_contract(case)
        fields = contract_fields(contract)
        check = read_json(out / "check_report.json", {})
        render = read_json(out / "render_report.json", {})
        edit = read_json(out / "source_edit_report.json", None)
        if plan_path != out / "plan.json":
            shutil.copyfile(plan_path, out / "plan.json")
        changes = []
        if args.change_log:
            p = Path(args.change_log)
            if p.is_file():
                for line in p.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        item = json.loads(line)
                        if isinstance(item, dict):
                            changes.append(item)
        changes.append({"at": dt.datetime.now(dt.timezone.utc).isoformat(),
                        "what": "Assembled result.json from actual output files and reports",
                        "why": "Final structured delivery"})
        artifacts = []
        for path in sorted(out.iterdir(), key=lambda p: p.name):
            if not path.is_file() or path.name == "result.json" or path.name.startswith("."):
                continue
            item = {"path": path.name, "role": role_for(path.name),
                    "bytes": path.stat().st_size, "sha256": sha256_file(path)}
            if path.suffix.lower() == ".png":
                export_info = render.get("exports", {}).get("png", {})
                if export_info.get("dimensions_px"):
                    item["dimensions_px"] = export_info["dimensions_px"]
                item["dpi_requested"] = render.get("dpi")
            artifacts.append(item)
        names = {item["path"] for item in artifacts}
        editable = [name for name in sorted(names) if name.endswith((".svg", ".pptx")) or name == "plan.json"]
        exports = [name for name in sorted(names) if name.endswith((".png", ".pdf"))]
        notes = next((name for name in sorted(names) if "notes" in name.lower() and name.endswith(".md")), None)
        verification = {
            "mechanical_verdict": check.get("verdict", "MISSING"),
            "mechanical_counts": check.get("counts"),
            "render_status": render.get("status", "MISSING"),
            "exports": render.get("exports", {}),
            "overflow": render.get("overflow", []),
            "font_embedding": check.get("measured", {}).get("font_embedding", {"status": "not_measured"}),
            "source_edit": None if edit is None else {"status": edit.get("status"),
                                                       "verification": edit.get("verification"),
                                                       "changed_ids": edit.get("changed_ids")},
        }
        limits = list(args.limits)
        if check.get("verdict") != "PASS":
            limits.append("Mechanical validation is not PASS; inspect check_report.json")
        for fmt, info in render.get("exports", {}).items():
            if isinstance(info, dict) and info.get("status") != "written":
                limits.append(f"{fmt} export missing: {info.get('error', 'unknown export error')}")
        result = {
            "case_id": str(case_id), "status": args.status,
            "task_summary": args.task_summary,
            "main_results": {"editable_graphical_abstract": args.basename + ".svg" if args.basename + ".svg" in names else None,
                             "editable_academic_slide": args.basename + ".pptx" if args.basename + ".pptx" in names else None,
                             "rendered_previews": exports,
                             "four_part_narrative": plan.get("narrative")},
            "editable_sources": editable, "exports": exports, "artifacts": artifacts,
            "sources": scientific_sources(plan), "evidence_map": "plan.json and speaker_notes.md; every scientific element ID maps to its actual source locator",
            "verification": verification,
            "uncertainty": plan.get("uncertainty", []),
            "change_record": changes,
            "human_confirmation": plan.get("meta", {}).get("human_confirmation", "not_performed"),
            "speaker_notes": notes,
            "versions": {"skill": SKILL_VERSION, "plan": plan.get("meta", {}).get("version"),
                         "python": platform.python_version(),
                         "source_files": sorted({row["file"] for row in scientific_sources(plan) if row.get("file")})},
            "limits": limits or None,
            "reproduce": [
                f"python3 /skills/weekly-skill/scripts/render.py /app/output/plan.json --out-dir /app/output --basename {args.basename} --dpi 300",
                f"python3 /skills/weekly-skill/scripts/pptx_export.py /app/output/plan.json --out /app/output/{args.basename}.pptx --notes /app/output/speaker_notes.md",
                f"python3 /skills/weekly-skill/scripts/validate.py /app/output/plan.json --out-dir /app/output --basename {args.basename} --determinism",
            ],
        }
        for specification in args.field:
            if "=" not in specification:
                raise ValueError("--field must be FIELD=JSON")
            key, raw_value = specification.split("=", 1)
            if not key:
                raise ValueError("--field has an empty field name")
            result[key] = json.loads(raw_value)
        missing = []
        for field in fields:
            if field not in result:
                value = contract_alias(field, result)
                result[field] = value
            if result.get(field) is None:
                missing.append(field)
        if missing:
            result["missing_output_contract_fields"] = missing
            result["status"] = "partial" if result["status"] == "success" else result["status"]
            result["limits"] = (result["limits"] or []) + ["Unresolved output_contract fields: " + ", ".join(missing)]
        if check.get("verdict") != "PASS" and result["status"] == "success":
            result["status"] = "partial"
        if result["status"] == "failed":
            result["main_results"]["note"] = "Run failed; only real partial artifacts are listed"
        destination = out / "result.json"
        destination.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        parsed = read_json(destination, required=True)
        print(json.dumps({"result": str(destination), "case_id": parsed["case_id"],
                          "status": parsed["status"], "contract_fields": fields,
                          "missing_contract_fields": missing, "artifact_count": len(artifacts)}, ensure_ascii=False))
        return 0 if parsed["status"] == "success" else 1
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print(f"finalize.py: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
