#!/usr/bin/env python3
"""Inventory actual case inputs and initialize an honest partial result."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_FIELDS = [
    "case_id", "status", "editable_source", "export_artifact",
    "content_map", "compliance_checks", "exceptions",
]
CONSTRAINT_KEYS = {
    "mode", "route", "task_type", "operation", "audience", "language",
    "total_slides", "slide_count", "n_slides", "num_slides",
    "target_slide_count", "min_slides", "max_slides", "duration_seconds",
    "duration_minutes", "time_limit_minutes", "presentation_minutes",
    "preserve_sources", "source_preservation", "template_inheritance",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def atomic_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def read_json(path: Path) -> tuple[Any, str | None]:
    if not path.is_file():
        return None, f"Missing JSON input: {path}"
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return None, f"Cannot parse {path}: {exc}"


def contract_fields(contract: Any) -> list[str]:
    if contract is None:
        return DEFAULT_FIELDS.copy()
    if isinstance(contract, list):
        fields: list[str] = []
        for item in contract:
            if isinstance(item, str):
                fields.append(item)
            elif isinstance(item, dict):
                name = item.get("name", item.get("field", item.get("key")))
                if isinstance(name, str):
                    fields.append(name)
        return fields or DEFAULT_FIELDS.copy()
    if isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict):
            return list(contract["properties"])
        for key in ("fields", "required_fields", "output_fields"):
            if key in contract:
                return contract_fields(contract[key])
        ignored = {"type", "description", "title", "additionalProperties", "$schema"}
        fields = [key for key in contract if key not in ignored]
        return fields or DEFAULT_FIELDS.copy()
    raise ValueError("output_contract must be a list or object")


def walk_keys(value: Any, prefix: str = "") -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(value, dict):
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else key
            if key in CONSTRAINT_KEYS and not isinstance(child, (dict, list)):
                found.append({"path": path, "key": key, "value": child})
            found.extend(walk_keys(child, path))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found.extend(walk_keys(child, f"{prefix}[{index}]"))
    return found


def deck_inventory(path: Path) -> dict[str, Any]:
    record: dict[str, Any] = {"path": str(path), "sha256": sha256(path)}
    try:
        from pptx import Presentation
        prs = Presentation(str(path))
        record.update({"slide_count": len(prs.slides), "width": prs.slide_width,
                       "height": prs.slide_height, "status": "parsed"})
        layouts = []
        for index, layout in enumerate(prs.slide_layouts):
            placeholders = []
            for item in layout.placeholders:
                placeholders.append({
                    "idx": item.placeholder_format.idx,
                    "name": item.name,
                    "type": str(item.placeholder_format.type),
                    "left": item.left, "top": item.top,
                    "width": item.width, "height": item.height,
                })
            layouts.append({"index": index, "name": layout.name, "placeholders": placeholders})
        record["layouts"] = layouts
        slides = []
        for number, slide in enumerate(prs.slides, 1):
            shapes = []
            for shape in slide.shapes:
                shapes.append({
                    "name": shape.name, "shape_type": str(shape.shape_type),
                    "is_placeholder": shape.is_placeholder,
                    "placeholder_idx": shape.placeholder_format.idx if shape.is_placeholder else None,
                    "left": shape.left, "top": shape.top,
                    "width": shape.width, "height": shape.height,
                    "text": shape.text if getattr(shape, "has_text_frame", False) else None,
                })
            slides.append({"slide": number, "layout_name": slide.slide_layout.name,
                           "title": slide.shapes.title.text if slide.shapes.title else None,
                           "shapes": shapes})
        record["slides"] = slides
    except Exception as exc:  # Inventory must report, not hide, parser failure.
        record.update({"status": "parse_failed", "error": f"{type(exc).__name__}: {exc}"})
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("/input"))
    parser.add_argument("--work", type=Path, default=Path("/app/work"))
    parser.add_argument("--output", type=Path, default=Path("/app/output"))
    args = parser.parse_args()
    input_dir = args.input.resolve()
    work = args.work.resolve()
    output = args.output.resolve()
    if not input_dir.is_dir():
        print(f"Input directory does not exist: {input_dir}", file=sys.stderr)
        return 2
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)

    case_path = input_dir / "case.json"
    material_path = input_dir / "material.json"
    workorder_path = input_dir / "artifacts" / "slide-workorder.json"
    task_path = input_dir / "task.md"
    case, case_error = read_json(case_path)
    material, material_error = read_json(material_path)
    workorder, workorder_error = read_json(workorder_path)
    if case is None:
        case = {}
    errors = [error for error in (case_error, material_error, workorder_error) if error]
    # material.json is optional in some valid cases; absence is recorded but need not stop inventory.

    files = []
    for path in sorted(input_dir.rglob("*")):
        if path.is_symlink():
            files.append({"path": str(path), "type": "symlink", "target": str(path.readlink())})
        elif path.is_file():
            files.append({"path": str(path), "relative_path": str(path.relative_to(input_dir)),
                          "bytes": path.stat().st_size, "sha256": sha256(path)})

    pptx_files = [Path(item["path"]) for item in files
                  if item.get("relative_path", "").lower().endswith(".pptx")]
    decks = [deck_inventory(path) for path in pptx_files]
    templates = [d for d in decks if "template" in Path(d["path"]).name.lower()]
    starting = [d for d in decks if any(word in Path(d["path"]).name.lower()
                                       for word in ("starting", "start", "source-deck"))]
    try:
        fields = contract_fields(case.get("output_contract"))
        contract_error = None
    except ValueError as exc:
        fields = DEFAULT_FIELDS.copy()
        contract_error = str(exc)
        errors.append(contract_error)

    combined = {"case": case, "material": material, "workorder": workorder}
    constraints = walk_keys(combined)
    text = task_path.read_text(encoding="utf-8", errors="replace") if task_path.is_file() else ""
    lowered = text.lower()
    explicit_route = next((item["value"] for item in constraints
                           if item["key"] in {"mode", "route"} and
                           str(item["value"]).lower() in {"generate", "edit", "adapt"}), None)
    if explicit_route:
        route = str(explicit_route).lower()
    elif any(term in lowered for term in ("local edit", "局部修改", "保源编辑")):
        route = "edit"
    elif starting:
        route = "adapt"
    else:
        route = "generate"

    summary = {
        "schema_version": "slide-case-inventory/v1",
        "created_at": utc_now(),
        "input_dir": str(input_dir),
        "case_path": str(case_path),
        "task_path": str(task_path) if task_path.is_file() else None,
        "material_path": str(material_path) if material_path.is_file() else None,
        "workorder_path": str(workorder_path) if workorder_path.is_file() else None,
        "case_id": case.get("case_id", case.get("id")),
        "output_contract_fields": fields,
        "route_candidate": route,
        "route_requires_agent_confirmation": True,
        "constraints_found": constraints,
        "input_errors": errors,
        "files": files,
        "decks": decks,
        "template_candidates": [d["path"] for d in templates],
        "starting_deck_candidates": [d["path"] for d in starting],
    }
    atomic_json(work / "input-inventory.json", summary)

    result_path = output / "result.json"
    if result_path.exists():
        initialized = False
    else:
        result: dict[str, Any] = {field: None for field in fields}
        result.update({
            "case_id": summary["case_id"],
            "status": "partial",
            "content_map": result.get("content_map") or [],
            "compliance_checks": result.get("compliance_checks") or {},
            "exceptions": result.get("exceptions") or [{
                "code": "not_started", "status": "open",
                "message": "Partial result initialized before slide construction.",
                "action": "Complete the actual source, slide, rendering and audit workflow.",
            }],
            "route": route,
            "sources": [], "uncertainty": [], "change_records": [], "deliverables": {},
        })
        if errors:
            result["exceptions"].extend({"code": "input_inventory_warning", "status": "open",
                                         "message": error, "action": "Inspect actual inputs."}
                                        for error in errors)
        atomic_json(result_path, result)
        initialized = True

    print(json.dumps({"status": "inventoried", "case_id": summary["case_id"],
                      "route_candidate": route, "pptx_count": len(decks),
                      "contract_fields": fields, "result_initialized": initialized,
                      "inventory": str(work / "input-inventory.json"),
                      "input_errors": errors}, ensure_ascii=False, indent=2))
    return 1 if case_error or contract_error else 0


if __name__ == "__main__":
    sys.exit(main())
