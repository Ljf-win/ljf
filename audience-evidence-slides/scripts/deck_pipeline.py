#!/usr/bin/env python3
"""Audience- and evidence-constrained academic deck pipeline.

This program performs deterministic packaging and technical checks only. It does
not read a paper for the agent, infer scientific truth, or certify visual quality.
All paths are explicit; errors are nonzero and no preview is ever synthesized.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import io
import json
import math
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any
from xml.etree import ElementTree as ET

SCHEMA = "audience-evidence-deck/v1"
STRENGTHS = {"direct", "supported", "inferred", "speculative", "not_applicable"}
MODES = {"generate", "adapt", "scoped_edit"}
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = {"p": P_NS, "a": A_NS, "r": R_NS, "rel": REL_NS}


class PipelineError(RuntimeError):
    pass


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate JSON key: {key}")
        out[key] = value
    return out


def reject_json_constant(value: str) -> None:
    raise ValueError(f"nonstandard/nonfinite JSON number: {value}")


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object, parse_constant=reject_json_constant)
    except (OSError, UnicodeError, ValueError, json.JSONDecodeError) as exc:
        raise PipelineError(f"cannot read JSON {path}: {exc}") from exc


def finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def canonical_json_sha(value: Any) -> str:
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return sha_bytes(data)


def atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def write_json(path: Path, value: Any) -> None:
    atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def text_sha(text: str) -> str:
    return sha_bytes(text.encode("utf-8"))


def event(output: Path, action: str, status: str, **fields: Any) -> None:
    row = {"timestamp": now(), "action": action, "status": status, **fields}
    output.mkdir(parents=True, exist_ok=True)
    with (output / "changes.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")


def resolve_path(value: str | Path, base: Path) -> Path:
    path = Path(value).expanduser()
    return path.resolve() if path.is_absolute() else (base / path).resolve()


def safe_relative(path: Path, root: Path) -> str:
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return str(path.resolve())


def command_version(command: list[str]) -> str:
    try:
        run = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=20)
        return (run.stdout or run.stderr).strip().splitlines()[0][:300]
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return "unavailable"


def module_version(name: str) -> str | None:
    try:
        module = __import__(name)
        return str(getattr(module, "__version__", "available"))
    except Exception:
        return None


def initial_value(spec: Any) -> Any:
    if not isinstance(spec, dict):
        return None
    if isinstance(spec.get("properties"), dict):
        return {key: initial_value(value) for key, value in spec["properties"].items()}
    if isinstance(spec.get("fields"), dict):
        return {key: initial_value(value) for key, value in spec["fields"].items()}
    if "default" in spec:
        return copy.deepcopy(spec["default"])
    kind = spec.get("type")
    if isinstance(kind, list):
        kind = next((item for item in kind if item != "null"), "null")
    return {"string": "", "array": [], "object": {}, "boolean": False}.get(kind)


def contract_skeleton(contract: Any) -> dict[str, Any]:
    if isinstance(contract, dict):
        properties = contract.get("properties", contract.get("fields"))
        if isinstance(properties, dict):
            return {key: initial_value(value) for key, value in properties.items()}
        return {key: initial_value(value) for key, value in contract.items()}
    if isinstance(contract, list):
        result: dict[str, Any] = {}
        for item in contract:
            if isinstance(item, str):
                result[item] = None
            elif isinstance(item, dict):
                name = item.get("name", item.get("field"))
                if not isinstance(name, str) or not name:
                    raise PipelineError("output_contract list entry lacks a field name")
                result[name] = initial_value(item)
            else:
                raise PipelineError("output_contract list entries must be strings or objects")
        return result
    raise PipelineError("output_contract must be an object or array")


def merge_missing(current: Any, required: Any) -> Any:
    if not isinstance(current, dict) or not isinstance(required, dict):
        return current
    for key, value in required.items():
        if key not in current:
            current[key] = copy.deepcopy(value)
        else:
            current[key] = merge_missing(current[key], value)
    return current


def missing_contract_paths(current: Any, required: Any, prefix: str = "") -> list[str]:
    missing: list[str] = []
    if not isinstance(required, dict):
        return missing
    if not isinstance(current, dict):
        return [prefix or "result"]
    for key, value in required.items():
        path = f"{prefix}.{key}" if prefix else key
        if key not in current:
            missing.append(path)
        else:
            missing.extend(missing_contract_paths(current[key], value, path))
    return missing


def contract_type_errors(current: Any, contract: Any, prefix: str = "") -> list[str]:
    if isinstance(contract, list):
        specs = {item.get("name", item.get("field")): item for item in contract if isinstance(item, dict)}
    elif isinstance(contract, dict):
        raw = contract.get("properties", contract.get("fields", contract))
        specs = raw if isinstance(raw, dict) else {}
    else:
        return []
    if not isinstance(current, dict):
        return [f"output_contract value {prefix or 'result'} must be an object"]
    errors: list[str] = []
    for key, spec in specs.items():
        if not isinstance(key, str) or key not in current or not isinstance(spec, dict):
            continue
        value = current[key]
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(spec.get("properties"), dict) or isinstance(spec.get("fields"), dict):
            errors.extend(contract_type_errors(value, spec, path))
        elif not spec.get("type") and isinstance(value, dict):
            errors.extend(contract_type_errors(value, spec, path))
        if value is None:
            continue
        expected = spec.get("type")
        kinds = expected if isinstance(expected, list) else [expected]
        valid = not kinds or kinds == [None]
        for kind in kinds:
            valid |= (kind == "null" and value is None)
            valid |= (kind == "integer" and isinstance(value, int) and not isinstance(value, bool))
            valid |= (kind == "number" and isinstance(value, (int, float)) and not isinstance(value, bool))
            valid |= (kind == "string" and isinstance(value, str))
            valid |= (kind == "array" and isinstance(value, list))
            valid |= (kind == "object" and isinstance(value, dict))
            valid |= (kind == "boolean" and isinstance(value, bool))
        if not valid:
            errors.append(f"{path} expects {expected!r}, got {type(value).__name__}")
    return errors


def inspect_pptx(path: Path) -> dict[str, Any]:
    try:
        from pptx import Presentation
    except ImportError:
        return {"path": str(path), "sha256": sha_file(path), "inspection_error": "python-pptx unavailable"}
    try:
        prs = Presentation(str(path))
        masters = []
        for mi, master in enumerate(prs.slide_masters):
            layouts = []
            for layout in master.slide_layouts:
                placeholders = []
                for shape in layout.placeholders:
                    placeholders.append({
                        "shape_id": shape.shape_id, "name": shape.name,
                        "idx": shape.placeholder_format.idx,
                        "type": str(shape.placeholder_format.type),
                        "box_inches": [round(v / 914400, 3) for v in (shape.left, shape.top, shape.width, shape.height)],
                    })
                layouts.append({"partname": str(layout.part.partname), "name": layout.name, "placeholders": placeholders})
            masters.append({"master_index": mi, "partname": str(master.part.partname), "layouts": layouts})
        slides = []
        for index, slide in enumerate(prs.slides, 1):
            shapes = []
            for shape in slide.shapes:
                text = shape.text if getattr(shape, "has_text_frame", False) else ""
                ph = None
                if shape.is_placeholder:
                    ph = {"idx": shape.placeholder_format.idx, "type": str(shape.placeholder_format.type)}
                shapes.append({
                    "shape_id": shape.shape_id, "name": shape.name, "shape_type": str(shape.shape_type),
                    "placeholder": ph, "text_preview": text[:180], "text_sha256": text_sha(text),
                    "box_inches": [round(v / 914400, 3) for v in (shape.left, shape.top, shape.width, shape.height)],
                })
            slides.append({
                "source_index": index, "partname": str(slide.part.partname),
                "layout_partname": str(slide.slide_layout.part.partname), "shapes": shapes,
                "has_notes": bool(slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip()),
            })
        return {
            "path": str(path), "sha256": sha_file(path), "slide_count": len(prs.slides),
            "size_inches": [round(prs.slide_width / 914400, 3), round(prs.slide_height / 914400, 3)],
            "masters": masters, "slides": slides,
        }
    except Exception as exc:
        return {"path": str(path), "sha256": sha_file(path), "inspection_error": f"{type(exc).__name__}: {exc}"}


def cmd_probe(args: argparse.Namespace) -> int:
    input_dir = args.input.resolve()
    work, output = args.work.resolve(), args.output.resolve()
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    files = []
    for path in sorted(input_dir.rglob("*")):
        if path.is_file() and not path.is_symlink():
            record = {"path": str(path), "relative_path": str(path.relative_to(input_dir)), "bytes": path.stat().st_size}
            if path.suffix.lower() in {".pdf", ".pptx", ".ppt", ".docx", ".md", ".json", ".yaml", ".yml", ".csv"}:
                record["sha256"] = sha_file(path)
            files.append(record)
    case_path = input_dir / "case.json"
    case = read_json(case_path) if case_path.exists() else None
    resources = [str(path) for path in input_dir.rglob("resources.yaml")]
    manifest_names = ("task.md", "case.json", "material.json", "resources.yaml")
    manifests: dict[str, str | None] = {}
    for name in manifest_names:
        candidates = [str(path) for path in input_dir.rglob(name) if path.is_file()]
        manifests[name] = candidates[0] if candidates else None
    workorders = [str(path) for path in input_dir.rglob("**/slide-workorder.json") if path.is_file()]
    presentations = [inspect_pptx(Path(row["path"])) for row in files if str(row["path"]).lower().endswith(".pptx")]
    report = {
        "schema_version": "deck-probe/v1", "probed_at": now(), "input": str(input_dir),
        "case_id": case.get("case_id") if isinstance(case, dict) else None,
        "has_task_md": (input_dir / "task.md").is_file(), "output_contract": case.get("output_contract") if isinstance(case, dict) else None,
        "manifest_files": manifests, "workorder_files": workorders,
        "resource_manifests": resources, "files": files, "presentations": presentations,
        "python": sys.version, "modules": {name: module_version(name) for name in ("pptx", "fitz", "pypdf", "PIL")},
        "tools": {name: shutil.which(name) for name in ("soffice", "libreoffice", "pdftotext", "pdftoppm", "pdfinfo", "pdffonts", "fc-list")},
        "renderer_version": command_version([shutil.which("soffice") or "libreoffice", "--version"]) if (shutil.which("soffice") or shutil.which("libreoffice")) else None,
        "available_fonts_sample": [],
    }
    if shutil.which("fc-list"):
        try:
            run = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True, errors="replace", timeout=20)
            report["available_fonts_sample"] = sorted(set(run.stdout.splitlines()))[:200]
        except (OSError, subprocess.TimeoutExpired):
            pass
    write_json(work / "probe.json", report)
    print(json.dumps({"probe": str(work / "probe.json"), "files": len(files), "pptx": len(presentations), "case_id": report["case_id"]}, ensure_ascii=False))
    return 0


def cmd_init_result(args: argparse.Namespace) -> int:
    case = read_json(args.case.resolve())
    if not isinstance(case, dict) or not isinstance(case.get("case_id"), (str, int)):
        raise PipelineError("case.json must contain a string or integer case_id")
    if "output_contract" not in case:
        raise PipelineError("case.json lacks output_contract")
    required = contract_skeleton(case["output_contract"])
    path = args.output.resolve()
    is_new = not path.exists()
    if is_new:
        result: dict[str, Any] = {"case_id": case["case_id"]}
    else:
        result = read_json(path)
        if not isinstance(result, dict) or result.get("case_id") != case["case_id"]:
            raise PipelineError("existing result.json is not an object for this case_id")
    merge_missing(result, required)
    result["case_id"] = case["case_id"]
    for key in ("status", "state"):
        if key in result and isinstance(result[key], str) and not result[key]:
            result[key] = "partial"
    result.setdefault("status", "partial")
    result.setdefault("sources", [])
    result.setdefault("uncertainty", ["Initialized before delivery; source review and artifacts are incomplete."])
    result.setdefault("change_records", [])
    if is_new and isinstance(result.get("change_records"), list):
        result["change_records"].append({"timestamp": now(), "action": "initialize_partial_result", "status": "partial"})
    elif is_new and isinstance(result.get("change_records"), str) and not result["change_records"]:
        result["change_records"] = "changes.jsonl"
    write_json(path, result)
    event(path.parent, "initialize_partial_result", "partial", case_id=case["case_id"])
    print(json.dumps({"result": str(path), "contract_fields": len(required), "status": "partial"}, ensure_ascii=False))
    return 0


def cmd_finalize_result(args: argparse.Namespace) -> int:
    case = read_json(args.case.resolve())
    if not isinstance(case, dict) or not isinstance(case.get("case_id"), (str, int)):
        raise PipelineError("case.json must contain a string or integer case_id")
    if "output_contract" not in case:
        raise PipelineError("case.json lacks output_contract")
    required = contract_skeleton(case["output_contract"])
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    path = output / "result.json"
    result = read_json(path) if path.exists() else {}
    if not isinstance(result, dict):
        raise PipelineError("existing result.json is not an object")
    if result.get("case_id") not in (None, case["case_id"]):
        raise PipelineError("existing result.json case_id differs from case.json")
    merge_missing(result, required)
    result["case_id"] = case["case_id"]
    pptx = output / "presentation.pptx"
    pdf = output / "presentation.pdf"
    audit = read_json(output / "audit_report.json") if (output / "audit_report.json").exists() else None
    review = read_json(output / "visual_review.json") if (output / "visual_review.json").exists() else None
    requested = args.status
    if requested == "complete_candidate":
        gates_ok = bool(
            pptx.is_file() and pdf.is_file()
            and isinstance(audit, dict) and audit.get("technical_pass") is True
            and isinstance(review, dict) and review.get("pptx_sha256") == sha_file(pptx)
        )
        status = "complete_candidate" if gates_ok else "partial"
    else:
        status = requested if requested in {"partial", "failed"} else "partial"
    for key in ("status", "state"):
        if key in result:
            result[key] = status
    def existing(name: str) -> str:
        return name if (output / name).exists() else ""
    filler: list[tuple[tuple[str, ...], str]] = [
        (("presentation", "pptx", "deck", "slide"), existing("presentation.pptx")),
        (("pdf", "render", "export"), existing("presentation.pdf")),
        (("preview", "png", "image"), existing("preview/contact-sheet.png")),
        (("evidence", "mapping", "map"), existing("evidence_map.final.json") or existing("evidence_map.json")),
        (("notes", "speaker", "script"), existing("speaker_notes.md")),
        (("qa", "question"), existing("qa.json")),
        (("inventory", "source"), existing("source_inventory.json")),
        (("plan",), existing("deck_plan.resolved.json")),
        (("narrative",), existing("narrative_decisions.json")),
        (("changes", "history", "record"), existing("changes.jsonl")),
        (("audit",), existing("audit_report.json")),
        (("review",), existing("visual_review.json")),
        (("build",), existing("build_report.json")),
    ]
    unresolved: list[str] = []
    for key, value in list(result.items()):
        if not isinstance(key, str) or key in ("case_id", "status", "state"):
            continue
        if isinstance(value, str) and not value:
            hit = next((target for needles, target in filler if target and any(n in key.lower() for n in needles)), "")
            if hit:
                result[key] = hit
            else:
                unresolved.append(key)
        elif isinstance(value, list) and not value:
            if "evidence" in key.lower() or "claim" in key.lower():
                evmap_path = output / ("evidence_map.final.json" if (output / "evidence_map.final.json").exists() else "evidence_map.json")
                if evmap_path.exists():
                    evmap = read_json(evmap_path)
                    if isinstance(evmap, dict):
                        rows = []
                        for slide_row in evmap.get("slides", []):
                            for claim_row in slide_row.get("claims", []):
                                rows.append({"slide_id": slide_row.get("slide_id"), "claim_id": claim_row.get("claim_id"), "evidence_ids": claim_row.get("evidence_ids", [])})
                        if rows:
                            result[key] = rows
            elif "source" in key.lower():
                inventory = read_json(output / "source_inventory.json") if (output / "source_inventory.json").exists() else None
                if isinstance(inventory, dict):
                    result[key] = [{"source_id": item.get("source_id")} for item in inventory.get("sources", [])]
            if not result[key]:
                unresolved.append(key)
        elif isinstance(value, (dict, list)) and not value:
            unresolved.append(key)
    if isinstance(result.get("uncertainty"), list):
        if unresolved:
            note = f"finalize could not derive values for contract fields: {', '.join(sorted(unresolved))}."
            if note not in result["uncertainty"]:
                result["uncertainty"].append(note)
    if isinstance(result.get("uncertainty"), list):
        stale = "complete_candidate requested but audit/preview gates are not all satisfied; status kept partial."
        if requested == "complete_candidate" and status == "partial":
            if stale not in result["uncertainty"]:
                result["uncertainty"].append(stale)
        elif status == "complete_candidate" and stale in result["uncertainty"]:
            result["uncertainty"] = [item for item in result["uncertainty"] if item != stale]
    change = {"timestamp": now(), "action": f"finalize_result_{status}", "status": status, "pptx_sha256": sha_file(pptx) if pptx.exists() else None}
    if isinstance(result.get("change_records"), list):
        result["change_records"].append(change)
    elif isinstance(result.get("change_records"), str) and not result["change_records"]:
        result["change_records"] = "changes.jsonl"
    write_json(path, result)
    event(output, "finalize_result", status, case_id=case["case_id"], requested=requested)
    print(json.dumps({"result": str(path), "status": status, "requested": requested, "contract_fields": len(required)}, ensure_ascii=False))
    return 0


def pdf_pages(path: Path) -> tuple[list[dict[str, Any]], str]:
    try:
        import fitz
        doc = fitz.open(path)
        pages = []
        for index, page in enumerate(doc, 1):
            text = page.get_text("text", sort=True)
            pages.append({"pdf_page": index, "text": text, "char_count": len(text.strip()), "embedded_images": len(page.get_images(full=True))})
        version = f"PyMuPDF {getattr(fitz, '__version__', 'unknown')}"
        doc.close()
        return pages, version
    except ImportError:
        pass
    except Exception as exc:
        raise PipelineError(f"PDF parsing failed for {path}: {exc}") from exc
    exe = shutil.which("pdftotext")
    if not exe:
        raise PipelineError("neither PyMuPDF nor pdftotext is available")
    run = subprocess.run([exe, "-layout", str(path), "-"], capture_output=True, timeout=120)
    if run.returncode:
        raise PipelineError(f"pdftotext exited {run.returncode}: {run.stderr.decode('utf-8', 'replace')[-500:]}")
    text = run.stdout.decode("utf-8", "replace")
    pages = [{"pdf_page": i, "text": page, "char_count": len(page.strip()), "embedded_images": None} for i, page in enumerate(text.split("\f"), 1)]
    if pages and not pages[-1]["text"].strip():
        pages.pop()
    return pages, command_version([exe, "-v"])


def cmd_extract_pdf(args: argparse.Namespace) -> int:
    source = args.pdf.resolve()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    pages, parser = pdf_pages(source)
    write_json(out / "pages.json", {"source": str(source), "sha256": sha_file(source), "parser": parser, "pages": pages})
    atomic_text(out / "full_text.txt", "\n\n".join(f"===== PDF PAGE {p['pdf_page']} =====\n{p['text']}" for p in pages))
    for page in pages:
        atomic_text(out / f"page-{page['pdf_page']:04d}.txt", page["text"])
    needs_ocr = [p["pdf_page"] for p in pages if p["char_count"] < 40 and p.get("embedded_images") != 0]
    report = {"source": str(source), "sha256": sha_file(source), "parser": parser, "page_count": len(pages), "needs_ocr_review": needs_ocr, "page_images": []}
    if args.images:
        image_dir = out / "pages"
        image_dir.mkdir(exist_ok=True)
        try:
            import fitz
            doc = fitz.open(source)
            for index, page in enumerate(doc, 1):
                target = image_dir / f"page-{index:04d}.png"
                page.get_pixmap(matrix=fitz.Matrix(args.dpi / 72, args.dpi / 72), alpha=False).save(target)
                report["page_images"].append(str(target))
            doc.close()
        except ImportError:
            exe = shutil.which("pdftoppm")
            if not exe:
                raise PipelineError("page rendering requested, but neither PyMuPDF nor pdftoppm is available")
            run = subprocess.run([exe, "-png", "-r", str(args.dpi), str(source), str(image_dir / "page")], capture_output=True, text=True, errors="replace", timeout=args.timeout)
            if run.returncode:
                raise PipelineError(f"pdftoppm failed: {run.stderr[-500:]}")
            report["page_images"] = [str(path) for path in sorted(image_dir.glob("page-*.png"))]
    write_json(out / "extraction_report.json", report)
    print(json.dumps({"pages": len(pages), "needs_ocr_review": needs_ocr, "report": str(out / "extraction_report.json")}, ensure_ascii=False))
    return 0


def require_list(obj: dict[str, Any], key: str, errors: list[str]) -> list[Any]:
    value = obj.get(key)
    if not isinstance(value, list):
        errors.append(f"{key} must be an array")
        return []
    return value


def speech_estimate(script: str, pointing_seconds: float = 0) -> dict[str, float | int]:
    cjk = len(re.findall(r"[\u3400-\u9fff]", script))
    english = len(re.findall(r"\b[A-Za-z]+(?:[-'][A-Za-z]+)*\b", script))
    numeric = len(re.findall(r"(?<![A-Za-z])\d+(?:\.\d+)?", script))
    seconds = 60.0 * (cjk / 220.0 + english / 130.0 + numeric / 150.0) + pointing_seconds
    return {"cjk_characters": cjk, "english_words": english, "numeric_tokens": numeric, "estimated_seconds": round(seconds, 1)}


def validate_plan(plan: dict[str, Any], base: Path, check_files: bool = True) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    if plan.get("schema_version") != SCHEMA:
        errors.append(f"schema_version must be {SCHEMA}")
    mode = plan.get("mode")
    if mode not in MODES:
        errors.append(f"mode must be one of {sorted(MODES)}")
    constraints = plan.get("constraints")
    if not isinstance(constraints, dict):
        errors.append("constraints must be an object")
        constraints = {}
    slides = require_list(plan, "slides", errors)
    expected_count = constraints.get("slide_count")
    if not isinstance(expected_count, int) or isinstance(expected_count, bool) or expected_count < 1:
        errors.append("constraints.slide_count must be a positive integer")
    elif len(slides) != expected_count:
        errors.append(f"slide count {len(slides)} != fixed constraints.slide_count {expected_count}")
    for key in ("session_seconds", "main_talk_seconds", "qa_seconds", "buffer_seconds"):
        value = constraints.get(key)
        if not finite_number(value) or value < 0:
            errors.append(f"constraints.{key} must be a finite nonnegative number")
    if all(finite_number(constraints.get(k)) for k in ("session_seconds", "main_talk_seconds", "qa_seconds", "buffer_seconds")):
        calculated = constraints["main_talk_seconds"] + constraints["qa_seconds"] + constraints["buffer_seconds"]
        if abs(calculated - constraints["session_seconds"]) > 0.01:
            errors.append(f"session_seconds {constraints['session_seconds']} != main + QA + buffer ({calculated})")
    provenance = plan.get("constraint_provenance")
    if not isinstance(provenance, dict):
        errors.append("constraint_provenance must record audience, goal, duration, slide_count, template and starting_deck")
    else:
        for key in ("audience", "goal", "duration", "slide_count", "template", "starting_deck"):
            item = provenance.get(key)
            if not isinstance(item, dict) or "value" not in item or not isinstance(item.get("locator"), str) or not item.get("locator"):
                errors.append(f"constraint_provenance.{key} needs value and source locator")
            elif item.get("status") in {"assumed", "inferred", "missing"}:
                warnings.append(f"constraint {key} is {item['status']}; keep its uncertainty explicit")
    sources = require_list(plan, "sources", errors)
    source_map: dict[str, dict[str, Any]] = {}
    for index, source in enumerate(sources):
        if not isinstance(source, dict) or not isinstance(source.get("source_id"), str) or not source["source_id"]:
            errors.append(f"sources[{index}] needs a nonempty source_id")
            continue
        sid = source["source_id"]
        if sid in source_map:
            errors.append(f"duplicate source_id {sid}")
        source_map[sid] = source
        if not isinstance(source.get("path"), str) or not source["path"]:
            errors.append(f"source {sid} lacks path")
        elif check_files:
            path = resolve_path(source["path"], base)
            if not path.is_file():
                errors.append(f"source {sid} file missing: {path}")
            else:
                actual = sha_file(path)
                if source.get("sha256") != actual:
                    errors.append(f"source {sid} sha256 does not match actual file")
    evidence = require_list(plan, "evidence", errors)
    evidence_map: dict[str, dict[str, Any]] = {}
    text_cache: dict[str, str] = {}
    for index, item in enumerate(evidence):
        if not isinstance(item, dict) or not isinstance(item.get("evidence_id"), str) or not item["evidence_id"]:
            errors.append(f"evidence[{index}] needs evidence_id")
            continue
        eid = item["evidence_id"]
        if eid in evidence_map:
            errors.append(f"duplicate evidence_id {eid}")
        evidence_map[eid] = item
        if item.get("source_id") not in source_map:
            errors.append(f"evidence {eid} has unknown source_id {item.get('source_id')!r}")
        for key in ("locator", "quote", "short_citation"):
            if not isinstance(item.get(key), str) or not item[key].strip():
                errors.append(f"evidence {eid} needs nonempty {key}")
        if item.get("strength") not in STRENGTHS - {"not_applicable"}:
            errors.append(f"evidence {eid} has invalid strength")
        if not isinstance(item.get("key_numbers", []), list):
            errors.append(f"evidence {eid}.key_numbers must be an array")
        if check_files and item.get("source_id") in source_map and isinstance(item.get("quote"), str):
            source = source_map[item["source_id"]]
            source_path = resolve_path(source["path"], base)
            text_value = source.get("text_path")
            text_path = resolve_path(text_value, base) if isinstance(text_value, str) and text_value else (source_path if source_path.suffix.lower() in {".md", ".txt", ".csv", ".json"} else None)
            if text_path is not None:
                try:
                    if text_value:
                        provenance_ok = False
                        provenance_errors = []
                        for metadata_name in ("pages.json", "extraction_report.json"):
                            metadata_path = text_path.parent / metadata_name
                            if not metadata_path.is_file():
                                continue
                            try:
                                metadata = read_json(metadata_path)
                                declared_source = resolve_path(metadata.get("source", ""), text_path.parent)
                                if declared_source == source_path and metadata.get("sha256") == source.get("sha256"):
                                    provenance_ok = True
                                    break
                                provenance_errors.append(f"{metadata_path} declares {declared_source} with different source/hash")
                            except (PipelineError, AttributeError) as exc:
                                provenance_errors.append(str(exc))
                        if not provenance_ok:
                            raise PipelineError(f"text_path is not bound to {source_path} by pages.json/extraction_report.json: {'; '.join(provenance_errors) or 'metadata missing'}")
                    cache_key = str(text_path)
                    if cache_key not in text_cache:
                        text_cache[cache_key] = text_path.read_text(encoding="utf-8")
                    normalize = lambda value: re.sub(r"\s+", " ", value).strip()
                    squash = lambda value: re.sub(r"\s+", "", value)
                    source_text = text_cache[cache_key]
                    quote = item["quote"]
                    matched = normalize(quote) in normalize(source_text) or squash(quote) in squash(source_text)
                    if not matched:
                        target = squash(quote)
                        anchor = ""
                        for length in (28, 18, 12):
                            if target[:length] in squash(source_text):
                                anchor = target[:length]
                                break
                        if anchor:
                            pos = squash(source_text).find(anchor)
                            context = squash(source_text)[max(0, pos - 40):pos + len(target) + 60]
                        else:
                            context = squash(source_text)[:160]
                        errors.append(f"evidence {eid} quote not found verbatim in {text_path}; copy the quote from the extracted text (normalization tolerates whitespace/line breaks only). Nearest source context: ...{context}...")
                except (OSError, UnicodeError, PipelineError) as exc:
                    errors.append(f"evidence {eid} source text cannot be checked: {exc}")
            elif source_path.suffix.lower() == ".pdf":
                warnings.append(f"evidence {eid} PDF quote is not machine-checked; set source.text_path to actual extraction or record visual/OCR verification")
    slide_ids: set[str] = set()
    claim_map: dict[str, dict[str, Any]] = {}
    main_seconds = 0.0
    timing: list[dict[str, Any]] = []
    used_evidence: set[str] = set()
    for index, slide in enumerate(slides, 1):
        label = f"slides[{index - 1}]"
        if not isinstance(slide, dict):
            errors.append(f"{label} must be an object")
            continue
        sid = slide.get("slide_id")
        if not isinstance(sid, str) or not sid:
            errors.append(f"{label} needs slide_id")
            sid = f"index-{index}"
        if sid in slide_ids:
            errors.append(f"duplicate slide_id {sid}")
        slide_ids.add(sid)
        if not isinstance(slide.get("title"), str) or not slide["title"].strip():
            errors.append(f"{label} lacks title")
        seconds = slide.get("planned_seconds")
        if not finite_number(seconds) or seconds < 0:
            errors.append(f"{label}.planned_seconds must be finite and nonnegative")
            seconds = 0
        delivery = slide.get("delivery", "main")
        if delivery not in {"main", "backup"}:
            errors.append(f"{label}.delivery must be main or backup")
        if delivery == "main":
            main_seconds += seconds
        action = slide.get("action", "modify")
        claims = slide.get("claims", [])
        if not isinstance(claims, list) or (not claims and action != "keep"):
            errors.append(f"{label} needs at least one claim (use kind=administrative for title/agenda)")
            claims = []
        local_claims: set[str] = set()
        for claim in claims:
            if not isinstance(claim, dict) or not isinstance(claim.get("claim_id"), str) or not claim["claim_id"]:
                errors.append(f"{label} has claim without claim_id")
                continue
            cid = claim["claim_id"]
            if cid in claim_map:
                errors.append(f"duplicate claim_id {cid}")
            claim_map[cid] = {**claim, "slide_id": sid}
            local_claims.add(cid)
            if not isinstance(claim.get("text"), str) or not claim["text"].strip():
                errors.append(f"claim {cid} lacks text")
            strength = claim.get("strength")
            if strength not in STRENGTHS:
                errors.append(f"claim {cid} has invalid strength")
            kind = claim.get("kind", "scientific")
            eids = claim.get("evidence_ids")
            if not isinstance(eids, list):
                errors.append(f"claim {cid}.evidence_ids must be an array")
                eids = []
            for eid in eids:
                if eid not in evidence_map:
                    errors.append(f"claim {cid} references unknown evidence {eid}")
                else:
                    used_evidence.add(eid)
            if kind not in {"administrative", "topic"} and strength != "speculative" and not eids:
                errors.append(f"scientific claim {cid} has no evidence binding")
            if strength in {"direct", "supported", "inferred"} and not eids:
                errors.append(f"claim {cid} strength {strength} requires evidence")
            if strength == "not_applicable" and kind not in {"administrative", "topic"}:
                errors.append(f"claim {cid} uses not_applicable outside administrative/topic content")
            if not isinstance(claim.get("scope"), str) or not claim["scope"].strip():
                errors.append(f"claim {cid} needs explicit scope (or 'not applicable' for administrative content)")
            # Numeric claims must remain inspectable; warnings require human/source resolution.
            haystack = " ".join(str(evidence_map[eid].get("quote", "")) + " " + json.dumps(evidence_map[eid].get("key_numbers", []), ensure_ascii=False) for eid in eids if eid in evidence_map)
            numeric = re.findall(r"(?<![A-Za-z])[-+]?\d+\.\d+(?:[eE][-+]?\d+)?%?|(?<![A-Za-z])[-+]?\d+(?:\.\d+)?\s*(?:%|ms|s|min|h|Hz|kHz|MHz|GHz|Pa|kPa|MPa|K|°C|nm|µm|μm|mm|cm|m|km|mg|g|kg|mol|mM|μM|uM|nM|bp|kb|MB|GB)(?![A-Za-z])", claim.get("text", ""))
            for token in numeric:
                compact = re.sub(r"\s+", "", token)
                if compact not in re.sub(r"\s+", "", haystack):
                    warnings.append(f"claim {cid} numeric token {token!r} is not verbatim in its bound evidence; verify unit, denominator and conditions")
        take_id = slide.get("take_home_claim_id")
        if action != "keep" and take_id not in local_claims:
            errors.append(f"{label}.take_home_claim_id must reference a claim on the same slide")
        title_claim = slide.get("title_claim_id")
        if action != "keep" and title_claim is None:
            errors.append(f"{label}.title_claim_id is required; use kind=topic only for a genuinely neutral title")
        elif title_claim is not None:
            if title_claim not in local_claims:
                errors.append(f"{label}.title_claim_id must reference a claim on the same slide")
            elif slide.get("title") != claim_map[title_claim].get("text"):
                errors.append(f"{label} title must exactly match its bound claim text")
            elif claim_map[title_claim].get("kind") in {"administrative", "topic"} and re.search(r"更|显著|证明|导致|提高|降低|优于|支持|揭示|表明|限于|待检验|优势|差异|相关|因果|提升|改善|抑制|促进", slide.get("title", "")):
                errors.append(f"{label} scientific/assertive title cannot use a topic/administrative claim; bind supporting evidence")
        body = slide.get("body", [])
        if not isinstance(body, list):
            errors.append(f"{label}.body must be an array")
            body = []
        for item in body:
            if action == "keep":
                continue
            if not isinstance(item, dict) or item.get("claim_id") not in local_claims:
                errors.append(f"{label} every visible body item needs a local claim_id and approved text")
            elif item.get("text") != claim_map[item["claim_id"]].get("text"):
                errors.append(f"{label} body text differs from claim {item['claim_id']}; create a separate claim for a distinct display statement")
        for update in slide.get("shape_updates", []):
            if not isinstance(update, dict) or not isinstance(update.get("shape_id"), int) or isinstance(update.get("shape_id"), bool):
                errors.append(f"{label} shape_update needs an integer shape_id")
                continue
            cid = update.get("claim_id")
            if cid not in local_claims:
                errors.append(f"{label} shape_update needs a local claim_id")
            elif update.get("text") != claim_map[cid].get("text"):
                errors.append(f"{label} shape_update text differs from claim {cid}")
        notes = slide.get("notes")
        if action == "keep":
            script = notes.get("script", "") if isinstance(notes, dict) else ""
        elif not isinstance(notes, dict) or not isinstance(notes.get("script"), str) or not notes["script"].strip():
            errors.append(f"{label} needs a nonempty spoken notes.script, not duplicated slide text")
            script = ""
        else:
            script = notes["script"]
            visible = " ".join([slide.get("title", "")] + [str(x.get("text", "")) for x in body if isinstance(x, dict)])
            if re.sub(r"\s+", "", script) == re.sub(r"\s+", "", visible):
                errors.append(f"{label} notes merely duplicate visible text")
        pointing = notes.get("pointing_seconds", 0) if isinstance(notes, dict) else 0
        if not finite_number(pointing) or pointing < 0:
            errors.append(f"{label}.notes.pointing_seconds must be finite and nonnegative")
            pointing = 0
        rehearsed = notes.get("rehearsed_seconds") if isinstance(notes, dict) else None
        if rehearsed is not None and (not finite_number(rehearsed) or rehearsed < 0):
            errors.append(f"{label}.notes.rehearsed_seconds must be finite and nonnegative")
        elif rehearsed is not None and rehearsed > seconds + 0.01:
            errors.append(f"{label} rehearsed {rehearsed}s exceeds planned {seconds}s")
        estimate = speech_estimate(script, pointing)
        timing.append({"slide_id": sid, "planned_seconds": seconds, "rehearsed_seconds": rehearsed, **estimate})
        if seconds + 1 < estimate["estimated_seconds"]:
            warnings.append(f"{label} planned {seconds}s but notes/pointing estimate is {estimate['estimated_seconds']}s; rehearse or shorten")
        for exhibit in slide.get("exhibits", []):
            if not isinstance(exhibit, dict):
                errors.append(f"{label} exhibit must be an object")
                continue
            if exhibit.get("source_id") not in source_map:
                errors.append(f"{label} exhibit has unknown source_id")
            for key in ("path", "locator", "caption"):
                if not isinstance(exhibit.get(key), str) or not exhibit[key].strip():
                    errors.append(f"{label} exhibit lacks {key}")
            if not exhibit.get("evidence_ids"):
                errors.append(f"{label} exhibit lacks evidence_ids")
            for eid in exhibit.get("evidence_ids", []):
                if eid not in evidence_map:
                    errors.append(f"{label} exhibit references unknown evidence {eid}")
                elif evidence_map[eid].get("source_id") != exhibit.get("source_id"):
                    errors.append(f"{label} exhibit source_id differs from evidence {eid} source")
                used_evidence.add(eid)
            caption_claim = exhibit.get("caption_claim_id")
            if caption_claim is not None:
                if caption_claim not in local_claims:
                    errors.append(f"{label} exhibit caption_claim_id is not local")
                elif exhibit.get("caption") != claim_map[caption_claim].get("text"):
                    errors.append(f"{label} exhibit caption differs from claim {caption_claim}")
            elif exhibit.get("caption_kind", "label") != "label":
                errors.append(f"{label} scientific exhibit caption needs caption_claim_id")
            box = exhibit.get("box")
            if not (isinstance(box, list) and len(box) == 4 and all(finite_number(v) and v >= 0 for v in box) and box[2] > 0 and box[3] > 0):
                errors.append(f"{label} exhibit.box must be finite [x,y,w,h] positive inches")
            if check_files and isinstance(exhibit.get("path"), str) and not resolve_path(exhibit["path"], base).is_file():
                errors.append(f"{label} exhibit image missing: {resolve_path(exhibit['path'], base)}")
        if slide.get("exhibits") and body and not slide.get("body_box"):
            errors.append(f"{label} with both body and exhibits needs explicit body_box to prevent overlap")
    if finite_number(constraints.get("main_talk_seconds")) and abs(main_seconds - constraints["main_talk_seconds"]) > 0.01:
        errors.append(f"main-slide planned_seconds sum {main_seconds} != main_talk_seconds {constraints['main_talk_seconds']}")
    coverage = require_list(plan, "coverage", errors)
    components: set[str] = set()
    for index, item in enumerate(coverage):
        if not isinstance(item, dict) or not isinstance(item.get("component_id"), str) or not item["component_id"]:
            errors.append(f"coverage[{index}] lacks component_id")
            continue
        cid = item["component_id"]
        if cid in components:
            errors.append(f"duplicate coverage component {cid}")
        components.add(cid)
        if item.get("source_id") not in source_map or not isinstance(item.get("locator"), str) or not item["locator"]:
            errors.append(f"coverage {cid} needs valid source_id and locator")
        status = item.get("status")
        if status == "used":
            links = item.get("evidence_ids", [])
            if not links or any(eid not in evidence_map for eid in links):
                errors.append(f"used coverage component {cid} needs valid evidence_ids")
            for eid in links:
                if eid in evidence_map and evidence_map[eid].get("source_id") != item.get("source_id"):
                    errors.append(f"coverage {cid} source_id differs from evidence {eid} source")
            used_evidence.update(eid for eid in links if eid in evidence_map)
        elif status == "omitted":
            if not isinstance(item.get("omission_reason"), str) or not item["omission_reason"].strip():
                errors.append(f"omitted coverage component {cid} needs concrete omission_reason")
        else:
            errors.append(f"coverage {cid}.status must be used or omitted")
    qa = require_list(plan, "qa", errors)
    if not qa:
        errors.append("qa must contain source-specific anticipated questions")
    qa_ids: set[str] = set()
    for index, item in enumerate(qa):
        if not isinstance(item, dict) or not isinstance(item.get("question"), str) or not item["question"].strip():
            errors.append(f"qa[{index}] lacks question")
            continue
        qid = item.get("qa_id", f"Q{index + 1}")
        if qid in qa_ids:
            errors.append(f"duplicate qa_id {qid}")
        qa_ids.add(qid)
        if item.get("destination_slide_id") not in slide_ids:
            errors.append(f"qa {qid} has invalid destination_slide_id")
        answerability = item.get("answerability")
        if answerability not in {"answerable", "partially_answerable", "unanswerable_from_material"}:
            errors.append(f"qa {qid} has invalid answerability")
        if not isinstance(item.get("answer"), str) or not item["answer"].strip():
            errors.append(f"qa {qid} lacks answer or explicit material limitation")
        eids = item.get("evidence_ids", [])
        if answerability in {"answerable", "partially_answerable"} and not eids:
            errors.append(f"qa {qid} needs evidence_ids")
        for eid in eids:
            if eid not in evidence_map:
                errors.append(f"qa {qid} references unknown evidence {eid}")
            used_evidence.add(eid)
    if mode in {"generate", "adapt"}:
        candidates = plan.get("narrative_candidates")
        if not isinstance(candidates, list) or len(candidates) < 2:
            errors.append('generate/adapt requires at least two narrative_candidates. Minimal fix: [{"candidate_id":"N1","sequence":["问题","方法","证据","限制"],"tradeoff":"先建背景，代价是推迟结论"},{"candidate_id":"N2","sequence":["结论","对照证据","限制"],"tradeoff":"结论先行，代价是需补前提"}] with selected_narrative set to the chosen id')
        else:
            ids = [item.get("candidate_id") for item in candidates if isinstance(item, dict)]
            if plan.get("selected_narrative") not in ids:
                errors.append("selected_narrative must name a narrative candidate")
            for item in candidates:
                if not isinstance(item, dict) or not item.get("sequence") or not item.get("tradeoff"):
                    errors.append("each narrative candidate needs sequence and tradeoff")
        if not isinstance(plan.get("selection_reason"), str) or not plan["selection_reason"].strip():
            errors.append("selection_reason must explain audience/time/evidence tradeoff")
    if mode in {"adapt", "scoped_edit"}:
        if not plan.get("starting_deck") and not plan.get("starting_deck_path"):
            errors.append(f"{mode} requires starting_deck")
        for slide in slides:
            if not isinstance(slide, dict):
                continue
            action = slide.get("action", "modify")
            if action not in {"keep", "modify", "new"}:
                errors.append(f"{slide.get('slide_id')} has invalid action {action}")
            if action in {"keep", "modify"} and (not isinstance(slide.get("source_index"), int) or isinstance(slide.get("source_index"), bool) or slide.get("source_index") < 1):
                errors.append(f"{slide.get('slide_id')} {action} requires a positive integer source_index")
            if action == "new" and mode == "scoped_edit":
                errors.append("scoped_edit cannot add slides")
        indices = [s.get("source_index") for s in slides if isinstance(s, dict) and s.get("action", "modify") != "new"]
        if len(indices) != len(set(indices)):
            errors.append("starting-deck source_index values must be unique")
        if mode == "scoped_edit" and indices != list(range(1, len(slides) + 1)):
            errors.append("scoped_edit must list every source slide once in original order; use action=keep for non-targets")
    else:
        if not plan.get("template") and not plan.get("template_path"):
            errors.append("generate requires template")
    for eid in sorted(set(evidence_map) - used_evidence):
        warnings.append(f"evidence {eid} is not bound to a claim, exhibit, coverage component or QA item")
    return {"errors": errors, "warnings": warnings, "timing": timing, "evidence_map": evidence_map, "claim_map": claim_map, "slide_ids": slide_ids, "source_map": source_map}


def cmd_validate_plan(args: argparse.Namespace) -> int:
    plan_path = args.plan.resolve()
    plan = read_json(plan_path)
    if not isinstance(plan, dict):
        raise PipelineError("plan must be a JSON object")
    if args.template:
        plan["template"] = str(args.template.resolve())
    if args.starting_deck:
        plan["starting_deck"] = str(args.starting_deck.resolve())
    report = validate_plan(plan, plan_path.parent, check_files=not args.no_file_checks)
    report["ok"] = not report["errors"]
    report.pop("evidence_map", None); report.pop("claim_map", None); report.pop("source_map", None); report["slide_ids"] = sorted(report["slide_ids"])
    if args.report:
        write_json(args.report.resolve(), report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["errors"] else 0


def find_layout(prs: Any, reference: str | None) -> Any:
    layouts = [layout for master in prs.slide_masters for layout in master.slide_layouts]
    if reference:
        exact = [layout for layout in layouts if str(layout.part.partname) == reference]
        if exact:
            return exact[0]
        named = [layout for layout in layouts if layout.name == reference]
        if len(named) == 1:
            return named[0]
        if len(named) > 1:
            raise PipelineError(f"layout name {reference!r} is ambiguous; use exact layout partname")
        raise PipelineError(f"layout not found: {reference}")
    for layout in layouts:
        if any(ph.placeholder_format.idx != 0 for ph in layout.placeholders):
            return layout
    if not layouts:
        raise PipelineError("presentation has no slide layouts")
    return layouts[0]


def remove_slide(prs: Any, index: int) -> None:
    slide_id = prs.slides._sldIdLst[index]
    prs.part.drop_rel(slide_id.rId)
    prs.slides._sldIdLst.remove(slide_id)


def find_shape(slide: Any, shape_id: int) -> Any:
    for shape in slide.shapes:
        if shape.shape_id == shape_id:
            return shape
    raise PipelineError(f"shape id {shape_id} not found on {slide.part.partname}")


def body_shape(slide: Any, shape_id: int | None) -> Any | None:
    if shape_id is not None:
        return find_shape(slide, shape_id)
    for shape in slide.placeholders:
        if shape == slide.shapes.title:
            continue
        if str(shape.placeholder_format.type).split()[0] in {"BODY", "OBJECT", "TEXT", "CONTENT"} or shape.placeholder_format.idx != 0:
            if getattr(shape, "has_text_frame", False):
                return shape
    return None


def set_runs(paragraph: Any, text: str, size: float | None, bold: bool = False) -> None:
    paragraph.text = text
    for run in paragraph.runs:
        run.font.bold = bold
        if size:
            from pptx.util import Pt
            run.font.size = Pt(size)


def set_body(shape: Any, take_home: str, body: list[Any], take_size: float, body_size: float) -> None:
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    first = frame.paragraphs[0]
    set_runs(first, take_home, take_size, True)
    for item in body:
        if isinstance(item, str):
            text, level = item, 0
        else:
            text, level = item.get("text", ""), int(item.get("level", 0))
        paragraph = frame.add_paragraph()
        paragraph.level = max(0, min(level, 4))
        set_runs(paragraph, text, body_size, False)


def add_textbox(slide: Any, box: list[float], text: str, size: float, bold: bool = False) -> Any:
    from pptx.util import Inches, Pt
    shape = slide.shapes.add_textbox(*(Inches(v) for v in box))
    shape.text_frame.word_wrap = True
    shape.text_frame.margin_left = shape.text_frame.margin_right = Inches(0.04)
    shape.text_frame.margin_top = shape.text_frame.margin_bottom = Inches(0.03)
    paragraph = shape.text_frame.paragraphs[0]
    set_runs(paragraph, text, size, bold)
    for run in paragraph.runs:
        run.font.size = Pt(size)
    return shape


def notes_text(slide_plan: dict[str, Any], evidence_map: dict[str, Any]) -> str:
    lines = [f"[SLIDE {slide_plan['slide_id']}]", "[讲稿]", slide_plan["notes"]["script"]]
    if slide_plan["notes"].get("transition"):
        lines += ["[过渡]", slide_plan["notes"]["transition"]]
    if slide_plan["notes"].get("delivery_cue"):
        lines += ["[指示与停顿]", slide_plan["notes"]["delivery_cue"]]
    lines += ["[页级主张与范围]"]
    for claim in slide_plan.get("claims", []):
        lines.append(f"{claim['claim_id']} | {claim['strength']} | {claim['text']} | 范围：{claim['scope']} | 证据：{','.join(claim.get('evidence_ids', [])) or '无（行政页或明确假设）'}")
    lines += ["[证据定位]"]
    bound: list[str] = []
    for claim in slide_plan.get("claims", []):
        bound.extend(claim.get("evidence_ids", []))
    for exhibit in slide_plan.get("exhibits", []):
        bound.extend(exhibit.get("evidence_ids", []))
    for eid in dict.fromkeys(bound):
        item = evidence_map[eid]
        lines.append(f"{eid} | {item['source_id']} | {item['locator']} | 原文：{item['quote']}")
    if slide_plan.get("uncertainties"):
        lines += ["[不确定性]", *[str(x) for x in slide_plan["uncertainties"]]]
    return "\n".join(lines)


def apply_slide(slide: Any, sp: dict[str, Any], plan: dict[str, Any], evidence_map: dict[str, Any], work: Path, asset_records: list[dict[str, Any]], deck_width: float, deck_height: float) -> None:
    from pptx.util import Inches, Pt
    # Existing-deck edits are explicit by shape ID and optional text fingerprint.
    for shape_id in sp.get("clear_shape_ids", []):
        shape = find_shape(slide, int(shape_id))
        shape._element.getparent().remove(shape._element)
    for update in sp.get("shape_updates", []):
        shape = find_shape(slide, int(update["shape_id"]))
        old = shape.text if getattr(shape, "has_text_frame", False) else ""
        if update.get("expected_text_sha256") and update["expected_text_sha256"] != text_sha(old):
            raise PipelineError(f"text fingerprint mismatch on shape {update['shape_id']}; refusing scoped edit")
        if not getattr(shape, "has_text_frame", False):
            raise PipelineError(f"shape {update['shape_id']} is not editable text")
        shape.text_frame.text = update.get("text", "")
    if sp.get("title"):
        if slide.shapes.title is not None:
            slide.shapes.title.text_frame.text = sp["title"]
        else:
            add_textbox(slide, sp.get("title_box", [0.55, 0.25, deck_width - 1.1, 0.65]), sp["title"], sp.get("title_size", 26), True)
    claims = {c["claim_id"]: c for c in sp.get("claims", [])}
    take = claims[sp["take_home_claim_id"]]["text"]
    body = sp.get("body", [])
    target = body_shape(slide, sp.get("body_shape_id"))
    if target is not None and not sp.get("take_home_box") and not sp.get("body_box"):
        set_body(target, take, body, sp.get("take_home_size", 18), sp.get("body_size", 18))
    else:
        if sp.get("take_home_shape_id"):
            shape = find_shape(slide, int(sp["take_home_shape_id"]))
            shape.text_frame.text = take
        else:
            add_textbox(slide, sp.get("take_home_box", [0.6, 1.05, deck_width - 1.2, 0.65]), take, sp.get("take_home_size", 18), True)
        if body:
            add_textbox(slide, sp.get("body_box", [0.65, 1.85, deck_width - 1.3, max(1.0, deck_height - 2.55)]), "", sp.get("body_size", 18))
            target = slide.shapes[-1]
            frame = target.text_frame
            frame.clear()
            for index, item in enumerate(body):
                paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
                set_runs(paragraph, item if isinstance(item, str) else item.get("text", ""), sp.get("body_size", 18))
                paragraph.level = 0 if isinstance(item, str) else int(item.get("level", 0))
    for ei, exhibit in enumerate(sp.get("exhibits", []), 1):
        source = resolve_path(exhibit["path"], plan["_base"])
        image = source
        crop = exhibit.get("crop")
        if crop:
            if not (isinstance(crop, list) and len(crop) == 4 and all(isinstance(v, (int, float)) for v in crop)):
                raise PipelineError(f"invalid crop on {sp['slide_id']} exhibit {ei}")
            from PIL import Image
            with Image.open(source) as im:
                w, h = im.size
                left, top, right, bottom = crop
                if all(0 <= v <= 1 for v in crop):
                    rect = (round(left * w), round(top * h), round(right * w), round(bottom * h))
                else:
                    rect = (round(left), round(top), round(right), round(bottom))
                if rect[2] <= rect[0] or rect[3] <= rect[1] or rect[0] < 0 or rect[1] < 0 or rect[2] > w or rect[3] > h:
                    raise PipelineError(f"out-of-range crop on {sp['slide_id']} exhibit {ei}")
                asset_dir = work / "assets"
                asset_dir.mkdir(parents=True, exist_ok=True)
                image = asset_dir / f"{sp['slide_id']}-exhibit-{ei}.png"
                im.crop(rect).save(image)
        box = exhibit["box"]
        # Default contain preserves aspect ratio and centers inside the requested box.
        from PIL import Image
        with Image.open(image) as im:
            iw, ih = im.size
        x, y, w, h = box
        if exhibit.get("fit", "contain") == "contain":
            scale = min(w / iw, h / ih)
            pw, ph = iw * scale, ih * scale
            x, y = x + (w - pw) / 2, y + (h - ph) / 2
            w, h = pw, ph
        pic = slide.shapes.add_picture(str(image), Inches(x), Inches(y), Inches(w), Inches(h))
        pic._element.nvPicPr.cNvPr.set("descr", f"{exhibit['caption']} | {exhibit['source_id']} | {exhibit['locator']}")
        caption_box = exhibit.get("caption_box", [box[0], box[1] + box[3] + 0.03, box[2], 0.38])
        add_textbox(slide, caption_box, exhibit["caption"], exhibit.get("caption_size", 11.5))
        asset_records.append({
            "slide_id": sp["slide_id"], "source_image": str(source), "source_image_sha256": sha_file(source),
            "placed_image": str(image), "placed_image_sha256": sha_file(image), "source_id": exhibit["source_id"],
            "locator": exhibit["locator"], "evidence_ids": exhibit["evidence_ids"], "crop": crop,
            "fit": exhibit.get("fit", "contain"), "transformation": exhibit.get("transformation", "cropped only" if crop else "none"),
            "editability": exhibit.get("editability", "replaceable raster image; text remains native"),
        })
    bound = []
    for claim in sp.get("claims", []):
        bound.extend(claim.get("evidence_ids", []))
    if bound and sp.get("evidence_footer", True):
        citations = []
        for eid in dict.fromkeys(bound):
            item = evidence_map[eid]
            citations.append(f"{eid} {item['short_citation']}")
        footer = "证据：" + "；".join(citations)
        add_textbox(slide, sp.get("evidence_footer_box", [0.6, deck_height - 0.47, deck_width - 1.2, 0.32]), footer, sp.get("evidence_footer_size", 10.5))
    slide.notes_slide.notes_text_frame.text = notes_text(sp, evidence_map)


def canonical_xml(data: bytes) -> bytes:
    # Standards-based C14N preserves significant DrawingML whitespace and tails.
    return ET.canonicalize(from_file=io.BytesIO(data), with_comments=True, strip_text=False).encode("utf-8")


def rels_part(part: str) -> str:
    return str(PurePosixPath(part).parent / "_rels" / (PurePosixPath(part).name + ".rels"))


def resolve_part(source: str, target: str) -> str:
    if target.startswith("/"):
        return posixpath.normpath(target.lstrip("/"))
    return posixpath.normpath(posixpath.join(posixpath.dirname(source), target))


def slide_parts(package: zipfile.ZipFile) -> list[str]:
    root = ET.fromstring(package.read("ppt/presentation.xml"))
    relroot = ET.fromstring(package.read("ppt/_rels/presentation.xml.rels"))
    rels = {rel.get("Id"): rel for rel in relroot.findall(f"{{{REL_NS}}}Relationship")}
    parts = []
    for node in root.findall(".//p:sldIdLst/p:sldId", NS):
        rel = rels[node.get(f"{{{R_NS}}}id")]
        parts.append(resolve_part("ppt/presentation.xml", rel.get("Target", "")))
    return parts


def package_closure(package: zipfile.ZipFile, start: str) -> dict[str, str]:
    names = set(package.namelist())
    pending, seen = [start], set()
    while pending:
        part = pending.pop()
        if part in seen or part not in names:
            continue
        seen.add(part)
        rp = rels_part(part)
        if rp not in names:
            continue
        seen.add(rp)
        root = ET.fromstring(package.read(rp))
        for rel in root.findall(f"{{{REL_NS}}}Relationship"):
            if rel.get("TargetMode") == "External":
                continue
            target = resolve_part(part, rel.get("Target", ""))
            # Do not traverse into another slide: non-target slide closures must stay local.
            if target.startswith("ppt/slides/slide") and target != start:
                continue
            if target in names:
                pending.append(target)
    result = {}
    for part in sorted(seen):
        data = package.read(part)
        normalized = canonical_xml(data) if part.endswith((".xml", ".rels")) else data
        result[part] = sha_bytes(normalized)
    return result


def non_target_before(path: Path, keep_source_indices: list[int]) -> dict[str, Any]:
    with zipfile.ZipFile(path) as package:
        parts = slide_parts(package)
        return {str(index): {"part": parts[index - 1], "closure": package_closure(package, parts[index - 1])} for index in keep_source_indices}


def non_target_after(path: Path, before: dict[str, Any]) -> dict[str, Any]:
    changes = []
    with zipfile.ZipFile(path) as package:
        parts = slide_parts(package)
        by_part = {part: closure for part, closure in ((p, package_closure(package, p)) for p in parts)}
        for index, record in before.items():
            current = by_part.get(record["part"])
            if current != record["closure"]:
                changed = sorted(key for key in set(record["closure"]) | set(current or {}) if record["closure"].get(key) != (current or {}).get(key))
                changes.append({"source_index": int(index), "part": record["part"], "changed_parts": changed})
    return {"ok": not changes, "unexpected_changes": changes}


def _cmd_build_impl(args: argparse.Namespace) -> int:
    output, work = args.output.resolve(), args.work.resolve()
    output.mkdir(parents=True, exist_ok=True); work.mkdir(parents=True, exist_ok=True)
    plan_path = args.plan.resolve()
    plan = read_json(plan_path)
    if not isinstance(plan, dict):
        raise PipelineError("plan must be an object")
    if args.template:
        plan["template"] = str(args.template.resolve())
    if args.starting_deck:
        plan["starting_deck"] = str(args.starting_deck.resolve())
    plan["_base"] = str(plan_path.parent)
    resolved = {k: v for k, v in plan.items() if not k.startswith("_")}
    plan_sha = canonical_json_sha(resolved)
    write_json(output / "build_report.json", {"ok": False, "status": "running", "started_at": now(), "resolved_plan_sha256": plan_sha})
    try:
        from pptx import Presentation
    except ImportError as exc:
        raise PipelineError("python-pptx is required; do not claim an editable PPTX when it is unavailable") from exc
    validation = validate_plan(plan, plan_path.parent)
    if validation["errors"]:
        write_json(output / "build_report.json", {"ok": False, "status": "failed", "resolved_plan_sha256": plan_sha, "errors": validation["errors"], "warnings": validation["warnings"]})
        raise PipelineError("plan validation failed: " + " | ".join(validation["errors"][:12]))
    base = plan_path.parent
    mode = plan["mode"]
    template = resolve_path(plan.get("template", plan.get("template_path", "")), base) if plan.get("template", plan.get("template_path")) else None
    starting = resolve_path(plan.get("starting_deck", plan.get("starting_deck_path", "")), base) if plan.get("starting_deck", plan.get("starting_deck_path")) else None
    source_pptx = template if mode == "generate" else starting
    if not source_pptx or not source_pptx.is_file():
        raise PipelineError(f"source presentation missing for {mode}: {source_pptx}")
    before_sha = sha_file(source_pptx)
    prs = Presentation(str(source_pptx))
    original_count = len(prs.slides)
    if mode != "generate" and any(s.get("source_index", 0) < 1 or s.get("source_index", 0) > original_count for s in plan["slides"] if s.get("action", "modify") != "new"):
        raise PipelineError("source_index outside starting deck")
    keep_indices = [s["source_index"] for s in plan["slides"] if s.get("action", "modify") == "keep"]
    before_guard = non_target_before(source_pptx, keep_indices) if mode != "generate" and keep_indices else {}
    width, height = prs.slide_width / 914400, prs.slide_height / 914400
    # Validate all geometry against the actual template before editing.
    for sp in plan["slides"]:
        for key in ("title_box", "take_home_box", "body_box", "evidence_footer_box"):
            box = sp.get(key)
            if box and (box[0] < 0 or box[1] < 0 or box[0] + box[2] > width + 0.01 or box[1] + box[3] > height + 0.01):
                raise PipelineError(f"{sp['slide_id']}.{key} lies outside slide bounds {width}x{height}")
        for exhibit in sp.get("exhibits", []):
            box = exhibit["box"]
            if box[0] + box[2] > width + 0.01 or box[1] + box[3] > height + 0.01:
                raise PipelineError(f"{sp['slide_id']} exhibit lies outside slide bounds")
    assets: list[dict[str, Any]] = []
    if mode == "generate":
        for index in range(len(prs.slides) - 1, -1, -1):
            remove_slide(prs, index)
        for sp in plan["slides"]:
            slide = prs.slides.add_slide(find_layout(prs, sp.get("layout")))
            apply_slide(slide, sp, plan, validation["evidence_map"], work, assets, width, height)
    else:
        referenced = {s.get("source_index") for s in plan["slides"] if s.get("action", "modify") != "new"}
        deleted = sorted(set(range(1, original_count + 1)) - referenced)
        source_order = [s.get("source_index") for s in plan["slides"] if s.get("action", "modify") != "new"]
        retained_order = [i for i in range(1, original_count + 1) if i in referenced]
        structure_changed = bool(deleted) or any(s.get("action") == "new" for s in plan["slides"]) or source_order != retained_order
        if structure_changed and not plan.get("allow_structure_changes", False):
            raise PipelineError("deck structure change required but allow_structure_changes is false")
        if mode == "scoped_edit" and structure_changed:
            raise PipelineError("scoped_edit forbids add/delete/reorder")
        for index in range(original_count - 1, -1, -1):
            if index + 1 in deleted:
                remove_slide(prs, index)
        current_by_source = {source: slide for source, slide in zip(retained_order, list(prs.slides))}
        final_slides = []
        for sp in plan["slides"]:
            action = sp.get("action", "modify")
            if action == "new":
                slide = prs.slides.add_slide(find_layout(prs, sp.get("layout")))
                apply_slide(slide, sp, plan, validation["evidence_map"], work, assets, width, height)
            else:
                slide = current_by_source[sp["source_index"]]
                if action == "modify":
                    apply_slide(slide, sp, plan, validation["evidence_map"], work, assets, width, height)
            final_slides.append(slide)
        # Reorder only by presentation sldId elements; slide parts and dependencies are retained.
        sld_list = prs.slides._sldIdLst
        elements = list(sld_list)
        rel_to_element = {prs.part.rels[node.rId].target_part.partname: node for node in elements}
        for node in elements:
            sld_list.remove(node)
        for slide in final_slides:
            sld_list.append(rel_to_element[slide.part.partname])
    pptx_path = output / "presentation.pptx"
    temp_path = output / ".presentation.build.pptx"
    prs.save(temp_path)
    os.replace(temp_path, pptx_path)
    guard = non_target_after(pptx_path, before_guard) if before_guard else {"ok": True, "unexpected_changes": []}
    if not guard["ok"]:
        raise PipelineError(f"non-target slide dependency closure changed: {guard['unexpected_changes']}")
    evidence_map = validation["evidence_map"]
    actual_slides = pptx_readback(pptx_path)
    final_map = {"schema_version": "page-evidence-map/v1", "case_id": plan.get("case_id"), "pptx_sha256": sha_file(pptx_path), "slides": []}
    for index, sp in enumerate(plan["slides"], 1):
        actual = actual_slides[index - 1]
        if sp.get("action", "modify") == "keep":
            final_map["slides"].append({"page": index, "slide_id": sp["slide_id"], "action": "keep", "title": actual["title"], "actual_text": actual["text"], "actual_notes": actual["notes"], "verification_scope": "untouched source slide; planned annotations were not injected or asserted as embedded content"})
            continue
        claims = []
        for claim in sp.get("claims", []):
            claims.append({**claim, "evidence": [evidence_map[eid] for eid in claim.get("evidence_ids", [])]})
        final_map["slides"].append({"page": index, "slide_id": sp["slide_id"], "title": sp["title"], "planned_seconds": sp["planned_seconds"], "claims": claims, "exhibits": [a for a in assets if a["slide_id"] == sp["slide_id"]], "notes_file": "embedded in presentation.pptx and speaker_notes.md"})
    write_json(output / "evidence_map.json", final_map)
    qa = []
    for item in plan["qa"]:
        qa.append({**item, "evidence": [evidence_map[eid] for eid in item.get("evidence_ids", [])]})
    write_json(output / "qa.json", {"schema_version": "source-bound-qa/v1", "questions": qa})
    write_json(output / "source_inventory.json", {"sources": plan["sources"], "coverage": plan["coverage"], "uncertainties": plan.get("uncertainties", [])})
    write_json(output / "narrative_decisions.json", {"constraint_provenance": plan["constraint_provenance"], "candidates": plan.get("narrative_candidates", []), "selected": plan.get("selected_narrative"), "selection_reason": plan.get("selection_reason"), "selection_decisions": plan.get("selection_decisions", [])})
    notes_md = []
    for index, sp in enumerate(plan["slides"], 1):
        if sp.get("action", "modify") == "keep":
            inherited = actual_slides[index - 1]["notes"] or "[保留页：原 PPT 未嵌入讲稿；本导出文件未补写。]"
            notes_md.append(f"# {index}. {actual_slides[index - 1]['title']} ({sp['slide_id']})\n\n{inherited}\n")
        else:
            notes_md.append(f"# {index}. {sp['title']} ({sp['slide_id']})\n\n{notes_text(sp, evidence_map)}\n")
    atomic_text(output / "speaker_notes.md", "\n".join(notes_md))
    write_json(output / "deck_plan.resolved.json", resolved)
    report = {
        "ok": True, "status": "built", "schema_version": "deck-build-report/v1", "built_at": now(), "mode": mode, "resolved_plan_sha256": plan_sha,
        "template": str(template) if template else None, "template_sha256": before_sha if mode == "generate" else None,
        "starting_deck": str(starting) if starting else None, "starting_deck_sha256": before_sha if mode != "generate" else None,
        "pptx": str(pptx_path), "pptx_sha256": sha_file(pptx_path), "original_slide_count": original_count,
        "final_slide_count": len(prs.slides), "non_target_guard": guard, "validation_warnings": validation["warnings"],
        "timing": validation["timing"], "assets": assets,
        "limitations": ["OOXML animations, digital signatures, OLE and SmartArt are not certified as editable after modification.", "Technical build does not certify scientific correctness or visual quality."],
    }
    write_json(output / "build_report.json", report)
    event(output, "build_editable_deck", "built", pptx_sha256=report["pptx_sha256"], mode=mode, non_target_guard=guard["ok"])
    print(json.dumps({"pptx": str(pptx_path), "slides": len(prs.slides), "warnings": len(validation["warnings"]), "non_target_guard": guard["ok"]}, ensure_ascii=False))
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    try:
        return _cmd_build_impl(args)
    except Exception as exc:
        output = args.output.resolve()
        output.mkdir(parents=True, exist_ok=True)
        previous = {}
        try:
            previous = read_json(output / "build_report.json") if (output / "build_report.json").exists() else {}
        except PipelineError:
            previous = {}
        report = {**previous, "ok": False, "status": "failed", "failed_at": now(), "error": f"{type(exc).__name__}: {exc}"}
        write_json(output / "build_report.json", report)
        event(output, "build_editable_deck", "failed", reason=report["error"])
        if isinstance(exc, PipelineError):
            raise
        raise PipelineError(f"build failed: {type(exc).__name__}: {exc}") from exc


def contact_sheet(images: list[Path], target: Path) -> None:
    from PIL import Image, ImageDraw
    if not images:
        return
    thumbs = []
    for index, path in enumerate(images, 1):
        im = Image.open(path).convert("RGB")
        im.thumbnail((480, 270))
        tile = Image.new("RGB", (500, 305), "white")
        tile.paste(im, ((500 - im.width) // 2, 22))
        ImageDraw.Draw(tile).text((8, 5), f"Slide {index}", fill="black")
        thumbs.append(tile)
    cols = 2 if len(thumbs) > 1 else 1
    rows = (len(thumbs) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * 500, rows * 305), "#d9d9d9")
    for index, tile in enumerate(thumbs):
        sheet.paste(tile, ((index % cols) * 500, (index // cols) * 305))
    sheet.save(target)


def _cmd_render_impl(args: argparse.Namespace) -> int:
    pptx = args.pptx.resolve()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    args.work.resolve().mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    pptx_sha = sha_file(pptx)
    exe = None if os.environ.get("DECK_SOFFICE", "").lower() == "none" else (os.environ.get("DECK_SOFFICE") or shutil.which("soffice") or shutil.which("libreoffice"))
    report: dict[str, Any] = {"schema_version": "real-render-report/v1", "rendered_at": now(), "status": "running", "ok": False, "pptx": str(pptx), "pptx_sha256": pptx_sha, "renderer": exe, "visual_review_required": True, "issues": []}
    write_json(output / "render_report.json", report)
    if not exe or not Path(exe).exists():
        report.update(ok=False, error="LibreOffice/soffice unavailable; no PDF or PNG preview was produced")
        write_json(output / "render_report.json", report)
        event(output, "real_render", "failed", reason=report["error"], pptx_sha256=pptx_sha)
        raise PipelineError(report["error"])
    try:
        import fitz
    except ImportError as exc:
        report.update(ok=False, error="PyMuPDF unavailable; real PDF decoding and PNG inspection cannot be certified")
        write_json(output / "render_report.json", report)
        event(output, "real_render", "failed", reason=report["error"], pptx_sha256=pptx_sha)
        raise PipelineError(report["error"]) from exc
    from pptx import Presentation
    prs = Presentation(str(pptx))
    with tempfile.TemporaryDirectory(prefix="deck-render-", dir=args.work.resolve()) as tmp_value:
        tmp = Path(tmp_value)
        profile = tmp / "profile"
        cmd = [exe, "--headless", "--norestore", "--nolockcheck", f"-env:UserInstallation={profile.as_uri()}", "--convert-to", "pdf", "--outdir", str(tmp), str(pptx)]
        try:
            run = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=args.timeout)
        except subprocess.TimeoutExpired as exc:
            report.update(ok=False, error=f"renderer timed out after {args.timeout}s")
            write_json(output / "render_report.json", report)
            event(output, "real_render", "failed", reason=report["error"], pptx_sha256=pptx_sha)
            raise PipelineError(report["error"]) from exc
        produced = tmp / f"{pptx.stem}.pdf"
        if run.returncode or not produced.is_file() or produced.stat().st_size < 500 or not produced.read_bytes().startswith(b"%PDF-"):
            report.update(ok=False, error=f"LibreOffice export failed (exit {run.returncode})", stdout=run.stdout[-1000:], stderr=run.stderr[-1000:])
            write_json(output / "render_report.json", report)
            event(output, "real_render", "failed", reason=report["error"], pptx_sha256=pptx_sha)
            raise PipelineError(report["error"])
        pdf = output / "presentation.pdf"
        staged_pdf = output / ".presentation.rendering.pdf"
        shutil.copyfile(produced, staged_pdf)
        os.replace(staged_pdf, pdf)
    doc = fitz.open(pdf)
    preview = output / "preview"
    preview.mkdir(exist_ok=True)
    pages = []
    images = []
    rendered_fonts = set()
    if len(doc) != len(prs.slides):
        report["issues"].append({"level": "error", "code": "PAGE_COUNT", "message": f"PPTX {len(prs.slides)} slides, PDF {len(doc)} pages"})
    for index, page in enumerate(doc, 1):
        png = preview / f"slide-{index:02d}.png"
        pix = page.get_pixmap(matrix=fitz.Matrix(args.dpi / 72, args.dpi / 72), alpha=False)
        pix.save(png)
        images.append(png)
        text = page.get_text("text")
        words = page.get_text("words")
        fonts = sorted({item[3] for item in page.get_fonts()})
        rendered_fonts.update(fonts)
        from PIL import Image
        import numpy as np
        arr = np.asarray(Image.open(png).convert("RGB"))
        ink = float((arr.min(axis=2) < 235).mean())
        source_text = " ".join(shape.text for shape in prs.slides[index - 1].shapes if getattr(shape, "has_text_frame", False)) if index <= len(prs.slides) else ""
        if source_text.strip() and not text.strip():
            report["issues"].append({"level": "error", "code": "TEXT_LAYER_MISSING", "slide": index, "message": "slide has text but rendered PDF page has none"})
        if source_text.strip() and ink < 0.002:
            report["issues"].append({"level": "error", "code": "BLANK_SLIDE", "slide": index, "message": f"very low rendered ink fraction {ink:.5f}"})
        off_page = [word[4] for word in words if word[0] < -1 or word[1] < -1 or word[2] > page.rect.width + 1 or word[3] > page.rect.height + 1]
        if off_page:
            report["issues"].append({"level": "error", "code": "OFF_PAGE_TEXT", "slide": index, "message": f"rendered words leave page: {off_page[:6]}"})
        blank_words = 0
        tested = 0
        samples = []
        scale = args.dpi / 72
        for word in words[:400]:
            x0, y0 = max(0, round(word[0] * scale)), max(0, round(word[1] * scale))
            x1, y1 = min(arr.shape[1], round(word[2] * scale) + 1), min(arr.shape[0], round(word[3] * scale) + 1)
            if x1 <= x0 or y1 <= y0 or y1 - y0 < 4:
                continue
            region = arr[y0:y1, x0:x1]
            tested += 1
            if int(region.max()) - int(region.min()) < 25:
                blank_words += 1
                if len(samples) < 5:
                    samples.append(word[4])
        if tested >= 4 and blank_words / tested > 0.30:
            report["issues"].append({"level": "error", "code": "GLYPH_BLANK", "slide": index, "message": f"{blank_words}/{tested} word boxes lack visible contrast", "samples": samples})
        pages.append({"page": index, "png": str(png), "png_sha256": sha_file(png), "pdf_text_characters": len(text.strip()), "ink_fraction": round(ink, 5), "word_boxes_tested": tested, "blank_word_boxes": blank_words, "fonts": fonts})
    doc.close()
    expected_names = {f"slide-{index:02d}.png" for index in range(1, len(pages) + 1)}
    for old in preview.glob("slide-*.png"):
        if old.name not in expected_names and old.is_file():
            old.unlink()
    contact = preview / "contact-sheet.png"
    contact_sheet(images, contact)
    report.update({
        "ok": not any(issue["level"] == "error" for issue in report["issues"]),
        "status": "rendered",
        "renderer_version": command_version([exe, "--version"]), "pdf": str(pdf), "pdf_sha256": sha_file(pdf),
        "pdf_page_count": len(pages), "pptx_slide_count": len(prs.slides), "pages": pages,
        "contact_sheet": str(contact), "contact_sheet_sha256": sha_file(contact), "rendered_fonts": sorted(rendered_fonts),
        "elapsed_seconds": round(time.monotonic() - started, 2),
        "visual_review_required": True,
        "scope": "Automated pixel/text checks do not certify layout quality, template compliance, or science; inspect every PNG and record visual_review.json.",
    })
    write_json(output / "render_report.json", report)
    event(output, "real_render", "rendered" if report["ok"] else "rendered_with_errors", pptx_sha256=pptx_sha, pdf_sha256=report["pdf_sha256"], pages=len(pages), issues=len(report["issues"]))
    print(json.dumps({"pdf": str(pdf), "pages": len(pages), "technical_ok": report["ok"], "issues": len(report["issues"]), "visual_review": "required"}, ensure_ascii=False))
    return 0 if report["ok"] else 1


def cmd_render(args: argparse.Namespace) -> int:
    try:
        return _cmd_render_impl(args)
    except Exception as exc:
        output = args.output.resolve()
        output.mkdir(parents=True, exist_ok=True)
        previous = {}
        try:
            previous = read_json(output / "render_report.json") if (output / "render_report.json").exists() else {}
        except PipelineError:
            previous = {}
        report = {**previous, "ok": False, "status": "failed", "failed_at": now(), "error": f"{type(exc).__name__}: {exc}"}
        write_json(output / "render_report.json", report)
        event(output, "real_render", "failed", reason=report["error"], pptx_sha256=sha_file(args.pptx.resolve()) if args.pptx.resolve().is_file() else None)
        if isinstance(exc, PipelineError):
            raise
        raise PipelineError(f"render failed: {type(exc).__name__}: {exc}") from exc


def cmd_assemble(args: argparse.Namespace) -> int:
    """init-result + build + render in one call; stops at the first failure."""
    case = args.case.resolve()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    steps: list[str] = []
    cmd_init_result(argparse.Namespace(case=case, output=output / "result.json"))
    steps.append("init_result")
    cmd_build(argparse.Namespace(plan=args.plan, work=args.work, output=output, template=args.template, starting_deck=args.starting_deck))
    steps.append("build")
    cmd_render(argparse.Namespace(pptx=output / "presentation.pptx", work=args.work / "render", output=output, dpi=args.dpi, timeout=args.timeout))
    steps.append("render")
    event(output, "assemble", "ok", steps=steps)
    print(json.dumps({"steps": steps, "output": str(output), "pptx": str(output / "presentation.pptx")}, ensure_ascii=False))
    return 0


def pptx_readback(path: Path) -> list[dict[str, Any]]:
    from pptx import Presentation
    prs = Presentation(str(path))
    slides = []
    for index, slide in enumerate(prs.slides, 1):
        text = "\n".join(shape.text for shape in slide.shapes if getattr(shape, "has_text_frame", False))
        notes = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
        slides.append({"page": index, "partname": str(slide.part.partname), "title": slide.shapes.title.text if slide.shapes.title is not None else "", "text": text, "notes": notes, "pictures": sum(1 for shape in slide.shapes if str(shape.shape_type).startswith("PICTURE"))})
    return slides


def cmd_audit(args: argparse.Namespace) -> int:
    output = args.output.resolve()
    plan_path = args.plan.resolve()
    plan = read_json(plan_path)
    if args.template:
        plan["template"] = str(args.template.resolve())
    if args.starting_deck:
        plan["starting_deck"] = str(args.starting_deck.resolve())
    plan["_base"] = str(plan_path.parent)
    resolved = {k: v for k, v in plan.items() if not k.startswith("_")}
    resolved_plan_sha = canonical_json_sha(resolved)
    validation = validate_plan(plan, plan_path.parent)
    errors = list(validation["errors"])
    warnings = list(validation["warnings"])
    case = read_json(args.case.resolve())
    result_path = output / "result.json"
    result = read_json(result_path) if result_path.exists() else {}
    if isinstance(case, dict) and plan.get("case_id") != case.get("case_id"):
        errors.append(f"PLAN_CASE_MISMATCH: plan case_id {plan.get('case_id')!r} != case.json {case.get('case_id')!r}")
    if not isinstance(case, dict) or "output_contract" not in case:
        errors.append("case.json/output_contract unavailable")
    else:
        required = contract_skeleton(case["output_contract"])
        errors.extend("missing output_contract field: " + item for item in missing_contract_paths(result, required))
        errors.extend(contract_type_errors(result, case["output_contract"]))
        if result.get("case_id") != case.get("case_id"):
            errors.append("result.case_id differs from case.json")
    pptx = output / "presentation.pptx"
    readback = []
    if not pptx.is_file():
        errors.append("presentation.pptx missing")
    else:
        try:
            readback = pptx_readback(pptx)
            if len(readback) != len(plan.get("slides", [])):
                errors.append("final PPTX slide count differs from plan")
            final_map = {"schema_version": "page-evidence-map-final/v1", "pptx_sha256": sha_file(pptx), "read_back_at": now(), "slides": []}
            for index, sp in enumerate(plan.get("slides", []), 1):
                if index > len(readback):
                    break
                actual = readback[index - 1]
                if sp["title"] not in actual["text"]:
                    errors.append(f"page {index} planned title absent from final PPTX")
                if sp.get("action", "modify") != "keep":
                    take_id = sp.get("take_home_claim_id")
                    take_text = validation["claim_map"].get(take_id, {}).get("text", "")
                    if take_text and take_text not in actual["text"]:
                        errors.append(f"page {index} approved take-home text absent from final PPTX")
                    for item in sp.get("body", []):
                        if isinstance(item, dict) and item.get("text") not in actual["text"]:
                            errors.append(f"page {index} approved body text absent from final PPTX")
                    for update in sp.get("shape_updates", []):
                        if update.get("text") not in actual["text"]:
                            errors.append(f"page {index} approved scoped-edit text absent from final PPTX")
                    for exhibit in sp.get("exhibits", []):
                        if exhibit.get("caption") not in actual["text"]:
                            errors.append(f"page {index} exhibit caption absent from final PPTX")
                    for claim in sp.get("claims", []):
                        if claim["claim_id"] not in actual["notes"]:
                            errors.append(f"page {index} claim {claim['claim_id']} absent from final speaker notes")
                        for eid in claim.get("evidence_ids", []):
                            if eid not in actual["notes"] or eid not in actual["text"]:
                                errors.append(f"page {index} evidence {eid} missing from final visible citation or notes")
                    final_map["slides"].append({**actual, "slide_id": sp["slide_id"], "claims": sp.get("claims", []), "evidence": [validation["evidence_map"][eid] for claim in sp.get("claims", []) for eid in claim.get("evidence_ids", [])]})
                else:
                    final_map["slides"].append({**actual, "slide_id": sp["slide_id"], "claims": [], "evidence": [], "verification_scope": "untouched source slide; planned annotations not injected"})
            write_json(output / "evidence_map.final.json", final_map)
        except Exception as exc:
            errors.append(f"final PPTX readback failed: {type(exc).__name__}: {exc}")
    build = read_json(output / "build_report.json") if (output / "build_report.json").exists() else None
    if not build:
        errors.append("successful build_report.json missing")
    else:
        if not build.get("ok") or build.get("status") != "built":
            errors.append("latest build did not complete successfully")
        if build.get("resolved_plan_sha256") != resolved_plan_sha:
            errors.append("BUILD_PLAN_STALE: final plan differs from built resolved plan")
        if pptx.exists() and build.get("pptx_sha256") != sha_file(pptx):
            errors.append("BUILD_ARTIFACT_STALE: final PPTX hash differs from build report")
        if not build.get("non_target_guard", {}).get("ok", False):
            errors.append("non-target slide guard failed")
    companions: dict[str, Any] = {}
    for name in ("evidence_map.json", "qa.json", "source_inventory.json", "narrative_decisions.json", "deck_plan.resolved.json"):
        path = output / name
        if not path.is_file():
            errors.append(f"required companion missing: {name}")
            continue
        try:
            companions[name] = read_json(path)
        except PipelineError as exc:
            errors.append(f"invalid companion {name}: {exc}")
    if "deck_plan.resolved.json" in companions and canonical_json_sha(companions["deck_plan.resolved.json"]) != resolved_plan_sha:
        errors.append("deck_plan.resolved.json differs from audited plan")
    if "evidence_map.json" in companions and pptx.exists() and companions["evidence_map.json"].get("pptx_sha256") != sha_file(pptx):
        errors.append("evidence_map.json is stale")
    if "qa.json" in companions and len(companions["qa.json"].get("questions", [])) != len(plan.get("qa", [])):
        errors.append("qa.json does not cover all planned questions")
    if "source_inventory.json" in companions:
        if len(companions["source_inventory.json"].get("sources", [])) != len(plan.get("sources", [])) or len(companions["source_inventory.json"].get("coverage", [])) != len(plan.get("coverage", [])):
            errors.append("source_inventory.json does not match planned sources/coverage")
    if "narrative_decisions.json" in companions and companions["narrative_decisions.json"].get("selected") != plan.get("selected_narrative"):
        errors.append("narrative_decisions.json selected narrative differs from plan")
    notes_path = output / "speaker_notes.md"
    if not notes_path.is_file():
        errors.append("required companion missing: speaker_notes.md")
    elif readback:
        exported_notes = notes_path.read_text(encoding="utf-8")
        for index, sp in enumerate(plan.get("slides", []), 1):
            if index > len(readback):
                break
            if sp.get("action", "modify") == "keep":
                expected = readback[index - 1]["notes"] or "[保留页：原 PPT 未嵌入讲稿；本导出文件未补写。]"
            else:
                expected = notes_text(sp, validation["evidence_map"])
            if expected not in exported_notes:
                errors.append(f"speaker_notes.md differs from embedded notes on page {index}")
    changes_path = output / "changes.jsonl"
    actions: set[str] = set()
    if not changes_path.is_file():
        errors.append("required change log missing: changes.jsonl")
    else:
        try:
            for line in changes_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    actions.add(json.loads(line).get("action"))
        except (ValueError, AttributeError) as exc:
            errors.append(f"invalid changes.jsonl: {exc}")
        for required_action in ("build_editable_deck", "real_render"):
            if required_action not in actions:
                errors.append(f"changes.jsonl lacks {required_action}")
    render = read_json(output / "render_report.json") if (output / "render_report.json").exists() else None
    actual_png_hashes: dict[int, str] = {}
    if not render:
        errors.append("real render_report.json missing")
    else:
        if pptx.exists() and render.get("pptx_sha256") != sha_file(pptx):
            errors.append("RENDER_STALE: final PPTX hash differs from rendered PPTX")
        if not render.get("ok") or render.get("status") != "rendered":
            errors.append("real render has technical errors or failed")
        pdf = output / "presentation.pdf"
        if not pdf.is_file():
            errors.append("rendered presentation.pdf missing")
        elif render.get("pdf_sha256") != sha_file(pdf):
            errors.append("RENDER_PDF_STALE: PDF hash differs from render report")
        for page in render.get("pages", []):
            number = page.get("page")
            png = Path(page.get("png", ""))
            if not png.is_file():
                errors.append(f"rendered PNG missing for page {number}")
                continue
            actual = sha_file(png)
            actual_png_hashes[number] = actual
            if page.get("png_sha256") != actual:
                errors.append(f"RENDER_PNG_STALE: page {number} PNG hash differs from report")
        if len(render.get("pages", [])) != len(readback):
            errors.append("render report does not cover every final slide")
        contact_value = render.get("contact_sheet")
        if not contact_value or not Path(contact_value).is_file():
            errors.append("rendered contact sheet missing")
        else:
            contact = Path(contact_value)
            if render.get("contact_sheet_sha256") != sha_file(contact):
                errors.append("CONTACT_SHEET_STALE: contact sheet hash differs from render report")
            try:
                from PIL import Image
                with Image.open(contact) as image:
                    if image.format != "PNG":
                        raise ValueError("not PNG")
                    image.verify()
            except Exception as exc:
                errors.append(f"invalid contact-sheet.png: {exc}")
        expected_preview_names = {f"slide-{page.get('page'):02d}.png" for page in render.get("pages", [])}
        actual_preview_names = {path.name for path in (output / "preview").glob("slide-*.png")} if (output / "preview").is_dir() else set()
        if actual_preview_names != expected_preview_names:
            errors.append(f"preview set differs from final render: missing={sorted(expected_preview_names - actual_preview_names)}, extra={sorted(actual_preview_names - expected_preview_names)}")
        for issue in render.get("issues", []):
            if issue.get("level") == "error":
                errors.append(f"render {issue.get('code')} page {issue.get('slide')}: {issue.get('message')}")
    review_path = output / "visual_review.json"
    review = read_json(review_path) if review_path.exists() else None
    if not review:
        errors.append("VISUAL_REVIEW_MISSING: inspect every final PNG and record page-specific observations")
    else:
        if review.get("pptx_sha256") != (sha_file(pptx) if pptx.exists() else None):
            errors.append("visual review hash is stale")
        pages = review.get("pages", [])
        if len(pages) != len(readback):
            errors.append("visual review must cover every final slide")
        for index, page in enumerate(pages, 1):
            if page.get("page") != index:
                errors.append(f"visual review page sequence mismatch at {index}")
            if page.get("status") not in {"pass", "fail"}:
                errors.append(f"visual review page {index} status must be pass or fail after fixes")
            if len(str(page.get("observation", "")).strip()) < 12:
                errors.append(f"visual review page {index} lacks specific observation")
            expected = actual_png_hashes.get(index)
            if not expected or page.get("png_sha256") != expected:
                errors.append(f"visual review page {index} PNG hash is stale or does not match actual file")
            if page.get("status") == "fail":
                errors.append(f"visual review page {index} remains failed: {page.get('observation')}")
    if errors and str(result.get("status", result.get("state", "partial"))).lower() in {"complete", "completed", "success", "ready", "ok"}:
        errors.append("result.json claims completion while audit errors remain")
    report = {
        "schema_version": "deck-audit/v1", "audited_at": now(), "technical_pass": not errors,
        "errors": errors, "warnings": warnings, "timing": validation["timing"],
        "pptx_sha256": sha_file(pptx) if pptx.exists() else None,
        "pdf_sha256": sha_file(output / "presentation.pdf") if (output / "presentation.pdf").exists() else None,
        "science_certification": "not performed by this script; agent must verify source meaning and claim strength",
        "visual_certification": "recorded separately by agent; presence of JSON alone is not machine proof of viewing",
        "result_status_recommendation": "complete_candidate" if not errors else "partial",
    }
    write_json(output / "audit_report.json", report)
    event(output, "final_audit", "technical_pass" if not errors else "partial", error_count=len(errors), warning_count=len(warnings), pptx_sha256=report["pptx_sha256"])
    print(json.dumps({"technical_pass": not errors, "errors": len(errors), "warnings": len(warnings), "report": str(output / "audit_report.json")}, ensure_ascii=False, indent=2))
    return 1 if errors else 0


def cmd_self_test(args: argparse.Namespace) -> int:
    # Synthetic packaging tests only; no scientific or visual pass is asserted.
    from pptx import Presentation
    root = args.out.resolve()
    root.mkdir(parents=True, exist_ok=True)
    template = root / "synthetic-template.pptx"
    Presentation().save(template)
    plan_path = Path(__file__).resolve().parents[1] / "examples" / "minimal" / "plan.json"
    plan = read_json(plan_path)
    source = plan_path.parent / "source.md"
    plan["template"] = str(template)
    plan["sources"][0]["path"] = str(source)
    plan["sources"][0]["sha256"] = sha_file(source)
    test_plan = root / "synthetic-plan.json"
    write_json(test_plan, plan)
    output = root / "output"
    built = cmd_build(argparse.Namespace(plan=test_plan, template=None, starting_deck=None, output=output, work=root / "work"))
    validation = validate_plan(plan, test_plan.parent)

    bad = copy.deepcopy(plan)
    bad["slides"][0]["claims"][0]["evidence_ids"] = ["E-DOES-NOT-EXIST"]
    bad_report = validate_plan(bad, test_plan.parent, check_files=False)
    invalid_evidence_ok = any("unknown evidence" in error for error in bad_report["errors"])
    mismatch = copy.deepcopy(plan)
    mismatch["slides"][1]["body"][0]["text"] = "这条可见正文与所绑定 claim 不一致。"
    mismatch_report = validate_plan(mismatch, test_plan.parent, check_files=False)
    body_mismatch_ok = any("body text differs" in error for error in mismatch_report["errors"])
    bad_title = copy.deepcopy(plan)
    bad_title["slides"][1].pop("title_claim_id", None)
    bad_title_report = validate_plan(bad_title, test_plan.parent, check_files=False)
    unbound_title_ok = any("title_claim_id is required" in error for error in bad_title_report["errors"])
    string_case = root / "string-change-contract.json"
    write_json(string_case, {"case_id": "SYNTHETIC-STRING-CONTRACT", "output_contract": {"properties": {"status": {"type": "string"}, "change_records": {"type": "string"}}}})
    string_result_path = root / "string-contract-result.json"
    cmd_init_result(argparse.Namespace(case=string_case, output=string_result_path))
    string_contract_ok = read_json(string_result_path).get("change_records") == "changes.jsonl"

    starting = root / "synthetic-starting-deck.pptx"
    prs = Presentation()
    for title in ("保留页一", "待修改页", "保留页三"):
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = title
        body_shape(slide, None).text_frame.text = "原始合成内容"
    prs.save(starting)
    scoped = copy.deepcopy(plan)
    scoped["mode"] = "scoped_edit"
    scoped.pop("template", None)
    scoped["starting_deck"] = str(starting)
    scoped["allow_structure_changes"] = False
    scoped["slides"][0] = {"slide_id": "S01", "action": "keep", "source_index": 1, "title": "保留页一", "delivery": "main", "planned_seconds": 20, "claims": [], "body": [], "notes": {}, "exhibits": []}
    scoped["slides"][1]["action"] = "modify"
    scoped["slides"][1]["source_index"] = 2
    scoped["slides"][2] = {"slide_id": "S03", "action": "keep", "source_index": 3, "title": "保留页三", "delivery": "main", "planned_seconds": 80, "claims": [], "body": [], "notes": {}, "exhibits": []}
    scoped_path = root / "synthetic-scoped-plan.json"
    write_json(scoped_path, scoped)
    scoped_output = root / "scoped-output"
    scoped_built = cmd_build(argparse.Namespace(plan=scoped_path, template=None, starting_deck=None, output=scoped_output, work=root / "scoped-work"))
    scoped_report = read_json(scoped_output / "build_report.json")
    scoped_guard_ok = bool(scoped_report.get("non_target_guard", {}).get("ok"))
    scoped_notes = (scoped_output / "speaker_notes.md").read_text(encoding="utf-8")
    kept_notes_honest = "[保留页：原 PPT 未嵌入讲稿；本导出文件未补写。]" in scoped_notes

    before = non_target_before(starting, [1, 3])
    mutated = root / "synthetic-mutated-kept-slide.pptx"
    with zipfile.ZipFile(starting) as source_zip, zipfile.ZipFile(mutated, "w") as target_zip:
        for info in source_zip.infolist():
            data = source_zip.read(info.filename)
            if info.filename == "ppt/slides/slide1.xml":
                data = data.replace("保留页一".encode("utf-8"), "被篡改页".encode("utf-8"))
            target_zip.writestr(info, data)
    mutation_detected = not non_target_after(mutated, before)["ok"]

    integration: dict[str, Any] = {"requested": bool(args.render)}
    if args.render:
        case_path = root / "synthetic-case.json"
        write_json(case_path, {"case_id": plan["case_id"], "output_contract": {"properties": {
            "status": {"type": "string"}, "editable_presentation": {"type": "string"}, "rendered_pdf": {"type": "string"},
            "sources": {"type": "array"}, "uncertainty": {"type": "array"}, "change_records": {"type": "array"}
        }}})
        cmd_init_result(argparse.Namespace(case=case_path, output=output / "result.json"))
        render_exit = cmd_render(argparse.Namespace(pptx=output / "presentation.pptx", work=root / "render-work", output=output, dpi=100, timeout=150))
        audit_args = argparse.Namespace(case=case_path, plan=test_plan, template=None, starting_deck=None, output=output)
        audit_exit = cmd_audit(audit_args)
        first_audit = read_json(output / "audit_report.json")
        visual_gate_ok = len(first_audit["errors"]) == 1 and "VISUAL_REVIEW_MISSING" in first_audit["errors"][0]
        wrong_plan = copy.deepcopy(plan)
        wrong_plan["case_id"] = "WRONG-SYNTHETIC-CASE"
        wrong_plan_path = root / "wrong-case-plan.json"
        write_json(wrong_plan_path, wrong_plan)
        wrong_exit = cmd_audit(argparse.Namespace(case=case_path, plan=wrong_plan_path, template=None, starting_deck=None, output=output))
        wrong_audit = read_json(output / "audit_report.json")
        case_mismatch_detected = any("PLAN_CASE_MISMATCH" in error for error in wrong_audit["errors"])
        qa_path = output / "qa.json"
        qa_backup = output / "qa.json.selftest-backup"
        os.replace(qa_path, qa_backup)
        missing_exit = cmd_audit(audit_args)
        missing_audit = read_json(output / "audit_report.json")
        os.replace(qa_backup, qa_path)
        missing_companion_detected = any("required companion missing: qa.json" in error for error in missing_audit["errors"])
        # Deliberately corrupt only this synthetic test PDF; a stale artifact must fail.
        (output / "presentation.pdf").write_bytes(b"deliberately corrupt synthetic test artifact")
        corrupt_exit = cmd_audit(audit_args)
        corrupt_audit = read_json(output / "audit_report.json")
        corrupt_pdf_detected = any("RENDER_PDF_STALE" in error for error in corrupt_audit["errors"])
        integration.update(render_exit=render_exit, audit_without_visual_review_rejected=audit_exit != 0 and visual_gate_ok, wrong_case_rejected=wrong_exit != 0 and case_mismatch_detected, missing_companion_rejected=missing_exit != 0 and missing_companion_detected, corrupt_pdf_rejected=corrupt_exit != 0 and corrupt_pdf_detected, visual_quality_claim=False)
    checks = {
        "generate_build": built == 0 and not validation["errors"],
        "unknown_evidence_rejected": invalid_evidence_ok,
        "body_claim_mismatch_rejected": body_mismatch_ok,
        "unbound_title_rejected": unbound_title_ok,
        "string_change_record_contract_initialized": string_contract_ok,
        "scoped_edit_build": scoped_built == 0,
        "non_target_guard_passed_for_untouched_slides": scoped_guard_ok,
        "kept_slide_mutation_detected": mutation_detected,
        "kept_notes_read_back_honestly": kept_notes_honest,
    }
    if args.render:
        checks.update(render_technical_success=integration.get("render_exit") == 0, audit_requires_visual_review=bool(integration.get("audit_without_visual_review_rejected")), wrong_case_rejected=bool(integration.get("wrong_case_rejected")), missing_companion_rejected=bool(integration.get("missing_companion_rejected")), corrupt_pdf_detected=bool(integration.get("corrupt_pdf_rejected")))
    report = {"synthetic_example": True, "checks": checks, "validation_warnings": validation["warnings"], "integration": integration, "visual_review": "not performed; no quality claim"}
    write_json(root / "self_test_report.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if all(checks.values()) else 1


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    probe = sub.add_parser("probe")
    probe.add_argument("--input", type=Path, required=True); probe.add_argument("--work", type=Path, required=True); probe.add_argument("--output", type=Path, required=True); probe.set_defaults(func=cmd_probe)
    init = sub.add_parser("init-result")
    init.add_argument("--case", type=Path, required=True); init.add_argument("--output", type=Path, required=True); init.set_defaults(func=cmd_init_result)
    finalize = sub.add_parser("finalize-result")
    finalize.add_argument("--case", type=Path, required=True); finalize.add_argument("--output", type=Path, required=True); finalize.add_argument("--status", choices=["partial", "failed", "complete_candidate"], required=True); finalize.set_defaults(func=cmd_finalize_result)
    assemble = sub.add_parser("assemble")
    assemble.add_argument("--case", type=Path, required=True); assemble.add_argument("--plan", type=Path, required=True); assemble.add_argument("--work", type=Path, required=True); assemble.add_argument("--output", type=Path, required=True); assemble.add_argument("--template", type=Path); assemble.add_argument("--starting-deck", type=Path); assemble.add_argument("--dpi", type=int, default=100); assemble.add_argument("--timeout", type=int, default=150); assemble.set_defaults(func=cmd_assemble)
    extract = sub.add_parser("extract-pdf")
    extract.add_argument("--pdf", type=Path, required=True); extract.add_argument("--out", type=Path, required=True); extract.add_argument("--images", action="store_true"); extract.add_argument("--dpi", type=int, default=130); extract.add_argument("--timeout", type=int, default=150); extract.set_defaults(func=cmd_extract_pdf)
    validate = sub.add_parser("validate-plan")
    validate.add_argument("--plan", type=Path, required=True); validate.add_argument("--template", type=Path); validate.add_argument("--starting-deck", type=Path); validate.add_argument("--report", type=Path); validate.add_argument("--no-file-checks", action="store_true"); validate.set_defaults(func=cmd_validate_plan)
    build = sub.add_parser("build")
    build.add_argument("--plan", type=Path, required=True); build.add_argument("--template", type=Path); build.add_argument("--starting-deck", type=Path); build.add_argument("--work", type=Path, required=True); build.add_argument("--output", type=Path, required=True); build.set_defaults(func=cmd_build)
    render = sub.add_parser("render")
    render.add_argument("--pptx", type=Path, required=True); render.add_argument("--work", type=Path, required=True); render.add_argument("--output", type=Path, required=True); render.add_argument("--dpi", type=int, default=120); render.add_argument("--timeout", type=int, default=150); render.set_defaults(func=cmd_render)
    audit = sub.add_parser("audit")
    audit.add_argument("--case", type=Path, required=True); audit.add_argument("--plan", type=Path, required=True); audit.add_argument("--template", type=Path); audit.add_argument("--starting-deck", type=Path); audit.add_argument("--output", type=Path, required=True); audit.set_defaults(func=cmd_audit)
    test = sub.add_parser("self-test")
    test.add_argument("--out", type=Path, required=True); test.add_argument("--render", action="store_true", help="also run real LibreOffice export and audit failure gates"); test.set_defaults(func=cmd_self_test)
    return p


def main() -> int:
    args = parser().parse_args()
    try:
        return int(args.func(args))
    except PipelineError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, ET.ParseError, zipfile.BadZipFile) as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
