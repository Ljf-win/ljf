#!/usr/bin/env python3
"""Deterministic evidence, OOXML and real-render helpers for academic-slide-evidence.

This program never authors scientific claims. It validates and audits the Agent-authored
page plan and the actual files. Runtime artifacts belong outside the Skill directory.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import zipfile
from typing import Any, Iterable
from xml.etree import ElementTree as ET

SCHEMA_VERSION = "academic-slide-evidence/v1"
EMU_PER_INCH = 914400
GENERIC_TITLES = {
    "results", "result", "methods", "method", "discussion", "conclusion",
    "introduction", "background", "analysis", "experiment", "experiments",
    "研究背景", "研究问题", "研究方法", "方法", "实验", "实验结果", "结果",
    "讨论", "结论", "总结", "研究内容", "结果与分析", "数据分析",
}


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def json_dump(path: str | Path, value: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + f".tmp-{os.getpid()}")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, target)


def json_load(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def norm(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = text.replace("-\n", "").replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", text).strip()


def resolve_path(base: str | Path, value: str | Path) -> Path:
    path = Path(value).expanduser()
    return path.resolve() if path.is_absolute() else (Path(base) / path).resolve()


def run_command(command: list[str], timeout: int = 180) -> dict[str, Any]:
    started = time.monotonic()
    try:
        completed = subprocess.run(command, text=True, capture_output=True, timeout=timeout)
        return {
            "command": command,
            "returncode": completed.returncode,
            "stdout": completed.stdout[-12000:],
            "stderr": completed.stderr[-12000:],
            "seconds": round(time.monotonic() - started, 3),
        }
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"command": command, "returncode": None, "error": str(exc),
                "seconds": round(time.monotonic() - started, 3)}


def page_ranges(value: str) -> list[int]:
    pages: set[int] = set()
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            first, last = part.split("-", 1)
            start, end = int(first), int(last)
            if start < 1 or end < start:
                raise ValueError(f"Invalid page range: {part}")
            pages.update(range(start, end + 1))
        else:
            if int(part) < 1:
                raise ValueError("PDF pages are one-based")
            pages.add(int(part))
    return sorted(pages)


def source_text_from_pptx(path: Path) -> list[str]:
    try:
        from pptx import Presentation
        presentation = Presentation(str(path))
        pages = []
        for slide in presentation.slides:
            texts = []
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False):
                    texts.append(shape.text)
                if getattr(shape, "has_table", False):
                    texts.extend(cell.text for row in shape.table.rows for cell in row.cells)
            pages.append("\n".join(texts))
        return pages
    except Exception as exc:
        raise RuntimeError(f"Cannot extract PPTX text: {path}: {exc}") from exc


def source_text_from_docx(path: Path) -> list[str]:
    try:
        with zipfile.ZipFile(path) as archive:
            root = ET.fromstring(archive.read("word/document.xml"))
        paragraphs = []
        for para in root.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"):
            text = "".join(node.text or "" for node in para.iter(
                "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"))
            if text:
                paragraphs.append(text)
        return ["\n".join(paragraphs)]
    except Exception as exc:
        raise RuntimeError(f"Cannot extract DOCX text: {path}: {exc}") from exc


def extract_pdf(path: Path, destination: Path, timeout: int = 240) -> dict[str, Any]:
    executable = shutil.which("pdftotext")
    if not executable:
        return {"status": "unavailable", "error": "pdftotext was not found; use the declared OCR/PDF tool and retain its real output"}
    destination.parent.mkdir(parents=True, exist_ok=True)
    result = run_command([executable, "-layout", str(path), str(destination)], timeout=timeout)
    if result["returncode"] != 0 or not destination.exists():
        return {"status": "failed", "error": result.get("stderr") or result.get("error") or "PDF extraction failed"}
    text = destination.read_text(encoding="utf-8", errors="replace")
    pages = text.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    return {"status": "ok", "text_path": str(destination), "page_count": len(pages),
            "nonempty_pages": sum(bool(page.strip()) for page in pages), "command": result["command"]}


def inspect_presentation(path: str | Path) -> dict[str, Any]:
    deck = Path(path).resolve()
    report: dict[str, Any] = {"file": str(deck), "sha256": sha256_file(deck), "inspected_at": utc_now()}
    try:
        from pptx import Presentation
        from pptx.enum.shapes import MSO_SHAPE_TYPE
        presentation = Presentation(str(deck))
        report.update({
            "status": "ok", "slide_width_emu": presentation.slide_width,
            "slide_height_emu": presentation.slide_height,
            "slide_count": len(presentation.slides), "masters": [], "slides": [],
        })
        for master_index, master in enumerate(presentation.slide_masters):
            item = {"master_index": master_index, "partname": str(master.part.partname), "layouts": []}
            for layout_index, layout in enumerate(master.slide_layouts):
                item["layouts"].append({
                    "layout_index": layout_index, "name": layout.name, "partname": str(layout.part.partname),
                    "placeholders": [placeholder_record(shape) for shape in layout.placeholders],
                })
            report["masters"].append(item)
        for index, slide in enumerate(presentation.slides, 1):
            notes = ""
            if getattr(slide, "has_notes_slide", False):
                try:
                    notes = slide.notes_slide.notes_text_frame.text
                except Exception:
                    notes = ""
            native_tables = sum(bool(getattr(shape, "has_table", False)) for shape in slide.shapes)
            native_charts = sum(bool(getattr(shape, "has_chart", False)) for shape in slide.shapes)
            report["slides"].append({
                "slide_number": index, "layout_name": slide.slide_layout.name,
                "layout_partname": str(slide.slide_layout.part.partname),
                "master_partname": str(slide.slide_layout.slide_master.part.partname),
                "shape_count": len(slide.shapes), "native_table_count": native_tables,
                "native_chart_count": native_charts,
                "placeholders": [placeholder_record(shape) for shape in slide.placeholders],
                "notes_nonempty": bool(norm(notes)), "notes_characters": len(notes),
                "title": norm(slide.shapes.title.text) if slide.shapes.title is not None else "",
                "object_types": [str(shape.shape_type) for shape in slide.shapes],
            })
    except Exception as exc:
        report.update({"status": "failed", "error": f"python-pptx inspection failed: {exc}"})
    try:
        with zipfile.ZipFile(deck) as archive:
            names = set(archive.namelist())
            report["package_test"] = archive.testzip() or "ok"
            report["relationship_chains"] = []
            for slide_number in range(1, report.get("slide_count", 0) + 1):
                rel_name = f"ppt/slides/_rels/slide{slide_number}.xml.rels"
                chain = {"slide_number": slide_number, "layout_target": None}
                if rel_name in names:
                    rel_root = ET.fromstring(archive.read(rel_name))
                    for rel in rel_root:
                        if (rel.attrib.get("Type") or "").endswith("/slideLayout"):
                            chain["layout_target"] = rel.attrib.get("Target")
                report["relationship_chains"].append(chain)
            protected = {}
            for prefix, label in (("ppt/slideMasters/", "masters"), ("ppt/slideLayouts/", "layouts"), ("ppt/theme/", "themes")):
                protected[label] = {
                    name: hashlib.sha256(archive.read(name)).hexdigest()
                    for name in sorted(names) if name.startswith(prefix) and name.endswith(".xml")
                }
            report["protected_part_sha256"] = protected
    except Exception as exc:
        report["package_test"] = "failed"
        report["package_error"] = str(exc)
    return report


def placeholder_record(shape: Any) -> dict[str, Any]:
    fmt = shape.placeholder_format
    return {
        "idx": fmt.idx, "type": str(fmt.type), "name": shape.name,
        "left": int(shape.left), "top": int(shape.top), "width": int(shape.width), "height": int(shape.height),
        "text": norm(shape.text)[:300] if getattr(shape, "has_text_frame", False) else "",
    }


def command_probe(args: argparse.Namespace) -> int:
    input_dir = Path(args.input_dir).resolve()
    work_dir = Path(args.work_dir).resolve()
    output_dir = Path(args.output_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    case_path = input_dir / "case.json"
    task_path = input_dir / "task.md"
    material_path = input_dir / "material.json"
    workorder_path = input_dir / "artifacts" / "slide-workorder.json"
    case = json_load(case_path) if case_path.exists() else {}
    task = task_path.read_text(encoding="utf-8") if task_path.exists() else ""
    material = json_load(material_path) if material_path.exists() else {}
    workorder = json_load(workorder_path) if workorder_path.exists() else {}
    case_id = case.get("case_id", case.get("id", ""))
    inventory: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION, "created_at": utc_now(), "case_id": case_id,
        "input_dir": str(input_dir), "case_file_present": case_path.exists(), "task_file_present": task_path.exists(),
        "material_file_present": material_path.exists(), "workorder_file_present": workorder_path.exists(),
        "material_top_level_keys": sorted(material.keys()) if isinstance(material, dict) else [],
        "workorder_operations": workorder.get("operations") if isinstance(workorder, dict) else None,
        "output_contract": case.get("output_contract"), "files": [], "pdf_extractions": {}, "tools": {}, "fonts": [],
        "warnings": [],
    }
    if not case_path.exists() or not task_path.exists():
        inventory["warnings"].append("case.json and task.md must both be read; at least one is absent")
    for executable in ("pdftotext", "pdftoppm", "pdfinfo", "pdffonts", "libreoffice", "soffice", "fc-list", "fc-match", "tesseract", "ocrmypdf"):
        path = shutil.which(executable)
        inventory["tools"][executable] = {"path": path, "available": bool(path)}
    for module in ("pptx", "fitz", "PIL", "lxml", "jsonschema"):
        try:
            imported = __import__(module)
            inventory["tools"]["python:" + module] = {"available": True, "version": str(getattr(imported, "__version__", "unknown"))}
        except Exception as exc:
            inventory["tools"]["python:" + module] = {"available": False, "error": str(exc)}
    fc_list = shutil.which("fc-list")
    if fc_list:
        result = run_command([fc_list, ":", "family"], timeout=30)
        families = set()
        for line in result.get("stdout", "").splitlines():
            families.update(part.strip() for part in line.split(",") if part.strip())
        inventory["fonts"] = sorted(families)
    for source in sorted(p for p in input_dir.rglob("*") if p.is_file()):
        record: dict[str, Any] = {"path": str(source), "relative_path": str(source.relative_to(input_dir)),
                                  "bytes": source.stat().st_size, "sha256": sha256_file(source)}
        suffix = source.suffix.lower()
        if suffix in (".pptx", ".pptm"):
            record["presentation_inspection"] = inspect_presentation(source)
        record["role_hint"] = ("case" if source.name == "case.json" else "task" if source.name == "task.md" else
                               "material" if source.name == "material.json" else
                               "workorder" if source.relative_to(input_dir).as_posix() == "artifacts/slide-workorder.json" else
                               "paper_or_material" if suffix == ".pdf" else "presentation" if suffix in (".pptx", ".pptm") else "resource")
        inventory["files"].append(record)
        if suffix == ".pdf":
            extraction_path = work_dir / "sources" / f"{source.stem}-{record['sha256'][:10]}.txt"
            extraction = extract_pdf(source, extraction_path)
            inventory["pdf_extractions"][str(source)] = extraction
            if extraction.get("status") != "ok" or extraction.get("nonempty_pages", 0) == 0:
                inventory["warnings"].append(f"PDF requires visual/OCR handling or failed extraction: {source}")
    inventory["case_top_level_keys"] = sorted(case.keys())
    inventory["task_characters"] = len(task)
    json_dump(work_dir / "inventory.json", inventory)
    print(json.dumps({"status": "ok", "inventory": str(work_dir / "inventory.json"),
                      "files": len(inventory["files"]), "warnings": inventory["warnings"]}, ensure_ascii=False))
    return 0


def command_render_pdf(args: argparse.Namespace) -> int:
    pdf = Path(args.pdf).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    pages = page_ranges(args.pages)
    outputs = []
    try:
        import fitz
        document = fitz.open(pdf)
        for page_number in pages:
            if page_number > len(document):
                raise ValueError(f"Page {page_number} exceeds PDF page count {len(document)}")
            page = document[page_number - 1]
            target = out_dir / f"page-{page_number:03d}.png"
            page.get_pixmap(dpi=args.dpi, alpha=False).save(target)
            outputs.append(str(target))
        document.close()
        backend = "PyMuPDF"
    except ImportError:
        executable = shutil.which("pdftoppm")
        if not executable:
            raise RuntimeError("Neither PyMuPDF nor pdftoppm is available")
        for page_number in pages:
            prefix = out_dir / f"page-{page_number:03d}"
            result = run_command([executable, "-f", str(page_number), "-l", str(page_number), "-singlefile",
                                  "-r", str(args.dpi), "-png", str(pdf), str(prefix)])
            if result["returncode"] != 0:
                raise RuntimeError(result.get("stderr") or result.get("error"))
            outputs.append(str(prefix) + ".png")
        backend = "pdftoppm"
    manifest = {"source_pdf": str(pdf), "source_sha256": sha256_file(pdf), "dpi": args.dpi,
                "backend": backend, "outputs": outputs, "created_at": utc_now()}
    json_dump(out_dir / "render_manifest.json", manifest)
    print(json.dumps(manifest, ensure_ascii=False))
    return 0


def command_crop_pdf(args: argparse.Namespace) -> int:
    pdf = Path(args.pdf).resolve()
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    if args.page < 1:
        raise ValueError("PDF page is one-based")
    bbox = [float(item) for item in args.bbox.split(",")]
    if len(bbox) != 4 or bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
        raise ValueError("bbox must be x0,y0,x1,y1 with positive area")
    try:
        import fitz
        document = fitz.open(pdf)
        page = document[args.page - 1]
        rect = page.rect
        clip = fitz.Rect(bbox)
        if args.units == "normalized":
            if not all(0 <= item <= 1 for item in bbox):
                raise ValueError("Normalized bbox values must be within [0,1]")
            clip = fitz.Rect(rect.x0 + bbox[0] * rect.width, rect.y0 + bbox[1] * rect.height,
                             rect.x0 + bbox[2] * rect.width, rect.y0 + bbox[3] * rect.height)
        clip = clip & rect
        if clip.is_empty:
            raise ValueError("Crop does not intersect the PDF page")
        page.get_pixmap(dpi=args.dpi, clip=clip, alpha=False).save(output)
        actual_bbox = [clip.x0, clip.y0, clip.x1, clip.y1]
        document.close()
        backend = "PyMuPDF"
    except ImportError:
        if args.units != "normalized":
            raise RuntimeError("Point-coordinate crop fallback requires PyMuPDF; use normalized bbox with pdftoppm/Pillow")
        from PIL import Image
        temporary = Path(tempfile.mkdtemp(prefix="slideflow-crop-"))
        try:
            executable = shutil.which("pdftoppm")
            if not executable:
                raise RuntimeError("Neither PyMuPDF nor pdftoppm is available")
            prefix = temporary / "page"
            result = run_command([executable, "-f", str(args.page), "-l", str(args.page), "-singlefile",
                                  "-r", str(args.dpi), "-png", str(pdf), str(prefix)])
            if result["returncode"] != 0:
                raise RuntimeError(result.get("stderr") or result.get("error"))
            with Image.open(str(prefix) + ".png") as image:
                width, height = image.size
                crop_box = (round(bbox[0] * width), round(bbox[1] * height), round(bbox[2] * width), round(bbox[3] * height))
                image.crop(crop_box).save(output)
            actual_bbox = bbox
        finally:
            shutil.rmtree(temporary, ignore_errors=True)
        backend = "pdftoppm+Pillow"
    sidecar = output.with_suffix(output.suffix + ".json")
    json_dump(sidecar, {"source_pdf": str(pdf), "source_sha256": sha256_file(pdf), "page": args.page,
                        "bbox_input": bbox, "units": args.units, "actual_bbox": actual_bbox, "dpi": args.dpi,
                        "backend": backend, "created_at": utc_now(), "note": "Crop only; no claim validation is implied"})
    print(json.dumps({"status": "ok", "output": str(output), "sidecar": str(sidecar)}, ensure_ascii=False))
    return 0


def evidence_text(evidence: dict[str, Any], plan_dir: Path, input_dir: Path, inventory: dict[str, Any]) -> tuple[str, str | None]:
    source_value = evidence.get("source_file", "")
    candidates = [resolve_path(plan_dir, source_value), resolve_path(input_dir, source_value), Path(source_value).resolve()]
    source = next((candidate for candidate in candidates if candidate.exists()), candidates[0])
    extraction_override = evidence.get("text_extraction")
    if extraction_override:
        extraction_path = resolve_path(plan_dir, extraction_override)
        if not extraction_path.exists():
            return "", f"Declared text_extraction does not exist: {extraction_path}"
        text = extraction_path.read_text(encoding="utf-8", errors="replace")
        pages = text.split("\f")
        page = int(evidence.get("page", 1))
        return (pages[page - 1] if 0 < page <= len(pages) else ""), None
    suffix = source.suffix.lower()
    if suffix == ".pdf":
        extraction = inventory.get("pdf_extractions", {}).get(str(source))
        if not extraction:
            matches = [item for key, item in inventory.get("pdf_extractions", {}).items()
                       if Path(key).name == source.name]
            extraction = matches[0] if len(matches) == 1 else None
        if not extraction or extraction.get("status") != "ok":
            return "", f"No successful PDF extraction for {source}; use a genuine OCR/PDF extraction and declare text_extraction"
        text_path = Path(extraction["text_path"])
        pages = text_path.read_text(encoding="utf-8", errors="replace").split("\f")
    elif suffix == ".pptx":
        pages = source_text_from_pptx(source)
    elif suffix == ".docx":
        pages = source_text_from_docx(source)
    elif suffix in (".txt", ".md", ".csv", ".json", ".yaml", ".yml", ".tsv"):
        pages = source.read_text(encoding="utf-8", errors="replace").split("\f")
    else:
        return "", f"Unsupported evidence text source: {source}"
    page = int(evidence.get("page", 1))
    if page < 1 or page > len(pages):
        return "", f"Evidence page {page} outside 1..{len(pages)} for {source}"
    return pages[page - 1], None


NUMERIC_RE = re.compile(
    r"(?<![\w.])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+\.\d+|\d+%|"
    r"\d+(?:\.\d+)?\s?(?:nm|mm|cm|km|ms|min|mM|µM|μM|eV|keV|MeV|GeV|kPa|MPa|GPa|kHz|MHz|GHz|mA|mV|kW|kJ|mol|Hz|Pa|m|K|V|A|W|J|s|h))(?![\w.])",
    re.IGNORECASE,
)


def numeric_tokens(text: str) -> list[str]:
    return [norm(match.group(0)).replace(" ", "") for match in NUMERIC_RE.finditer(text)]


def numeric_in_text(token: str, text: str) -> bool:
    normalized = norm(text).replace(" ", "")
    alternatives = {token, token.replace(",", ""), token.replace("%", " %"), token.replace("%", "％")}
    expanded = set(alternatives)
    for item in list(alternatives):
        match = re.match(r"^([-+]?(?:\d+(?:\.\d+)?))([A-Za-zµμ]+)$", item)
        if match:
            expanded.add(match.group(1) + " " + match.group(2))
    return any(norm(candidate).replace(" ", "") in normalized.replace("％", "%") for candidate in expanded)


def iter_claim_objects(slide: dict[str, Any]) -> Iterable[tuple[str, dict[str, Any]]]:
    for index, bullet in enumerate(slide.get("bullets", [])):
        yield f"bullets[{index}]", bullet
    for block_name, block in slide.get("placeholder_text", {}).items():
        values = block if isinstance(block, list) else [block]
        for index, value in enumerate(values):
            if isinstance(value, dict):
                yield f"placeholder_text.{block_name}[{index}]", value
    for kind in ("visuals", "tables", "charts"):
        for index, item in enumerate(slide.get(kind, [])):
            yield f"{kind}[{index}]", item


def validate_plan_document(plan: dict[str, Any], plan_dir: Path, input_dir: Path,
                           inventory: dict[str, Any], required_slides: int | None = None,
                           strict_editorial: bool = False) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    slides = plan.get("slides")
    if not isinstance(slides, list) or not slides:
        return {"status": "failed", "errors": ["plan.slides must be a nonempty array"], "warnings": warnings}
    if required_slides is not None and len(slides) != required_slides:
        errors.append(f"Slide count {len(slides)} != required {required_slides}")
    schema_path = Path(__file__).resolve().parent.parent / "assets" / "slide_plan.schema.json"
    schema_error = None
    if schema_path.exists():
        try:
            import jsonschema
            jsonschema.Draft202012Validator(json_load(schema_path)).validate(plan)
        except ImportError:
            warnings.append("jsonschema unavailable; deterministic semantic checks still executed")
        except Exception as exc:
            schema_error = str(exc).split("\n")[0]
            errors.append("JSON Schema: " + schema_error)
    total_seconds = 0.0
    evidence_coverage = 0
    claim_count = 0
    for slide_index, slide in enumerate(slides, 1):
        prefix = f"slide[{slide_index}]"
        if not norm(slide.get("slide_id")):
            errors.append(prefix + ".slide_id is required")
        role = slide.get("role", "content")
        title = norm(slide.get("title"))
        if not title:
            errors.append(prefix + ".title is required")
        if role not in ("cover", "agenda", "section", "closing", "qa", "references"):
            if title.lower() in GENERIC_TITLES:
                (errors if strict_editorial else warnings).append(prefix + " has a generic label rather than an action title")
            if len(title) < 8:
                warnings.append(prefix + " title is too short to expose a page-level claim")
        duration = slide.get("duration_seconds")
        if not isinstance(duration, (int, float)) or duration <= 0:
            errors.append(prefix + ".duration_seconds must be positive")
        else:
            total_seconds += float(duration)
        if not norm(slide.get("notes")):
            errors.append(prefix + " has no speaker notes/talk track")
        evidence_list = slide.get("evidence", [])
        evidence_by_id: dict[str, dict[str, Any]] = {}
        source_quotes: dict[str, str] = {}
        for evidence_index, evidence in enumerate(evidence_list):
            evidence_id = evidence.get("evidence_id", "")
            eprefix = f"{prefix}.evidence[{evidence_index}]"
            if not evidence_id or evidence_id in evidence_by_id:
                errors.append(eprefix + " has missing/duplicate evidence_id")
                continue
            evidence_by_id[evidence_id] = evidence
            quote = norm(evidence.get("quote"))
            if not evidence.get("source_file") or not evidence.get("page") or not evidence.get("locator") or not quote:
                errors.append(eprefix + " requires source_file, one-based page, locator and verbatim quote")
                continue
            page_text, extraction_error = evidence_text(evidence, plan_dir, input_dir, inventory)
            if extraction_error:
                errors.append(eprefix + ": " + extraction_error)
            elif quote not in norm(page_text):
                errors.append(eprefix + " quote was not found on the cited source page; correct page/text or declare a real OCR extraction")
            source_quotes[evidence_id] = norm(page_text)
        if role not in ("cover", "agenda", "section", "closing", "qa") and not evidence_list:
            errors.append(prefix + " content page has no evidence records")
        for title_evidence in slide.get("title_evidence_ids", []):
            if title_evidence not in evidence_by_id:
                errors.append(prefix + " title references unknown evidence_id " + str(title_evidence))
        for claim_path, claim in iter_claim_objects(slide):
            claim_count += 1
            ids = claim.get("evidence_ids", [])
            if not ids:
                if role not in ("cover", "agenda", "section", "closing", "qa", "references"):
                    errors.append(prefix + "." + claim_path + " has no evidence_ids")
                continue
            evidence_coverage += 1
            unknown = [item for item in ids if item not in evidence_by_id]
            if unknown:
                errors.append(prefix + "." + claim_path + " references unknown evidence IDs: " + ", ".join(unknown))
                continue
            combined_quote = " ".join(norm(evidence_by_id[item].get("quote")) for item in ids)
            combined_page = " ".join(source_quotes.get(item, "") for item in ids)
            text_parts = [str(claim.get("text", "")), str(claim.get("caption", ""))]
            for row in claim.get("rows", []) if isinstance(claim.get("rows"), list) else []:
                if isinstance(row, list):
                    text_parts.extend(str(cell) for cell in row)
            for series in claim.get("series", []) if isinstance(claim.get("series"), list) else []:
                if isinstance(series, dict):
                    text_parts.append(str(series.get("name", "")))
                    text_parts.extend(str(value) for value in series.get("values", []))
            tokens = []
            for text in text_parts:
                tokens.extend(numeric_tokens(text))
            missing = [token for token in tokens if not numeric_in_text(token, combined_quote)]
            if missing and not claim.get("allow_derived_numbers", False):
                errors.append(prefix + "." + claim_path + " numeric tokens absent from its own cited quote(s): " + ", ".join(missing))
            elif missing:
                expression = norm(claim.get("derivation"))
                if not expression:
                    errors.append(prefix + "." + claim_path + " marks derived numbers but gives no derivation")
                elif any(not numeric_in_text(token, combined_page) for token in tokens):
                    warnings.append(prefix + "." + claim_path + " derived values require independent recomputation review")
        for visual in slide.get("visuals", []):
            if visual.get("kind", "image") == "image" and not visual.get("path") and not visual.get("source_shape"):
                errors.append(prefix + " image visual requires path or source_shape")
        if role not in ("cover", "agenda", "section", "closing", "qa") and not slide.get("title_evidence_ids"):
            warnings.append(prefix + " action title itself has no title_evidence_ids; verify its wording separately")
    timing = plan.get("timing_seconds")
    if isinstance(timing, (int, float)) and abs(total_seconds - timing) > max(5, timing * 0.02):
        errors.append(f"Slide durations sum to {total_seconds:g}s, not timing_seconds={timing:g}s")
    status = "failed" if errors else "passed_with_warnings" if warnings else "passed"
    return {"status": status, "errors": errors, "warnings": warnings, "slide_count": len(slides),
            "duration_seconds": total_seconds, "claim_objects": claim_count,
            "claim_objects_with_evidence": evidence_coverage, "schema_error": schema_error,
            "validated_at": utc_now()}


def command_validate_plan(args: argparse.Namespace) -> int:
    plan_path = Path(args.plan).resolve()
    inventory_path = Path(args.inventory).resolve()
    inventory = json_load(inventory_path)
    plan = json_load(plan_path)
    report = validate_plan_document(plan, plan_path.parent, Path(args.input_dir).resolve(), inventory,
                                    args.slide_count, args.strict_editorial)
    if args.out:
        json_dump(args.out, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] != "failed" else 2


def picture_audit(slide: Any, slide_number: int) -> list[dict[str, Any]]:
    findings = []
    for shape in slide.shapes:
        if str(shape.shape_type).split()[0] not in ("PICTURE", "LINKED_PICTURE") and not hasattr(shape, "image"):
            continue
        try:
            image = shape.image
            native_width, native_height = image.size
            crop_left, crop_right = float(shape.crop_left), float(shape.crop_right)
            crop_top, crop_bottom = float(shape.crop_top), float(shape.crop_bottom)
            visible_width = native_width * max(0.0, 1 - crop_left - crop_right)
            visible_height = native_height * max(0.0, 1 - crop_top - crop_bottom)
            if visible_width <= 0 or visible_height <= 0 or shape.width <= 0 or shape.height <= 0:
                findings.append({"slide": slide_number, "shape": shape.name, "severity": "error", "issue": "degenerate_picture_crop"})
                continue
            native_ratio = visible_width / visible_height
            placed_ratio = float(shape.width) / float(shape.height)
            distortion = abs(placed_ratio / native_ratio - 1)
            if distortion > 0.025:
                findings.append({"slide": slide_number, "shape": shape.name, "severity": "error",
                                 "issue": "picture_aspect_distortion", "relative_error": round(distortion, 5)})
        except Exception:
            continue
    return findings


def overlap_audit(slide: Any, slide_number: int) -> list[dict[str, Any]]:
    visible = []
    for shape in slide.shapes:
        has_text = bool(norm(shape.text)) if getattr(shape, "has_text_frame", False) else False
        has_native_visual = bool(getattr(shape, "has_table", False) or getattr(shape, "has_chart", False))
        is_picture = "PICTURE" in str(shape.shape_type).upper()
        if not (has_text or has_native_visual or is_picture):
            continue
        if shape.width <= 0 or shape.height <= 0:
            continue
        visible.append(shape)
    findings = []
    for first_index, first in enumerate(visible):
        for second in visible[first_index + 1:]:
            left = max(int(first.left), int(second.left))
            top = max(int(first.top), int(second.top))
            right = min(int(first.left + first.width), int(second.left + second.width))
            bottom = min(int(first.top + first.height), int(second.top + second.height))
            if right <= left or bottom <= top:
                continue
            intersection = (right - left) * (bottom - top)
            smaller = min(int(first.width * first.height), int(second.width * second.height))
            ratio = intersection / smaller if smaller else 0
            if ratio > 0.15:
                findings.append({"slide": slide_number, "shapes": [first.name, second.name],
                                 "severity": "warning", "issue": "possible_content_overlap",
                                 "intersection_over_smaller_shape": round(ratio, 4),
                                 "note": "Inspect the actual render; deliberate label/picture compositions can be legitimate"})
    return findings


def command_inspect_pptx(args: argparse.Namespace) -> int:
    report = inspect_presentation(args.pptx)
    json_dump(args.out, report)
    print(json.dumps({"status": report.get("status"), "out": str(Path(args.out).resolve()),
                      "slides": report.get("slide_count"), "package_test": report.get("package_test")}, ensure_ascii=False))
    return 0 if report.get("status") == "ok" and report.get("package_test") == "ok" else 2


def command_audit(args: argparse.Namespace) -> int:
    from pptx import Presentation
    deck = Path(args.deck).resolve()
    plan_path = Path(args.plan).resolve() if args.plan else None
    plan = json_load(plan_path) if plan_path else {}
    render_dir = Path(args.render_dir).resolve()
    render_dir.mkdir(parents=True, exist_ok=True)
    if render_dir == Path(render_dir.anchor):
        raise ValueError("Refusing to use a filesystem root as render_dir")
    # Remove only this tool's previous generated files so a failed/fewer-page render cannot reuse stale evidence.
    for stale in render_dir.glob("slide-*.png"):
        if re.fullmatch(r"slide-\d+\.png", stale.name):
            stale.unlink()
    for stale_name in (deck.stem + ".pdf", "contact-sheet.png", "exported.txt"):
        stale = render_dir / stale_name
        if stale.is_file():
            stale.unlink()
    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION, "created_at": utc_now(), "deck": str(deck), "deck_sha256": sha256_file(deck),
        "structural": {}, "geometry": {"findings": []}, "render": {}, "scientific_review": {
            "status": "required", "note": "Mechanical checks do not certify scientific correctness, rhetoric or visual sufficiency; the Agent must inspect actual source and renders."},
        "changes": [], "warnings": [],
    }
    inspection = inspect_presentation(deck)
    report["structural"]["inspection"] = inspection
    if inspection.get("status") != "ok" or inspection.get("package_test") != "ok":
        report["structural"]["status"] = "failed"
    else:
        report["structural"]["status"] = "passed"
    presentation = Presentation(str(deck))
    expected_slides = len(plan.get("slides", [])) if plan else None
    if expected_slides is not None and len(presentation.slides) != expected_slides:
        report["structural"]["status"] = "failed"
        report["warnings"].append(f"PPTX slide count {len(presentation.slides)} != plan {expected_slides}")
    slide_width, slide_height = int(presentation.slide_width), int(presentation.slide_height)
    title_positions: dict[str, list[list[int]]] = {}
    for slide_number, slide in enumerate(presentation.slides, 1):
        report["geometry"]["findings"].extend(picture_audit(slide, slide_number))
        report["geometry"]["findings"].extend(overlap_audit(slide, slide_number))
        title = slide.shapes.title
        layout_name = slide.slide_layout.name
        if title is not None:
            title_positions.setdefault(layout_name, []).append([slide_number, int(title.left), int(title.top), int(title.width), int(title.height)])
        for shape in slide.shapes:
            if int(shape.left) < -1000 or int(shape.top) < -1000 or int(shape.left + shape.width) > slide_width + 1000 or int(shape.top + shape.height) > slide_height + 1000:
                report["geometry"]["findings"].append({"slide": slide_number, "shape": shape.name, "severity": "error", "issue": "outside_slide_bounds"})
            if getattr(shape, "has_text_frame", False):
                for paragraph in shape.text_frame.paragraphs:
                    for run in paragraph.runs:
                        if run.font.size is not None and run.font.size.pt < args.min_font_pt and norm(run.text):
                            report["geometry"]["findings"].append({"slide": slide_number, "shape": shape.name, "severity": "warning",
                                "issue": "explicit_font_below_requested_floor", "font_pt": run.font.size.pt, "text": norm(run.text)[:120]})
        if plan and slide_number <= len(plan.get("slides", [])):
            expected_notes = norm(plan["slides"][slide_number - 1].get("notes"))
            if expected_notes:
                notes_text = ""
                if getattr(slide, "has_notes_slide", False):
                    notes_text = slide.notes_slide.notes_text_frame.text
                if norm(expected_notes) not in norm(notes_text):
                    report["structural"]["status"] = "failed"
                    report["warnings"].append(f"Slide {slide_number} speaker notes missing or stale")
    report["geometry"]["title_positions_by_layout"] = title_positions
    for layout_name, positions in title_positions.items():
        if len(positions) > 1:
            reference = positions[0][1:]
            jitter = [item[0] for item in positions[1:] if item[1:] != reference]
            if jitter:
                report["geometry"]["findings"].append({"layout": layout_name, "slides": jitter, "severity": "warning",
                                                        "issue": "title_anchor_jitter_within_same_layout"})
    report["geometry"]["status"] = "failed" if any(item["severity"] == "error" for item in report["geometry"]["findings"]) else "passed_with_warnings" if report["geometry"]["findings"] else "passed"
    if args.template:
        template_report = inspect_presentation(args.template)
        after = inspection.get("protected_part_sha256", {})
        before = template_report.get("protected_part_sha256", {})
        comparison = {}
        for label in ("masters", "layouts", "themes"):
            before_parts = before.get(label, {})
            after_parts = after.get(label, {})
            missing = sorted(set(before_parts) - set(after_parts))
            changed = sorted(name for name in set(before_parts) & set(after_parts) if before_parts[name] != after_parts[name])
            comparison[label] = {"missing_parts": missing, "byte_changed_parts": changed,
                                 "note": "Byte changes require semantic review; identical bytes alone do not certify correct layout assignment."}
        report["structural"]["template_preservation"] = comparison
        if any(comparison[label]["missing_parts"] for label in comparison):
            report["structural"]["status"] = "failed"
    renderer = args.renderer or shutil.which("libreoffice") or shutil.which("soffice")
    if not renderer or not Path(renderer).exists():
        report["render"] = {"status": "unavailable", "error": "LibreOffice/soffice not found; PDF and PNG previews were not fabricated"}
    else:
        profile = Path(tempfile.mkdtemp(prefix="slideflow-lo-profile-"))
        command = [str(renderer), "--headless", f"-env:UserInstallation={profile.as_uri()}", "--convert-to", "pdf", "--outdir", str(render_dir), str(deck)]
        conversion = run_command(command, timeout=args.render_timeout)
        pdf = render_dir / (deck.stem + ".pdf")
        report["render"]["conversion"] = conversion
        if conversion["returncode"] != 0 or not pdf.exists() or pdf.stat().st_size == 0:
            report["render"].update({"status": "failed", "error": "Real PPTX to PDF conversion failed"})
        else:
            report["render"].update({"status": "rendered", "pdf": str(pdf), "pdf_sha256": sha256_file(pdf)})
            try:
                from pypdf import PdfReader
                pdf_pages = len(PdfReader(str(pdf)).pages)
            except Exception:
                pdf_pages = None
                executable = shutil.which("pdfinfo")
                if executable:
                    info = run_command([executable, str(pdf)])
                    match = re.search(r"^Pages:\s+(\d+)", info.get("stdout", ""), re.MULTILINE)
                    pdf_pages = int(match.group(1)) if match else None
            report["render"]["pdf_page_count"] = pdf_pages
            renderer_png = shutil.which("pdftoppm")
            if renderer_png:
                prefix = render_dir / "slide"
                png_run = run_command([renderer_png, "-png", "-r", str(args.preview_dpi), str(pdf), str(prefix)], timeout=args.render_timeout)
                pngs = sorted(render_dir.glob("slide-*.png"))
                report["render"]["png_command"] = png_run
                report["render"]["png_pages"] = [str(path) for path in pngs]
                report["render"]["png_sha256"] = {path.name: sha256_file(path) for path in pngs}
                if png_run["returncode"] != 0 or not pngs:
                    report["render"]["status"] = "failed"
                    report["render"]["error"] = "PDF produced but PNG rasterization failed"
                else:
                    try:
                        from PIL import Image, ImageDraw, ImageStat
                        blank_pages = []
                        thumbnails = []
                        for index, png in enumerate(pngs, 1):
                            with Image.open(png) as image:
                                gray = image.convert("L")
                                stat = ImageStat.Stat(gray)
                                extrema = gray.getextrema()
                                if stat.stddev[0] < 1.0 or extrema[0] > 245:
                                    blank_pages.append(index)
                                image.thumbnail((480, 270))
                                thumbnails.append((index, image.copy().convert("RGB")))
                        report["render"]["blank_page_candidates"] = blank_pages
                        if blank_pages:
                            report["warnings"].append("Blank/near-blank render candidates: " + ", ".join(map(str, blank_pages)))
                        if thumbnails:
                            columns = min(3, len(thumbnails))
                            rows = (len(thumbnails) + columns - 1) // columns
                            sheet = Image.new("RGB", (columns * 500, rows * 300), "white")
                            draw = ImageDraw.Draw(sheet)
                            for item_index, (page_number, image) in enumerate(thumbnails):
                                x, y = (item_index % columns) * 500, (item_index // columns) * 300
                                sheet.paste(image, (x + 10, y + 24))
                                draw.text((x + 10, y + 5), f"Slide {page_number}", fill="black")
                            contact = render_dir / "contact-sheet.png"
                            sheet.save(contact)
                            report["render"]["contact_sheet"] = str(contact)
                            report["render"]["contact_sheet_sha256"] = sha256_file(contact)
                    except ImportError:
                        report["warnings"].append("Pillow unavailable; blank-page and contact-sheet checks skipped")
            else:
                report["render"]["status"] = "partial"
                report["warnings"].append("pdftoppm unavailable; PDF exists but no real PNG previews")
            if pdf_pages is not None and pdf_pages != len(presentation.slides):
                report["render"]["status"] = "failed"
                report["render"]["error"] = f"PDF pages {pdf_pages} != PPTX slides {len(presentation.slides)}"
            fonts_command = shutil.which("pdffonts")
            if fonts_command:
                font_result = run_command([fonts_command, str(pdf)])
                report["render"]["pdffonts"] = font_result
                if font_result["returncode"] == 0:
                    font_lines = font_result["stdout"].splitlines()[2:]
                    unembedded = [line for line in font_lines if line.split() and " no " in f" {line} "]
                    report["render"]["unembedded_font_candidates"] = unembedded
            text_command = shutil.which("pdftotext")
            if text_command and plan:
                exported_text = render_dir / "exported.txt"
                text_run = run_command([text_command, "-layout", str(pdf), str(exported_text)])
                if text_run["returncode"] == 0 and exported_text.exists():
                    exported_pages = exported_text.read_text(encoding="utf-8", errors="replace").split("\f")
                    title_findings = []
                    for index, slide_plan in enumerate(plan.get("slides", [])):
                        title_expected = norm(slide_plan.get("title"))
                        page_text = norm(exported_pages[index]) if index < len(exported_pages) else ""
                        if title_expected and title_expected not in page_text:
                            title_findings.append({"slide": index + 1, "title": title_expected,
                                                   "note": "May indicate clipping, conversion, glyph or text-extraction failure; inspect PNG"})
                    report["render"]["title_text_not_extracted"] = title_findings
                    if title_findings:
                        report["warnings"].append("Some expected title text was not extracted from rendered PDF; visually inspect those pages")
        shutil.rmtree(profile, ignore_errors=True)
    report["output_freshness"] = {"deck_mtime": deck.stat().st_mtime, "audit_mtime": time.time()}
    output_path = Path(args.out).resolve()
    json_dump(output_path, report)
    if plan:
        emit_evidence_map(plan, deck, output_path.parent / "evidence_map.json", report)
    summary = {"audit": str(output_path), "structural": report["structural"].get("status"),
               "geometry": report["geometry"].get("status"), "render": report["render"].get("status"),
               "warnings": report["warnings"]}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    hard_failure = report["structural"].get("status") == "failed" or report["geometry"].get("status") == "failed" or report["render"].get("status") == "failed"
    return 2 if hard_failure else 0


def emit_evidence_map(plan: dict[str, Any], deck: Path, destination: Path, audit: dict[str, Any]) -> None:
    records = []
    for number, slide in enumerate(plan.get("slides", []), 1):
        records.append({
            "slide_number": number, "slide_id": slide.get("slide_id"), "role": slide.get("role"),
            "title": slide.get("title"), "layout_requested": slide.get("layout"),
            "layout_used": next((item.get("layout_name") for item in audit.get("structural", {}).get("inspection", {}).get("slides", [])
                                  if item.get("slide_number") == number), None),
            "title_evidence_ids": slide.get("title_evidence_ids", []),
            "claims": [{"path": path, "text": item.get("text", item.get("caption", "")),
                        "evidence_ids": item.get("evidence_ids", [])} for path, item in iter_claim_objects(slide)],
            "evidence": slide.get("evidence", []), "notes": slide.get("notes", ""),
            "duration_seconds": slide.get("duration_seconds"), "uncertainty": slide.get("uncertainty", []),
            "changes": slide.get("changes", []),
        })
    json_dump(destination, {"schema_version": SCHEMA_VERSION, "case_id": plan.get("case_id", ""),
                            "presentation": str(deck), "presentation_sha256": sha256_file(deck),
                            "created_at": utc_now(), "slide_count": len(records), "slides": records,
                            "scientific_review_status": audit.get("scientific_review", {}).get("status", "required")})


def artifact_record(base: Path, path: Path | None, media_type: str) -> dict[str, Any] | None:
    if not path or not path.exists() or not path.is_file():
        return None
    try:
        relative = str(path.resolve().relative_to(base.resolve()))
    except ValueError:
        relative = str(path.resolve())
    return {"path": relative, "sha256": sha256_file(path), "bytes": path.stat().st_size, "media_type": media_type}


def value_for_field(name: str, context: dict[str, Any]) -> Any:
    normalized = name.lower()
    aliases = {
        "case_id": "case_id", "id": "case_id", "status": "status", "state": "status",
        "uncertainty": "uncertainty", "uncertainties": "uncertainty", "limitations": "uncertainty",
        "sources": "sources", "source": "sources", "provenance": "sources",
        "changes": "changes", "change_log": "changes", "changelog": "changes", "version_records": "changes",
        "artifacts": "artifact_list", "outputs": "artifact_list", "files": "artifact_list",
        "pptx": "pptx", "presentation": "pptx", "deck": "pptx", "editable_presentation": "pptx",
        "editable_source": "pptx_path", "export_artifact": "pdf_path",
        "pdf": "pdf", "rendered_pdf": "pdf", "previews": "previews", "preview": "previews",
        "evidence": "evidence_map", "evidence_map": "evidence_map", "page_evidence": "evidence_map",
        "content_map": "content_map", "claim_source_map": "content_map",
        "timing": "timing_plan", "timing_plan": "timing_plan", "time_records": "timing_plan",
        "change_records": "change_records", "change_record": "change_records", "edit_history": "change_records",
        "checks": "checks", "validation": "checks", "qa": "checks", "render_report": "checks",
        "compliance_checks": "checks",
        "exceptions": "exceptions", "blocking_exceptions": "exceptions",
        "slides": "slides", "slide_count": "slide_count", "message": "message", "summary": "message",
    }
    key = aliases.get(normalized)
    return copy.deepcopy(context.get(key)) if key else None


def coerce_contract_value(value: Any, kind: Any) -> Any:
    """Shape only generic fallback values; Agent-supplied drafts are never silently coerced."""
    if isinstance(kind, list):
        kind = next((item for item in kind if item != "null"), "null")
    if kind == "string":
        if isinstance(value, dict) and isinstance(value.get("path"), str):
            return value["path"]
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        return "" if value is None else str(value)
    if kind == "array":
        if isinstance(value, list):
            return value
        return [] if value in (None, "") else [value]
    if kind == "object":
        return value if isinstance(value, dict) else {}
    if kind in ("integer", "number"):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return int(value) if kind == "integer" else value
        return 0
    if kind == "boolean":
        return value if isinstance(value, bool) else False
    return value


def fill_contract(contract: Any, draft: Any, context: dict[str, Any], path: str = "output_contract") -> tuple[Any, list[str]]:
    missing: list[str] = []
    # An empty JSON Schema accepts any value; it is not a literal empty-object contract.
    if contract == {} or contract is True:
        if draft is not None:
            return draft, missing
        return value_for_field(path.rsplit(".", 1)[-1], context), missing
    if isinstance(contract, dict) and contract.get("type") == "object" and "properties" in contract:
        source = draft if isinstance(draft, dict) else {}
        result = dict(source)
        properties = contract.get("properties", {})
        required = set(contract.get("required", []))
        for name, subschema in properties.items():
            supplied = result.get(name) if name in result else None
            value, child_missing = fill_contract(subschema, supplied, context, path + "." + name)
            result[name] = value
            missing.extend(child_missing)
            if name in required and (result.get(name) is None or result.get(name) == ""):
                missing.append(path + "." + name)
        if "case_id" in required:
            result["case_id"] = context["case_id"]
        return result, missing
    if isinstance(contract, dict) and "type" in contract:
        kind = contract.get("type")
        if draft is not None:
            return draft, missing
        value = value_for_field(path.rsplit(".", 1)[-1], context)
        if value is not None:
            return coerce_contract_value(value, kind), missing
        if kind == "string":
            return "", missing
        if kind == "integer" or kind == "number":
            return 0, missing
        if kind == "boolean":
            return False, missing
        if kind == "array":
            return [], missing
        return None, missing
    if isinstance(contract, list):
        if all(isinstance(item, str) for item in contract):
            source = draft if isinstance(draft, dict) else {}
            result = dict(source)
            for name in contract:
                if name not in result:
                    value = value_for_field(name, context)
                    if value is None:
                        missing.append(path + "." + name)
                        value = ""
                    result[name] = value
            result["case_id"] = context["case_id"]
            return result, missing
        return draft if isinstance(draft, list) else [], missing
    if isinstance(contract, dict):
        source = draft if isinstance(draft, dict) else {}
        result = dict(source)
        for name, specification in contract.items():
            if name not in result:
                value = value_for_field(name, context)
                if value is None:
                    if isinstance(specification, str) and not specification.startswith(("http://", "https://")):
                        value = ""
                    elif isinstance(specification, list):
                        value = []
                    elif isinstance(specification, dict):
                        value, child_missing = fill_contract(specification, None, context, path + "." + name)
                        missing.extend(child_missing)
                    else:
                        value = None
                    if value in (None, "", []):
                        missing.append(path + "." + name)
                result[name] = value
        return result, missing
    return draft, missing


def command_finalize(args: argparse.Namespace) -> int:
    case = json_load(args.case)
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    draft = json_load(args.draft) if args.draft else {}
    case_id = case.get("case_id", case.get("id", draft.get("case_id", "")))
    deck = Path(args.deck).resolve() if args.deck else None
    audit = json_load(args.audit) if args.audit else {}
    render = audit.get("render", {})
    pdf = Path(render["pdf"]).resolve() if render.get("pdf") else None
    evidence_map = output_dir / "evidence_map.json"
    if not evidence_map.exists() and args.audit:
        candidate = Path(args.audit).resolve().parent / "evidence_map.json"
        if candidate.exists():
            evidence_map = candidate
    artifacts = []
    for path, media in ((deck, "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
                        (pdf, "application/pdf"), (evidence_map, "application/json"),
                        (Path(args.audit).resolve() if args.audit else None, "application/json")):
        record = artifact_record(output_dir, path, media)
        if record:
            artifacts.append(record)
    preview_errors: list[str] = []
    preview_paths: list[Path] = []
    if render.get("png_pages"):
        expected_png_hashes = render.get("png_sha256", {})
        for value in render.get("png_pages", []):
            candidate = Path(value)
            if not candidate.is_absolute():
                candidate = output_dir / candidate
            candidate = candidate.resolve()
            if not candidate.exists():
                preview_errors.append(f"Rendered PNG missing: {candidate}")
                continue
            expected_hash = expected_png_hashes.get(candidate.name)
            if expected_hash and sha256_file(candidate) != expected_hash:
                preview_errors.append(f"Rendered PNG hash differs from audit: {candidate.name}")
                continue
            preview_paths.append(candidate)
        contact_value = render.get("contact_sheet")
        if contact_value:
            contact_path = Path(contact_value)
            if not contact_path.is_absolute():
                contact_path = output_dir / contact_path
            contact_path = contact_path.resolve()
            if contact_path.exists() and sha256_file(contact_path) == render.get("contact_sheet_sha256"):
                preview_paths.append(contact_path)
            else:
                preview_errors.append("Contact sheet missing or hash differs from audit")
    else:
        preview_paths = sorted(output_dir.rglob("slide-*.png"))
    previews = [str(path.relative_to(output_dir)) if path.is_relative_to(output_dir) else str(path)
                for path in preview_paths]
    status = args.status
    if status == "complete":
        failures = []
        if not deck or not deck.exists():
            failures.append("editable PPTX absent")
        if not pdf or not pdf.exists():
            failures.append("real rendered PDF absent")
        if not previews:
            failures.append("real rendered PNG previews absent")
        failures.extend(preview_errors)
        if deck and deck.exists() and audit.get("deck_sha256") and audit.get("deck_sha256") != sha256_file(deck):
            failures.append("audit deck_sha256 does not match the deck being finalized")
        if audit.get("structural", {}).get("status") == "failed" or audit.get("geometry", {}).get("status") == "failed" or render.get("status") in ("failed", "unavailable", None):
            failures.append("one or more structural/geometry/render checks did not pass")
        if failures:
            status = "partial"
    else:
        failures = []
    evidence_content = json_load(evidence_map) if evidence_map.exists() else {}
    page_records = evidence_content.get("slides", []) if isinstance(evidence_content, dict) else []
    timing_path = output_dir / "timing-plan.json"
    durations = [{"slide_number": rec.get("slide_number"), "slide_id": rec.get("slide_id"),
                  "title": rec.get("title"), "duration_seconds": rec.get("duration_seconds")}
                 for rec in page_records]
    timed_total = sum(int(item["duration_seconds"]) for item in durations
                      if isinstance(item.get("duration_seconds"), (int, float)))
    json_dump(timing_path, {"schema_version": SCHEMA_VERSION, "created_at": utc_now(), "case_id": case_id,
                            "timing_seconds_total": timed_total, "slides": durations})
    change_path = output_dir / "change-records.jsonl"
    existing_changes: list[dict[str, Any]] = []
    if change_path.exists():
        for line in change_path.read_text(encoding="utf-8").splitlines():
            try:
                parsed = json.loads(line)
                if isinstance(parsed, dict):
                    existing_changes.append(parsed)
            except json.JSONDecodeError:
                existing_changes.append({"unparsable_line": line})
    change_record = {"schema_version": SCHEMA_VERSION, "timestamp": utc_now(), "case_id": case_id,
                     "requested_status": args.status, "status_after_checks": status,
                     "deck_sha256": sha256_file(deck) if deck and deck.exists() else None,
                     "artifact_count": len(artifacts),
                     "note": "Final contract-validated status is recorded in result.json."}
    existing_changes.append(change_record)
    with change_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(change_record, ensure_ascii=False) + "\n")
    pptx_record = next((item for item in artifacts if item["media_type"].endswith("presentation")), None)
    pdf_record = next((item for item in artifacts if item["media_type"] == "application/pdf"), None)
    context = {
        "case_id": case_id, "status": status,
        "message": draft.get("message", "Complete deliverables generated; scientific and visual review must be read in the audit." if status == "complete" else "Partial deliverable; inspect uncertainty, checks and missing artifacts."),
        "uncertainty": draft.get("uncertainty", [] if status == "complete" else failures + ["See result.checks and change records for unresolved limits."]),
        "sources": draft.get("sources", []), "changes": draft.get("changes", []),
        "artifact_list": artifacts,
        "pptx": pptx_record or "", "pdf": pdf_record or "",
        "pptx_path": pptx_record.get("path", "") if pptx_record else "",
        "pdf_path": pdf_record.get("path", "") if pdf_record else "",
        "previews": previews, "evidence_map": artifact_record(output_dir, evidence_map, "application/json") or "",
        "content_map": page_records,
        "timing_plan": artifact_record(output_dir, timing_path, "application/json") or "",
        "change_records": existing_changes,
        "checks": audit, "slides": draft.get("slides", []),
        "exceptions": draft.get("exceptions", [] if status == "complete" else [
            {"code": "incomplete_delivery", "status": "open",
             "message": "; ".join(failures) or "Requested result is not complete.",
             "action": "Resolve the reported checks and run finalize again."}]),
        "slide_count": audit.get("structural", {}).get("inspection", {}).get("slide_count", 0),
    }
    contract = case.get("output_contract")
    if contract is None:
        result = dict(draft)
        result.update({"case_id": case_id, "status": status, "artifacts": artifacts,
                       "previews": previews, "uncertainty": context["uncertainty"], "changes": context["changes"],
                       "sources": context["sources"], "checks": {"structural": audit.get("structural", {}).get("status", "not_run"),
                       "geometry": audit.get("geometry", {}).get("status", "not_run"), "render": render.get("status", "not_run"),
                       "scientific_review": audit.get("scientific_review", {}).get("status", "required")}})
        missing = []
    else:
        result, missing = fill_contract(contract, draft, context)
        if isinstance(result, dict):
            result["case_id"] = case_id
    schema_errors: list[str] = []
    if isinstance(contract, dict) and ("$schema" in contract or "properties" in contract):
        try:
            import jsonschema
            validator = jsonschema.Draft202012Validator(contract)
            schema_errors = [f"{'/'.join(map(str, error.absolute_path)) or '<root>'}: {error.message}"
                             for error in sorted(validator.iter_errors(result), key=lambda item: list(item.absolute_path))]
            missing.extend("JSON Schema " + item for item in schema_errors[:30])
        except ImportError:
            schema_errors = ["jsonschema unavailable; final validation not executed"]
    if missing:
        result["status"] = "partial" if isinstance(result, dict) else status
        if isinstance(result, dict):
            existing = result.get("uncertainty", [])
            if not isinstance(existing, list):
                existing = [str(existing)]
            result["uncertainty"] = existing + ["Unresolved original output_contract fields: " + ", ".join(missing)]
    result_path = output_dir / "result.json"
    json_dump(result_path, result)
    json_dump(output_dir / "delivery_manifest.json", {"schema_version": SCHEMA_VERSION, "created_at": utc_now(),
              "case_id": case_id, "status": result.get("status", status) if isinstance(result, dict) else status,
              "artifacts": artifacts, "previews": previews, "unresolved_contract_fields": missing,
              "contract_schema_errors": schema_errors, "preview_integrity_errors": preview_errors,
              "audit_deck_sha256": audit.get("deck_sha256"), "actual_deck_sha256": sha256_file(deck) if deck and deck.exists() else None})
    print(json.dumps({"result": str(result_path), "status": result.get("status") if isinstance(result, dict) else status,
                      "unresolved_contract_fields": missing, "artifacts": len(artifacts), "previews": len(previews)}, ensure_ascii=False, indent=2))
    return 0 if not missing else 2


def replace_in_text_frame(frame: Any, expected: str, replacement: str) -> bool:
    """Replace expected inside one text frame; returns True when the frame contained it."""
    applied = False
    for paragraph in frame.paragraphs:
        full = paragraph.text
        if expected not in full:
            continue
        runs = paragraph.runs
        if runs and any(expected in run.text for run in runs):
            for run in runs:
                run.text = run.text.replace(expected, replacement)
        elif runs:
            new_text = full.replace(expected, replacement)
            for run in runs[1:]:
                run._r.getparent().remove(run._r)
            runs[0].text = new_text
        else:
            paragraph.text = full.replace(expected, replacement)
        applied = True
    return applied


def command_edit(args: argparse.Namespace) -> int:
    """Guarded local edits with expected-match guards and untouched-slide byte identity."""
    from pptx import Presentation
    deck = Path(args.deck).resolve()
    output = Path(args.output).resolve()
    if output == deck:
        raise ValueError("edit output must differ from the source deck path; use a versioned output file")
    payload = json_load(args.ops)
    operations = payload.get("operations") if isinstance(payload, dict) else payload
    if not isinstance(operations, list) or not operations:
        raise ValueError("ops JSON must be an object with a non-empty operations list")
    original_hash = sha256_file(deck)
    with zipfile.ZipFile(deck) as archive:
        original_parts = {name: archive.read(name) for name in archive.namelist() if name.startswith("ppt/slides/")}
    presentation = Presentation(str(deck))
    touched: set[int] = set()
    deleted: set[int] = set()
    media_changed: list[str] = []
    results: list[dict[str, Any]] = []
    for index, operation in enumerate(operations, 1):
        op = operation.get("op")
        slide_number = int(operation.get("slide", 0))
        if slide_number < 1 or slide_number > len(presentation.slides):
            raise ValueError(f"operation {index}: slide {slide_number} out of range 1..{len(presentation.slides)}")
        if op == "replace_text":
            expected = operation.get("expected", "")
            replacement = operation.get("replacement", "")
            if not isinstance(expected, str) or not expected:
                raise ValueError(f"operation {index}: replace_text requires a non-empty expected string")
            slide = presentation.slides[slide_number - 1]
            matches: list[tuple[Any, str, Any]] = []
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False):
                    if expected in shape.text_frame.text:
                        matches.append((shape, "shape", shape.text_frame))
                if getattr(shape, "has_table", False):
                    for row in shape.table.rows:
                        for cell in row.cells:
                            if expected in cell.text:
                                matches.append((cell, "cell", cell.text_frame))
            if not matches:
                raise ValueError(f"operation {index}: expected text not found on slide {slide_number}: {expected!r}")
            if len(matches) > 1:
                raise ValueError(f"operation {index}: expected text ambiguous on slide {slide_number}: {len(matches)} matches")
            _, kind, frame = matches[0]
            replace_in_text_frame(frame, expected, replacement)
            if expected in frame.text:
                raise ValueError(f"operation {index}: replacement did not apply on slide {slide_number}")
            touched.add(slide_number)
            results.append({"index": index, "op": op, "slide": slide_number, "kind": kind, "applied": True})
        elif op == "set_notes":
            mode = operation.get("mode", "append")
            text = operation.get("text", "")
            expected = operation.get("expected")
            if not isinstance(text, str) or not text:
                raise ValueError(f"operation {index}: set_notes requires a non-empty text")
            slide = presentation.slides[slide_number - 1]
            notes_frame = slide.notes_slide.notes_text_frame
            current = notes_frame.text
            if expected is not None and expected not in current:
                raise ValueError(f"operation {index}: expected notes text not found on slide {slide_number}: {expected!r}")
            if mode == "replace":
                notes_frame.text = text
            elif mode == "append":
                notes_frame.text = (current.rstrip() + "\n" + text).strip() if current.strip() else text
            else:
                raise ValueError(f"operation {index}: unsupported set_notes mode {mode!r}")
            touched.add(slide_number)
            results.append({"index": index, "op": op, "slide": slide_number, "mode": mode, "applied": True})
        elif op == "delete_slide":
            expected_title = operation.get("expected_title", "")
            slide = presentation.slides[slide_number - 1]
            title_text = slide.shapes.title.text if slide.shapes.title is not None else ""
            if expected_title and expected_title not in title_text:
                raise ValueError(f"operation {index}: expected_title {expected_title!r} not found on slide {slide_number} (title: {title_text!r})")
            if len(presentation.slides) <= 1:
                raise ValueError(f"operation {index}: refusing to delete the only remaining slide")
            from pptx.oxml.ns import qn
            sld_id_lst = presentation.slides._sldIdLst
            sld_id = list(sld_id_lst)[slide_number - 1]
            relationship_id = sld_id.get(qn("r:id"))
            sld_id_lst.remove(sld_id)
            if relationship_id:
                presentation.part.drop_rel(relationship_id)
            deleted.add(slide_number)
            touched.add(slide_number)
            results.append({"index": index, "op": op, "slide": slide_number, "title": title_text, "applied": True})
        elif op == "reorder":
            position = int(operation.get("position", 0))
            count = len(presentation.slides)
            if position < 1 or position > count:
                raise ValueError(f"operation {index}: position {position} out of range 1..{count}")
            expected_title = operation.get("expected_title", "")
            slide = presentation.slides[slide_number - 1]
            title_text = slide.shapes.title.text if slide.shapes.title is not None else ""
            if expected_title and expected_title not in title_text:
                raise ValueError(f"operation {index}: expected_title {expected_title!r} not found on slide {slide_number} (title: {title_text!r})")
            sld_id_lst = presentation.slides._sldIdLst
            ids = list(sld_id_lst)
            element = ids[slide_number - 1]
            sld_id_lst.remove(element)
            ids = list(sld_id_lst)
            ids.insert(position - 1, element)
            for item in ids:
                sld_id_lst.append(item)
            touched.add(slide_number)
            results.append({"index": index, "op": op, "slide": slide_number, "position": position, "applied": True})
        elif op == "replace_picture":
            shape_name = operation.get("shape_name", "")
            image_path = Path(str(operation.get("image", ""))).expanduser().resolve()
            if not image_path.is_file():
                raise ValueError(f"operation {index}: image not found: {image_path}")
            try:
                from PIL import Image
                with Image.open(image_path) as probe:
                    new_width, new_height = probe.size
            except Exception as exc:
                raise ValueError(f"operation {index}: image unreadable: {exc}") from None
            slide = presentation.slides[slide_number - 1]
            pictures = [shape for shape in slide.shapes if "PICTURE" in str(shape.shape_type)]
            candidates = [shape for shape in pictures if shape_name in shape.name] if shape_name else pictures
            if not candidates:
                raise ValueError(f"operation {index}: no picture named ~{shape_name!r} on slide {slide_number}")
            if len(candidates) > 1:
                raise ValueError(f"operation {index}: ambiguous picture name {shape_name!r} on slide {slide_number}: {len(candidates)} matches")
            picture = candidates[0]
            old_width, old_height = picture.width, picture.height
            if old_width <= 0 or old_height <= 0:
                raise ValueError(f"operation {index}: picture has no size on slide {slide_number}")
            old_ratio = old_width / old_height
            new_ratio = new_width / new_height
            if abs(old_ratio - new_ratio) > 0.02:
                raise ValueError(f"operation {index}: aspect ratio mismatch old={old_ratio:.4f} new={new_ratio:.4f}; refusing distortion")
            r_id = picture._element.blip_rId
            if not r_id:
                raise ValueError(f"operation {index}: picture has no blip relationship on slide {slide_number}")
            image_part = slide.part.related_part(r_id)
            part_suffix = Path(str(image_part.partname)).suffix.lower()
            file_suffix = image_path.suffix.lower()
            if part_suffix and file_suffix and part_suffix != file_suffix:
                raise ValueError(f"operation {index}: media format must match existing part {part_suffix}, got {file_suffix}")
            image_part._blob = image_path.read_bytes()
            media_changed.append(str(image_part.partname))
            touched.add(slide_number)
            results.append({"index": index, "op": op, "slide": slide_number, "shape": picture.name,
                            "media_part": str(image_part.partname), "applied": True})
        else:
            raise ValueError(f"operation {index}: unsupported op {op!r}")
    output.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    if args.backup_dir:
        backup_dir = Path(args.backup_dir).resolve()
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup = backup_dir / f"{deck.stem}-pre-edit-{original_hash[:10]}{deck.suffix}"
        shutil.copy2(deck, backup)
    presentation.save(output)
    with zipfile.ZipFile(output) as archive:
        new_parts = {name: archive.read(name) for name in archive.namelist() if name.startswith("ppt/slides/")}
    changed_parts = sorted(name for name in set(original_parts) | set(new_parts)
                           if original_parts.get(name) != new_parts.get(name))
    expected_touched = {f"ppt/slides/slide{number}.xml" for number in sorted(touched)}
    expected_touched |= {f"ppt/slides/slide{number}.xml" for number in sorted(deleted)}
    expected_touched |= {f"ppt/slides/_rels/slide{number}.xml.rels" for number in sorted(deleted)}
    unexpected = sorted(set(changed_parts) - expected_touched)
    report = {"deck": str(deck), "original_sha256": original_hash, "output": str(output),
              "output_sha256": sha256_file(output), "operations": results, "touched_slides": sorted(touched),
              "deleted_slides": sorted(deleted), "changed_parts": changed_parts,
              "unexpected_changed_parts": unexpected,
              "untouched_slides_byte_identical": not unexpected,
              "comparison_scope": "ppt/slides/ XML parts; notes parts change per set_notes; media parts change per replace_picture",
              "media_changed": media_changed,
              "backup": str(backup) if backup else None}
    json_dump(args.report, report)
    print(json.dumps({"status": "ok" if not unexpected else "failed", "report": str(Path(args.report).resolve()),
                      "touched_slides": sorted(touched), "unexpected_changed_parts": unexpected}, ensure_ascii=False))
    return 0 if not unexpected else 2


def command_export_notes(args: argparse.Namespace) -> int:
    """Export ordered speaker notes from the final deck as a readable Markdown record."""
    from pptx import Presentation
    deck = Path(args.deck).resolve()
    output = Path(args.output).resolve()
    presentation = Presentation(str(deck))
    lines = [f"# Speaker notes exported from {deck.name}", "",
             f"source_deck_sha256: {sha256_file(deck)}", ""]
    missing: list[int] = []
    for index, slide in enumerate(presentation.slides, 1):
        title = slide.shapes.title.text.strip() if slide.shapes.title is not None else ""
        notes = ""
        if getattr(slide, "has_notes_slide", False):
            try:
                notes = slide.notes_slide.notes_text_frame.text.strip()
            except Exception:
                notes = ""
        if not notes:
            missing.append(index)
        lines.append(f"## Slide {index}: {title or '(no title)'}")
        lines.append("")
        lines.append(notes if notes else "(no notes)")
        lines.append("")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines), encoding="utf-8")
    report = {"deck": str(deck), "deck_sha256": sha256_file(deck), "output": str(output),
              "slides": len(presentation.slides), "missing_notes_slides": missing,
              "require_notes": bool(args.require_notes)}
    json_dump(args.report, report)
    print(json.dumps({"status": "ok" if not (args.require_notes and missing) else "failed",
                      "report": str(Path(args.report).resolve()),
                      "slides": len(presentation.slides), "missing_notes_slides": missing}, ensure_ascii=False))
    return 2 if args.require_notes and missing else 0


WORKORDER_OP_ALIASES = {
    "replace_text": "replace_text", "edit_text": "replace_text", "update_text": "replace_text",
    "replace": "replace_text", "text_replace": "replace_text",
    "set_notes": "set_notes", "notes": "set_notes", "append_notes": "set_notes", "update_notes": "set_notes",
    "delete_slide": "delete_slide", "remove_slide": "delete_slide", "delete": "delete_slide",
    "reorder": "reorder", "move": "reorder", "move_slide": "reorder",
    "replace_picture": "replace_picture", "replace_image": "replace_picture", "update_figure": "replace_picture",
}
WORKORDER_FIELD_ALIASES = {
    "slide": ("slide", "slide_number", "page", "page_number", "index"),
    "expected": ("expected", "old_text", "find", "old", "source_text", "search"),
    "replacement": ("replacement", "new_text", "replace_with", "new", "with", "target_text"),
    "text": ("text", "notes", "note_text", "content"),
    "mode": ("mode",),
    "position": ("position", "new_position", "to", "to_position"),
    "expected_title": ("expected_title", "title", "title_contains"),
    "shape_name": ("shape_name", "shape", "figure_name"),
    "image": ("image", "image_path", "path", "figure", "new_image"),
}
WORKORDER_REQUIRED = {
    "replace_text": ("slide", "expected", "replacement"),
    "set_notes": ("slide", "text"),
    "delete_slide": ("slide",),
    "reorder": ("slide", "position"),
    "replace_picture": ("slide", "image"),
}


def workorder_field(operation: dict[str, Any], canonical: str) -> Any:
    for name in WORKORDER_FIELD_ALIASES.get(canonical, (canonical,)):
        if name in operation and operation[name] is not None:
            return operation[name]
    return None


def command_translate_workorder(args: argparse.Namespace) -> int:
    """Translate a slide workorder into guarded edit ops; unknown items are blocked, never guessed."""
    workorder_path = Path(args.workorder).resolve()
    payload = json_load(workorder_path)
    if isinstance(payload, list):
        raw_operations = payload
    elif isinstance(payload, dict):
        raw_operations = None
        for key in ("operations", "edits", "ops", "slides", "workorder"):
            if isinstance(payload.get(key), list):
                raw_operations = payload[key]
                break
        if raw_operations is None:
            raw_operations = [payload]
    else:
        raise ValueError("workorder must be a JSON object or array")
    translated: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    for index, item in enumerate(raw_operations, 1):
        if not isinstance(item, dict):
            blocked.append({"index": index, "reason": "operation is not a JSON object", "raw_type": type(item).__name__})
            continue
        raw_name = str(item.get("op") or item.get("type") or item.get("action") or "").strip().lower()
        op = WORKORDER_OP_ALIASES.get(raw_name)
        if not op:
            blocked.append({"index": index, "reason": f"unsupported or missing op: {raw_name!r}",
                            "supported": sorted(set(WORKORDER_OP_ALIASES.values()))})
            continue
        mapped: dict[str, Any] = {"op": op}
        missing_fields: list[str] = []
        for canonical in ("slide", "expected", "replacement", "text", "mode", "position", "expected_title", "shape_name", "image"):
            value = workorder_field(item, canonical)
            if value is not None:
                mapped[canonical] = value
        for required_field in WORKORDER_REQUIRED[op]:
            if mapped.get(required_field) in (None, ""):
                missing_fields.append(required_field)
        if op == "set_notes" and "mode" not in mapped:
            mapped["mode"] = "append"
        if missing_fields:
            blocked.append({"index": index, "op": op, "reason": "missing required fields: " + ", ".join(missing_fields)})
            continue
        try:
            mapped["slide"] = int(mapped["slide"])
            if op == "reorder":
                mapped["position"] = int(mapped["position"])
        except (TypeError, ValueError):
            blocked.append({"index": index, "op": op, "reason": "slide/position must be integers"})
            continue
        translated.append(mapped)
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    json_dump(output, {"operations": translated})
    report = {"workorder": str(workorder_path), "workorder_sha256": sha256_file(workorder_path),
              "total": len(raw_operations), "translated": len(translated), "blocked": blocked,
              "output": str(output)}
    json_dump(args.report, report)
    print(json.dumps({"status": "ok" if not blocked else ("failed" if args.strict else "partial"),
                      "translated": len(translated), "blocked": len(blocked),
                      "report": str(Path(args.report).resolve())}, ensure_ascii=False))
    return 2 if args.strict and blocked else 0


def command_ocr_pdf(args: argparse.Namespace) -> int:
    """OCR selected PDF pages when a text layer is absent; reports honest per-page status."""
    pdf = Path(args.pdf).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    pages = page_ranges(args.pages)
    engine = shutil.which("tesseract")
    try:
        import fitz
        document = fitz.open(pdf)
        page_count = len(document)
        results = []
        for page_number in pages:
            if page_number < 1 or page_number > page_count:
                raise ValueError(f"Page {page_number} exceeds PDF page count {page_count}")
            page = document[page_number - 1]
            existing_text = norm(page.get_text())
            record: dict[str, Any] = {"page": page_number, "text_layer_characters": len(existing_text)}
            if existing_text and not args.force:
                record["status"] = "text_layer_present"
            elif not engine:
                record["status"] = "ocr_unavailable"
            else:
                image_path = out_dir / f"ocr-src-{page_number:03d}.png"
                page.get_pixmap(dpi=args.dpi, alpha=False).save(image_path)
                text_path = out_dir / f"ocr-page-{page_number:03d}.txt"
                completed = run_command([engine, str(image_path), "stdout", "-l", args.lang], timeout=180)
                if completed["returncode"] == 0 and norm(completed["stdout"]):
                    text_path.write_text(completed["stdout"], encoding="utf-8")
                    record["status"] = "ocr_ok"
                    record["text"] = str(text_path)
                    record["ocr_characters"] = len(completed["stdout"])
                else:
                    record["status"] = "ocr_failed"
                    record["stderr"] = completed.get("stderr", "")[-500:]
            results.append(record)
        document.close()
    except ImportError:
        results = [{"page": number, "status": "ocr_unavailable", "reason": "PyMuPDF unavailable"} for number in pages]
        engine = engine or None
    manifest = {"source_pdf": str(pdf), "source_sha256": sha256_file(pdf), "engine": engine,
                "dpi": args.dpi, "lang": args.lang, "results": results, "created_at": utc_now()}
    json_dump(out_dir / "ocr_manifest.json", manifest)
    ok = sum(1 for item in results if item["status"] in ("text_layer_present", "ocr_ok"))
    unavailable = sum(1 for item in results if item["status"] == "ocr_unavailable")
    failed = sum(1 for item in results if item["status"] == "ocr_failed")
    print(json.dumps({"status": "ok" if failed == 0 else "failed", "pages_ok": ok,
                      "ocr_unavailable": unavailable, "ocr_failed": failed,
                      "manifest": str(out_dir / "ocr_manifest.json")}, ensure_ascii=False))
    return 2 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=SCHEMA_VERSION)
    sub = parser.add_subparsers(dest="command", required=True)
    probe = sub.add_parser("probe", help="Inventory actual inputs, tools, fonts and PDF text")
    probe.add_argument("--input-dir", default="/input")
    probe.add_argument("--work-dir", default="/app/work")
    probe.add_argument("--output-dir", default="/app/output")
    probe.set_defaults(func=command_probe)
    inspect_cmd = sub.add_parser("inspect-pptx", help="Inspect real master/layout/notes/native-object structure")
    inspect_cmd.add_argument("--pptx", required=True)
    inspect_cmd.add_argument("--out", required=True)
    inspect_cmd.set_defaults(func=command_inspect_pptx)
    render = sub.add_parser("render-pdf", help="Render selected actual PDF pages for source inspection")
    render.add_argument("--pdf", required=True)
    render.add_argument("--pages", required=True, help="One-based ranges, e.g. 1,3-5")
    render.add_argument("--dpi", type=int, default=150)
    render.add_argument("--out-dir", required=True)
    render.set_defaults(func=command_render_pdf)
    crop = sub.add_parser("crop-pdf", help="Create a source-faithful figure crop and provenance sidecar")
    crop.add_argument("--pdf", required=True)
    crop.add_argument("--page", type=int, required=True)
    crop.add_argument("--bbox", required=True, help="x0,y0,x1,y1")
    crop.add_argument("--units", choices=("normalized", "points"), default="normalized")
    crop.add_argument("--dpi", type=int, default=220)
    crop.add_argument("--output", required=True)
    crop.set_defaults(func=command_crop_pdf)
    validate = sub.add_parser("validate-plan", help="Validate schema, source quotes, numeric support and editorial gates")
    validate.add_argument("--plan", required=True)
    validate.add_argument("--inventory", required=True)
    validate.add_argument("--input-dir", default="/input")
    validate.add_argument("--slide-count", type=int)
    validate.add_argument("--strict-editorial", action="store_true")
    validate.add_argument("--out")
    validate.set_defaults(func=command_validate_plan)
    audit = sub.add_parser("audit", help="Audit saved PPTX and create real PDF/PNG previews")
    audit.add_argument("--deck", required=True)
    audit.add_argument("--plan")
    audit.add_argument("--template")
    audit.add_argument("--render-dir", required=True)
    audit.add_argument("--out", required=True)
    audit.add_argument("--renderer")
    audit.add_argument("--render-timeout", type=int, default=240)
    audit.add_argument("--preview-dpi", type=int, default=120)
    audit.add_argument("--min-font-pt", type=float, default=12.0)
    audit.set_defaults(func=command_audit)
    edit = sub.add_parser("edit", help="Apply guarded local edits with expected-match guards and untouched-part verification")
    edit.add_argument("--deck", required=True)
    edit.add_argument("--ops", required=True)
    edit.add_argument("--output", required=True)
    edit.add_argument("--report", required=True)
    edit.add_argument("--backup-dir")
    edit.set_defaults(func=command_edit)
    export_notes = sub.add_parser("export-notes", help="Export ordered speaker notes from the final deck as Markdown")
    export_notes.add_argument("--deck", required=True)
    export_notes.add_argument("--output", required=True)
    export_notes.add_argument("--report", required=True)
    export_notes.add_argument("--require-notes", action="store_true")
    export_notes.set_defaults(func=command_export_notes)
    translate = sub.add_parser("translate-workorder", help="Translate slide-workorder.json into guarded edit ops; unknown items blocked")
    translate.add_argument("--workorder", required=True)
    translate.add_argument("--output", required=True)
    translate.add_argument("--report", required=True)
    translate.add_argument("--strict", action="store_true", help="Return 2 when any operation is blocked")
    translate.set_defaults(func=command_translate_workorder)
    ocr = sub.add_parser("ocr-pdf", help="OCR selected PDF pages lacking a text layer; honest per-page status")
    ocr.add_argument("--pdf", required=True)
    ocr.add_argument("--pages", required=True, help="One-based ranges, e.g. 1,3-5")
    ocr.add_argument("--out-dir", required=True)
    ocr.add_argument("--dpi", type=int, default=200)
    ocr.add_argument("--lang", default="eng")
    ocr.add_argument("--force", action="store_true", help="OCR even when a text layer exists")
    ocr.set_defaults(func=command_ocr_pdf)
    finalize = sub.add_parser("finalize", help="Write result.json with original output_contract and honest status")
    finalize.add_argument("--case", default="/input/case.json")
    finalize.add_argument("--output-dir", default="/app/output")
    finalize.add_argument("--draft", help="Agent-authored contract-conforming draft JSON")
    finalize.add_argument("--deck")
    finalize.add_argument("--audit")
    finalize.add_argument("--status", choices=("complete", "partial", "failed"), default="partial")
    finalize.set_defaults(func=command_finalize)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return int(args.func(args))
    except Exception as exc:
        print(json.dumps({"status": "failed", "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
