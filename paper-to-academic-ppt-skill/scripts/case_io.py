#!/usr/bin/env python3
"""Bootstrap /input and finalize a contract-faithful /app/output/result.json.

The original case controls output fields. The script never invents values for an
unknown contract and never turns missing artifacts into a complete result.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_SUFFIXES = {".pdf", ".pptx", ".ppt", ".potx", ".docx", ".txt", ".md", ".csv", ".tsv", ".json", ".yaml", ".yml", ".tex", ".png", ".jpg", ".jpeg", ".svg"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def find_case_id(value, parent_key: str = ""):
    if isinstance(value, dict):
        for key in ("case_id", "caseId"):
            if key in value and isinstance(value[key], (str, int)):
                return value[key]
        for key, child in value.items():
            if key in {"output_contract", "resources", "materials"}:
                continue
            found = find_case_id(child, key)
            if found is not None:
                return found
    elif isinstance(value, list):
        for child in value:
            found = find_case_id(child, parent_key)
            if found is not None:
                return found
    return None


def find_output_contract(value):
    if isinstance(value, dict):
        for key in ("output_contract", "outputContract"):
            if key in value:
                return value[key], [key]
        for key, child in value.items():
            found, path = find_output_contract(child)
            if found is not None:
                return found, [key] + path
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found, path = find_output_contract(child)
            if found is not None:
                return found, [str(index)] + path
    return None, []


def _names_from_list(items: list) -> list[str]:
    names = []
    for item in items:
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, dict):
            for key in ("name", "field", "key"):
                if isinstance(item.get(key), str):
                    names.append(item[key])
                    break
    return names


def contract_field_names(contract) -> tuple[list[str], str]:
    """Support common field-map/list/JSON-schema forms without guessing values."""
    if isinstance(contract, list):
        return _names_from_list(contract), "field_list"
    if not isinstance(contract, dict):
        return [], "unsupported_contract_type"
    if set(contract) == {"result.json"} and isinstance(contract["result.json"], dict):
        return contract_field_names(contract["result.json"])
    if isinstance(contract.get("properties"), dict):
        # JSON Schema: every declared property is preserved; required controls nullability elsewhere.
        return list(contract["properties"]), "json_schema_properties"
    for key in ("required_fields", "requiredFields"):
        if isinstance(contract.get(key), list):
            optional = contract.get("optional_fields", [])
            return _names_from_list(contract[key]) + _names_from_list(optional), key
    if isinstance(contract.get("fields"), list):
        return _names_from_list(contract["fields"]), "fields_list"
    if isinstance(contract.get("fields"), dict):
        return list(contract["fields"]), "fields_map"
    if isinstance(contract.get("required"), list) and not contract.get("properties"):
        return _names_from_list(contract["required"]), "required_list"
    metadata = {"description", "type", "required", "additionalProperties", "$schema", "title", "notes"}
    if set(contract).issubset(metadata):
        return [], "schema_metadata_without_fields"
    # The frequent form is {"field_name": "description or expected value", ...}.
    return list(contract), "direct_field_map"


def inventory_inputs(input_dir: Path, case_path: Path) -> list[dict]:
    records = []
    for path in sorted(input_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in SCHEMA_SUFFIXES:
            continue
        try:
            relative = path.relative_to(input_dir)
        except ValueError:
            relative = Path(path.name)
        records.append({
            "path": str(path), "relative_path": str(relative), "bytes": path.stat().st_size,
            "sha256": sha256_file(path), "suffix": path.suffix.lower(),
            "role": "author_input" if path.resolve() == case_path.resolve() else "unassigned_read_task_md",
        })
    return records


def command_bootstrap(args: argparse.Namespace) -> int:
    input_dir = Path(args.input_dir).resolve()
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    case_path = Path(args.case).resolve() if args.case else input_dir / "case.json"
    task_path = Path(args.task).resolve() if args.task else input_dir / "task.md"
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    errors = []
    if not case_path.is_file():
        errors.append(f"Missing original case JSON: {case_path}")
        case = {}
    else:
        case = read_json(case_path)
    if not task_path.is_file():
        errors.append(f"Missing original task statement: {task_path}")
    contract, contract_path = find_output_contract(case)
    fields, field_mode = contract_field_names(contract)
    case_id = find_case_id(case)
    if case_id is None:
        errors.append("No case_id found; use the actual identifier from case.json, not a filename guess")
    if contract is None:
        errors.append("No output_contract found in case.json; read the entire original input")
    manifest = {
        "schema_version": "case-bootstrap/v1", "created_at": utc_now(),
        "case_json": str(case_path), "task_md": str(task_path), "case_id": case_id,
        "case_top_level_keys": list(case) if isinstance(case, dict) else [],
        "output_contract_path": contract_path, "output_contract_raw": contract,
        "contract_field_names": fields, "contract_field_extraction": field_mode,
        "input_files": inventory_inputs(input_dir, case_path) if input_dir.is_dir() else [],
        "errors": errors,
        "rules": [
            "Read task.md and the full original source files before assigning scientific roles.",
            "Audience, duration, slide count, starting-deck behavior and output fields are hard constraints.",
            "Do not treat this manifest or filename labels as scientific content.",
        ],
    }
    write_json(work / "input_manifest.json", manifest)
    result_path = output / "result.json"
    if not result_path.exists():
        partial = {
            "case_id": case_id,
            "status": "partial",
            "summary": "Run initialized; source reading, deck construction and validation not yet complete.",
            "sources": [],
            "uncertainty": errors + ["No final presentation has been validated yet."],
            "change_records": [{"time": utc_now(), "change": "Created honest startup partial result", "reason": "Preserve recoverable state under the execution budget"}],
            "missing_outputs": fields or ["output_contract fields must be read from case.json"],
        }
        for field_name in fields:
            if field_name not in partial:
                partial[field_name] = None
        write_json(result_path, partial)
    print(json.dumps({
        "status": "partial_initialized", "manifest": str(work / "input_manifest.json"),
        "case_id": case_id, "contract_fields": fields, "contract_field_extraction": field_mode,
        "input_file_count": len(manifest["input_files"]), "errors": errors,
        "result_json": str(result_path),
    }, ensure_ascii=False, indent=2))
    return 1 if errors else 0


def artifact_inventory(output: Path) -> list[dict]:
    records = []
    for path in sorted(output.rglob("*")):
        if not path.is_file() or path.name in {"result.json", "result.json.tmp"} or "__pycache__" in path.parts:
            continue
        records.append({
            "path": path.relative_to(output).as_posix(), "bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        })
    return records


def validate_declared_paths(value, output: Path, errors: list[str], key: str = "") -> None:
    if isinstance(value, dict):
        for child_key, child in value.items():
            validate_declared_paths(child, output, errors, child_key)
    elif isinstance(value, list):
        for child in value:
            validate_declared_paths(child, output, errors, key)
    elif isinstance(value, str) and key in {
        "presentation", "editable_presentation", "pptx", "rendered_pdf", "pdf",
        "evidence_map", "page_gold_standard", "speaker_notes", "outline",
    }:
        candidate = Path(value)
        resolved = candidate if candidate.is_absolute() else output / candidate
        if not resolved.is_file():
            errors.append(f"Declared artifact for {key!r} does not exist: {value}")


def measured_run_metrics(output: Path, manifest: dict, qa: dict | None, status: str, end_time: str) -> dict:
    try:
        start = datetime.fromisoformat(manifest["created_at"])
        end = datetime.fromisoformat(end_time)
        elapsed = round((end - start).total_seconds(), 3)
    except (KeyError, ValueError, TypeError):
        elapsed = None
    gold_path = output / "page_gold_standard.json"
    slide_count = None
    if gold_path.is_file():
        try:
            slide_count = len(read_json(gold_path).get("pages", []))
        except (ValueError, TypeError):
            slide_count = None
    template_record_path = output / "template_version_record.json"
    template_record = read_json(template_record_path) if template_record_path.is_file() else {}
    render_path = output / "rendered" / "render_manifest.json"
    render_cli_seconds = None
    if render_path.is_file():
        render_manifest = read_json(render_path)
        durations = [cmd.get("duration_seconds") for cmd in render_manifest.get("commands", []) if isinstance(cmd.get("duration_seconds"), (int, float))]
        render_cli_seconds = round(sum(durations), 3) if durations else None
    version_path = Path(__file__).resolve().parent.parent / "VERSION.txt"
    return {
        "measurement_scope": "single_runtime_observation_not_a_baseline_comparison",
        "skill_version": version_path.read_text(encoding="utf-8").strip() if version_path.is_file() else None,
        "bootstrap_at": manifest.get("created_at"), "finalized_at": end_time,
        "bootstrap_to_finalize_wall_seconds": elapsed,
        "renderer_cli_command_seconds": render_cli_seconds,
        "renderer_cli_seconds_note": "Sum of measured office commands; excludes model work and PDF-to-PNG processing",
        "slide_count": slide_count,
        "template_sha256": template_record.get("base_sha256"),
        "input_files_sha256": {record["relative_path"]: record["sha256"] for record in manifest.get("input_files", [])},
        "qa_status": (qa or {}).get("status"),
        "qa_failed_checks": (qa or {}).get("failed_checks"),
        "model_request_count": None,
        "human_modified_page_count_after_delivery": None,
        "unmeasured_fields_note": "Null values were not measured by this skill; platform traces control actual model/harness comparisons",
        "status": status,
    }


def command_finalize(args: argparse.Namespace) -> int:
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    payload_path = Path(args.payload).resolve()
    manifest_path = work / "input_manifest.json"
    errors = []
    if not manifest_path.is_file():
        print(f"Missing {manifest_path}; run bootstrap first", file=sys.stderr)
        return 2
    manifest = read_json(manifest_path)
    payload = read_json(payload_path)
    if not isinstance(payload, dict):
        print("Payload must be one JSON object", file=sys.stderr)
        return 2
    fields = manifest["contract_field_names"]
    case_id = manifest["case_id"]
    if "case_id" in payload and payload["case_id"] != case_id:
        errors.append(f"Payload case_id {payload['case_id']!r} != original {case_id!r}")
    result = {"case_id": case_id, **payload}
    result["case_id"] = case_id
    missing = [name for name in fields if name not in result]
    if missing:
        errors.append("Missing original output_contract field(s): " + ", ".join(missing))
    for name in ("status", "sources", "uncertainty", "change_records"):
        if name not in result:
            errors.append(f"Missing mandatory provenance/status field: {name}")
    status = result.get("status")
    if status not in {"complete", "partial", "failed"}:
        errors.append("status must be complete, partial, or failed")
    for name in fields:
        if status == "complete" and name in result and (result[name] is None or (isinstance(result[name], str) and not result[name].strip())):
            errors.append(f"Complete result has null/blank contract field: {name}")
    if status == "complete" and not result.get("sources"):
        errors.append("Complete result must identify at least one actual original source")
    if status == "partial" and not result.get("uncertainty") and not result.get("missing_outputs"):
        errors.append("Partial result must identify its limits")
    validate_declared_paths(payload, output, errors)
    qa = None
    if args.qa:
        qa_path = Path(args.qa).resolve()
        if qa_path.is_file():
            qa = read_json(qa_path)
            result["validation"] = {
                "report": str(qa_path.relative_to(output)) if qa_path.is_relative_to(output) else str(qa_path),
                "status": qa.get("status"), "failed_checks": qa.get("failed_checks", []),
            }
            if status == "complete" and qa.get("status") not in {"pass", "pass_with_warnings"}:
                errors.append(f"Complete status conflicts with QA status {qa.get('status')!r}")
        else:
            errors.append(f"QA report not found: {qa_path}")
    elif status == "complete":
        errors.append("A real QA report is required before status=complete")
    if errors:
        write_json(work / "finalize_errors.json", {"status": "refused", "time": utc_now(), "errors": errors})
        print(json.dumps({"status": "refused", "errors": errors}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 3
    inventory = artifact_inventory(output)
    result["artifact_inventory"] = inventory
    result["input_manifest"] = str(manifest_path)
    finalized_at = utc_now()
    result["run_metrics"] = measured_run_metrics(output, manifest, qa, status, finalized_at)
    result["finalized_at"] = finalized_at
    write_json(output / "result.json", result)
    print(json.dumps({
        "status": status, "result": str(output / "result.json"),
        "contract_fields_preserved": fields, "artifact_count": len(inventory),
    }, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p_boot = sub.add_parser("bootstrap", help="Inventory real input and save an early partial result")
    p_boot.add_argument("--input-dir", default="/input")
    p_boot.add_argument("--case")
    p_boot.add_argument("--task")
    p_boot.add_argument("--work", default="/app/work")
    p_boot.add_argument("--output", default="/app/output")
    p_boot.set_defaults(func=command_bootstrap)
    p_final = sub.add_parser("finalize", help="Merge actual payload with original output_contract fields")
    p_final.add_argument("--work", default="/app/work")
    p_final.add_argument("--output", default="/app/output")
    p_final.add_argument("--payload", required=True)
    p_final.add_argument("--qa")
    p_final.set_defaults(func=command_finalize)
    args = parser.parse_args()
    try:
        return args.func(args)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
