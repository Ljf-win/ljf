#!/usr/bin/env python3
"""Deterministic evidence, OOXML and real-render helpers for academic-slide-evidence.

This program never authors scientific claims. It validates and audits the Agent-authored
page plan and the actual files. Runtime artifacts belong outside the Skill directory.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
from pathlib import Path
import posixpath
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unicodedata
import zipfile
import zlib
from typing import Any, Iterable
from xml.etree import ElementTree as ET

# Resolve only the packaged sibling module, including in isolated Python runs.
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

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


def exported_text_contains(expected: str, page_text: str) -> bool:
    normalized_expected = norm(expected)
    if normalized_expected and normalized_expected in norm(page_text):
        return True
    expected_characters = [character for character in normalized_expected if not character.isspace()]
    if not expected_characters:
        return True
    page_characters = iter(character for character in norm(page_text) if not character.isspace())
    # Chart labels may interleave wrapped title lines; require every title character in its original order.
    return all(any(page_character == expected_character for page_character in page_characters)
               for expected_character in expected_characters)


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


SOURCE_PAGE_CACHE: dict[tuple[Any, ...], list[str]] = {}


def cache_key(kind: str, path: Path) -> tuple[Any, ...]:
    stat = path.stat()
    return kind, str(path.resolve()), stat.st_mtime_ns, stat.st_size


def source_text_from_pptx(path: Path) -> list[str]:
    key = cache_key("pptx", path)
    if key in SOURCE_PAGE_CACHE:
        return SOURCE_PAGE_CACHE[key]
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
        SOURCE_PAGE_CACHE[key] = pages
        return pages
    except ImportError:
        # Inventory must work even in the dependency-free evaluation runtime.
        pages = []
        with zipfile.ZipFile(path) as archive:
            presentation = ET.fromstring(archive.read("ppt/presentation.xml"))
            relationships = {rel.get("Id"): rel for rel in ET.fromstring(archive.read("ppt/_rels/presentation.xml.rels"))}
            presentation_ns = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
            rel_ns = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
            for slide_id in presentation.findall(f"./{presentation_ns}sldIdLst/{presentation_ns}sldId"):
                relationship = relationships[slide_id.get(rel_ns + "id")]
                part = posixpath.normpath(posixpath.join("ppt", relationship.get("Target", "")))
                slide_root = ET.fromstring(archive.read(part))
                pages.append("\n".join("".join(node.text or "" for node in slide_root.iter(
                    "{http://schemas.openxmlformats.org/drawingml/2006/main}t")).splitlines()))
        SOURCE_PAGE_CACHE[key] = pages
        return pages
    except Exception as exc:
        raise RuntimeError(f"Cannot extract PPTX text: {path}: {exc}") from exc


def source_text_from_docx(path: Path) -> list[str]:
    key = cache_key("docx", path)
    if key in SOURCE_PAGE_CACHE:
        return SOURCE_PAGE_CACHE[key]
    try:
        with zipfile.ZipFile(path) as archive:
            root = ET.fromstring(archive.read("word/document.xml"))
        paragraphs = []
        for para in root.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"):
            text = "".join(node.text or "" for node in para.iter(
                "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"))
            if text:
                paragraphs.append(text)
        pages = ["\n".join(paragraphs)]
        SOURCE_PAGE_CACHE[key] = pages
        return pages
    except Exception as exc:
        raise RuntimeError(f"Cannot extract DOCX text: {path}: {exc}") from exc


def text_file_pages(path: Path) -> list[str]:
    key = cache_key("text", path)
    if key not in SOURCE_PAGE_CACHE:
        SOURCE_PAGE_CACHE[key] = path.read_text(encoding="utf-8", errors="replace").split("\f")
    return SOURCE_PAGE_CACHE[key]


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


def template_referenced_assets(archive: zipfile.ZipFile, names: set[str]) -> set[str]:
    """Return media/chart/workbook parts reachable from masters/layouts, not example-slide-only assets."""
    pending = {name for name in names if name.startswith(("ppt/slideMasters/", "ppt/slideLayouts/")) and name.endswith(".xml")}
    visited: set[str] = set()
    assets: set[str] = set()
    while pending:
        source = pending.pop()
        if source in visited:
            continue
        visited.add(source)
        rel_name = f"{posixpath.dirname(source)}/_rels/{posixpath.basename(source)}.rels"
        if rel_name not in names:
            continue
        try:
            root = ET.fromstring(archive.read(rel_name))
        except ET.ParseError:
            continue
        for rel in root:
            if rel.attrib.get("TargetMode") == "External":
                continue
            target = rel.attrib.get("Target", "")
            if not target:
                continue
            part_name = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(posixpath.dirname(source), target))
            if part_name.startswith(("ppt/media/", "ppt/charts/", "ppt/embeddings/", "ppt/diagrams/")):
                assets.add(part_name)
            if part_name in names and part_name not in visited and part_name.endswith((".xml", ".bin")) and not part_name.startswith("ppt/slides/"):
                pending.add(part_name)
    return assets


def inspect_presentation(path: str | Path) -> dict[str, Any]:
    deck = Path(path).resolve()
    try:
        import pptx  # noqa: F401
    except ImportError as exc:
        if exc.name not in ("pptx", "pptx.opc", "pptx.opc.package"):
            raise
        from oxml_deck import inspect_pptx
        report = inspect_pptx(deck)
        report["inspection_backend"] = "stdlib_ooxml"
        report["inspection_limits"] = (
            "Full OOXML part/relationship, placeholder, text, geometry and notes inspection; "
            "PowerPoint application-level repair behavior and unrendered font metrics are not inferred."
        )
        return report
    report: dict[str, Any] = {"file": str(deck), "sha256": sha256_file(deck), "inspected_at": utc_now(),
                              "inspection_backend": "python-pptx"}
    try:
        from pptx import Presentation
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
            referenced_assets = template_referenced_assets(archive, names)
            protected["referenced_assets"] = {
                name: hashlib.sha256(archive.read(name)).hexdigest() for name in sorted(referenced_assets)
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
    probe_deadline = time.monotonic() + args.max_probe_seconds
    input_dir = Path(args.input_dir).resolve()
    work_dir = Path(args.work_dir).resolve()
    output_dir = Path(args.output_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    case_path = input_dir / "case.json"
    task_path = input_dir / "task.md"
    case = json_load(case_path) if case_path.exists() else {}
    task = task_path.read_text(encoding="utf-8") if task_path.exists() else ""
    case_id = case.get("case_id", case.get("id", ""))
    inventory: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION, "created_at": utc_now(), "case_id": case_id,
        "input_dir": str(input_dir), "case_file_present": case_path.exists(), "task_file_present": task_path.exists(),
        "output_contract": case.get("output_contract"), "files": [], "pdf_extractions": {}, "tools": {}, "fonts": [],
        "warnings": [],
    }
    if not case_path.exists() or not task_path.exists():
        inventory["warnings"].append("case.json and task.md must both be read; at least one is absent")
    for executable in ("pdftotext", "pdftoppm", "pdfinfo", "pdffonts", "libreoffice", "soffice", "fc-list", "fc-match"):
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
        if suffix in (".pptx", ".pptm") and time.monotonic() < probe_deadline:
            record["presentation_inspection"] = inspect_presentation(source)
        elif suffix in (".pptx", ".pptm"):
            record["presentation_inspection"] = {"status": "skipped", "reason": "probe time budget exhausted"}
        record["role_hint"] = ("case" if source.name == "case.json" else "task" if source.name == "task.md" else
                               "paper_or_material" if suffix == ".pdf" else "presentation" if suffix in (".pptx", ".pptm") else "resource")
        inventory["files"].append(record)
        if suffix == ".pdf":
            extraction_path = work_dir / "sources" / f"{source.stem}-{record['sha256'][:10]}.txt"
            remaining = probe_deadline - time.monotonic()
            extraction = (extract_pdf(source, extraction_path, timeout=max(1, min(240, int(remaining)))) if remaining > 0 else
                          {"status": "failed", "error": "probe time budget exhausted before PDF extraction"})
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
        pages = text_file_pages(extraction_path)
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
        pages = text_file_pages(text_path)
    elif suffix == ".pptx":
        pages = source_text_from_pptx(source)
    elif suffix == ".docx":
        pages = source_text_from_docx(source)
    elif suffix in (".txt", ".md", ".csv", ".json", ".yaml", ".yml", ".tsv"):
        pages = text_file_pages(source)
    else:
        return "", f"Unsupported evidence text source: {source}"
    page = int(evidence.get("page", 1))
    if page < 1 or page > len(pages):
        return "", f"Evidence page {page} outside 1..{len(pages)} for {source}"
    return pages[page - 1], None


NUMERIC_RE = re.compile(
    r"(?<![\w.])[-+−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?"
    r"(?:\s?(?:%|％|units?|nm|mm|cm|km|ms|min|mM|µM|μM|eV|keV|MeV|GeV|kPa|MPa|GPa|kHz|MHz|GHz|mA|mV|kW|kJ|mol|Hz|Pa|m|K|V|A|W|J|s|h))?(?![\w.])",
    re.IGNORECASE,
)
NUMBER_PART_RE = re.compile(r"^([-+−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?)(.*)$")


def canonical_numeric(token: str) -> tuple[str, str] | None:
    match = NUMBER_PART_RE.match(norm(token).replace(" ", ""))
    if not match:
        return None
    raw, unit = match.groups()
    try:
        value = Decimal(raw.replace(",", "").replace("−", "-"))
        normalized = format(value.normalize(), "f")
    except InvalidOperation:
        return None
    unit = unit.replace("％", "%").replace("µ", "μ").lower()
    return normalized, unit


def numeric_tokens(value: str) -> list[str]:
    return [norm(match.group(0)).replace(" ", "") for match in NUMERIC_RE.finditer(value)]


def numeric_in_text(token: str, text: str) -> bool:
    target = canonical_numeric(token)
    if target is None:
        return False
    for candidate_token in numeric_tokens(text):
        candidate = canonical_numeric(candidate_token)
        if candidate and candidate[0] == target[0] and (not target[1] or not candidate[1] or candidate[1] == target[1]):
            return True
    return False


def iter_claim_objects(slide: dict[str, Any]) -> Iterable[tuple[str, dict[str, Any]]]:
    for index, bullet in enumerate(slide.get("bullets", [])):
        yield f"bullets[{index}]", bullet
    for block_name, block in slide.get("placeholder_text", {}).items():
        values = block if isinstance(block, list) else [block]
        for index, value in enumerate(values):
            if isinstance(value, dict):
                yield f"placeholder_text.{block_name}[{index}]", value
            else:
                yield f"placeholder_text.{block_name}[{index}]", {"text": str(value), "evidence_ids": []}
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
        title_ids = [item for item in slide.get("title_evidence_ids", []) if item in evidence_by_id]
        title_quote = " ".join(norm(evidence_by_id[item].get("quote")) for item in title_ids)
        title_missing = [token for token in numeric_tokens(title) if not numeric_in_text(token, title_quote)]
        if title_missing and role not in ("cover", "agenda", "section", "closing", "qa", "references"):
            errors.append(prefix + " title numeric tokens are absent from title evidence: " + ", ".join(title_missing))
        subtitle = norm(slide.get("subtitle"))
        if subtitle:
            subtitle_ids = [item for item in slide.get("subtitle_evidence_ids", title_ids) if item in evidence_by_id]
            subtitle_quote = " ".join(norm(evidence_by_id[item].get("quote")) for item in subtitle_ids)
            subtitle_missing = [token for token in numeric_tokens(subtitle) if not numeric_in_text(token, subtitle_quote)]
            if subtitle_missing and role not in ("cover", "agenda", "section", "closing", "qa", "references"):
                errors.append(prefix + " subtitle numeric tokens are unsupported: " + ", ".join(subtitle_missing))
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
            for field_name in ("columns", "categories"):
                values = claim.get(field_name, [])
                if isinstance(values, list):
                    text_parts.extend(str(value) for value in values)
            for field_name in ("chart_title", "value_axis_title", "category_axis_title"):
                text_parts.append(str(claim.get(field_name, "")))
            for row in claim.get("rows", []) if isinstance(claim.get("rows"), list) else []:
                if isinstance(row, list):
                    text_parts.extend(str(cell) for cell in row)
            for series in claim.get("series", []) if isinstance(claim.get("series"), list) else []:
                if isinstance(series, dict):
                    text_parts.append(str(series.get("name", "")))
                    text_parts.extend(str(value) for value in series.get("values", []))
                    text_parts.extend(str(value) for value in series.get("x_values", []))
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
        notes_ids = [item for item in slide.get("notes_evidence_ids", list(evidence_by_id)) if item in evidence_by_id]
        notes_quote = " ".join(norm(evidence_by_id[item].get("quote")) for item in notes_ids)
        notes_missing = [token for token in numeric_tokens(str(slide.get("notes", ""))) if not numeric_in_text(token, notes_quote)]
        if notes_missing and slide.get("notes_numeric_check", True) and role not in ("cover", "agenda", "section", "closing", "qa", "references"):
            errors.append(prefix + " speaker-note numeric tokens are unsupported: " + ", ".join(notes_missing))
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
                                 "severity": "error" if ratio > 0.80 else "warning", "issue": "possible_content_overlap",
                                 "intersection_over_smaller_shape": round(ratio, 4),
                                 "note": "Inspect the actual render; deliberate label/picture compositions can be legitimate"})
    return findings


def command_inspect_pptx(args: argparse.Namespace) -> int:
    report = inspect_presentation(args.pptx)
    json_dump(args.out, report)
    print(json.dumps({"status": report.get("status"), "out": str(Path(args.out).resolve()),
                      "slides": report.get("slide_count"), "package_test": report.get("package_test")}, ensure_ascii=False))
    return 0 if report.get("status") == "ok" and report.get("package_test") == "ok" else 2


def decode_png_rgb(data: bytes) -> tuple[int, int, bytes]:
    """Decode non-interlaced 8-bit PNG produced by Poppler, using only the stdlib."""
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Not a PNG")
    position, compressed, palette, header = 8, bytearray(), b"", None
    while position + 12 <= len(data):
        length = struct.unpack(">I", data[position:position + 4])[0]
        if length > len(data) - position - 12:
            raise ValueError("Truncated PNG chunk")
        kind = data[position + 4:position + 8]
        body = data[position + 8:position + 8 + length]
        received_crc = struct.unpack(">I", data[position + 8 + length:position + 12 + length])[0]
        if zlib.crc32(kind + body) & 0xFFFFFFFF != received_crc:
            raise ValueError("PNG chunk CRC mismatch")
        position += length + 12
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            palette = body
        elif kind == b"IDAT":
            compressed.extend(body)
        elif kind == b"IEND":
            break
    if header is None:
        raise ValueError("PNG IHDR missing")
    width, height, depth, color, compression, filtering, interlace = header
    if depth != 8 or compression != 0 or filtering != 0 or interlace != 0 or color not in (0, 2, 3, 4, 6):
        raise ValueError("Unsupported PNG; Poppler 8-bit non-interlaced PNG is required")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
    stride, expected_size = width * channels, (width * channels + 1) * height
    raw = zlib.decompress(bytes(compressed))
    if len(raw) != expected_size:
        raise ValueError("PNG raster length mismatch")
    decoded = bytearray(width * height * channels)
    for row_index in range(height):
        source = row_index * (stride + 1)
        mode, start = raw[source], row_index * stride
        previous = (row_index - 1) * stride
        for x in range(stride):
            value, left, above = raw[source + x + 1], decoded[start + x - channels] if x >= channels else 0, decoded[previous + x] if row_index else 0
            upper_left = decoded[previous + x - channels] if row_index and x >= channels else 0
            if mode == 1:
                value = (value + left) & 255
            elif mode == 2:
                value = (value + above) & 255
            elif mode == 3:
                value = (value + (left + above) // 2) & 255
            elif mode == 4:
                estimate = left + above - upper_left
                dl, da, dul = abs(estimate - left), abs(estimate - above), abs(estimate - upper_left)
                predictor = left if dl <= da and dl <= dul else above if da <= dul else upper_left
                value = (value + predictor) & 255
            elif mode != 0:
                raise ValueError("Unknown PNG row filter")
            decoded[start + x] = value
    rgb = bytearray(width * height * 3)
    for index in range(width * height):
        if color == 3:
            palette_offset = decoded[index] * 3
            if palette_offset + 2 >= len(palette):
                raise ValueError("PNG palette index outside PLTE")
            values = palette[palette_offset:palette_offset + 3]
        elif color in (0, 4):
            values = bytes((decoded[index * channels],)) * 3
        else:
            values = decoded[index * channels:index * channels + 3]
        rgb[index * 3:index * 3 + 3] = values
    return width, height, bytes(rgb)


def stdlib_contact_sheet(pdf: Path, pdftoppm: str, destination: Path) -> dict[str, Any]:
    """Build an honest contact sheet from real PDF rasterization, without Pillow."""
    command, png_files = None, []
    with tempfile.TemporaryDirectory(prefix="slideflow-thumbnails-") as directory:
        thumbnail_prefix = Path(directory) / "thumb"
        command = [pdftoppm, "-png", "-r", "72", "-scale-to-x", "480", "-scale-to-y", "270", str(pdf), str(thumbnail_prefix)]
        completed = run_command(command, timeout=180)
        if completed["returncode"] != 0:
            raise RuntimeError("Real PDF thumbnail generation failed: " + str(completed.get("stderr") or completed.get("error")))
        png_files = sorted(Path(directory).glob("thumb-*.png"), key=lambda path: int(re.fullmatch(r"thumb-(\d+)\.png", path.name).group(1)))
        pages = [(index, *decode_png_rgb(path.read_bytes())) for index, path in enumerate(png_files, 1)]
    if not pages:
        raise RuntimeError("Poppler produced no contact-sheet thumbnails")
    columns = min(3, len(pages))
    rows = (len(pages) + columns - 1) // columns
    sheet_width, sheet_height = columns * 500, rows * 300
    canvas = bytearray(b"\xff" * sheet_width * sheet_height * 3)
    blank_pages = []
    for offset, (page, width, height, pixels) in enumerate(pages):
        dark_pixels = sum(min(pixels[index:index + 3]) < 245 for index in range(0, len(pixels), 3))
        if dark_pixels < max(10, width * height // 1000):
            blank_pages.append(page)
        x_0, y_0 = (offset % columns) * 500 + 10, (offset // columns) * 300 + 24
        for row_index in range(height):
            start = ((y_0 + row_index) * sheet_width + x_0) * 3
            source = row_index * width * 3
            canvas[start:start + width * 3] = pixels[source:source + width * 3]
        # Small deterministic 5x7 raster labels; only the page number is rendered here.
        glyphs = {"S": "01111 10000 10000 01110 00001 00001 11110", "L": "10000 10000 10000 10000 10000 10000 11111",
                  "I": "11111 00100 00100 00100 00100 00100 11111", "D": "11110 10001 10001 10001 10001 10001 11110",
                  "E": "11111 10000 10000 11110 10000 10000 11111", " ": "00000 00000 00000 00000 00000 00000 00000"}
        for digit in "0123456789":
            glyphs[digit] = {0: "01110 10001 10011 10101 11001 10001 01110", 1: "00100 01100 00100 00100 00100 00100 01110",
                2: "01110 10001 00001 00010 00100 01000 11111", 3: "11110 00001 00001 01110 00001 00001 11110",
                4: "00010 00110 01010 10010 11111 00010 00010", 5: "11111 10000 10000 11110 00001 00001 11110",
                6: "00110 01000 10000 11110 10001 10001 01110", 7: "11111 00001 00010 00100 01000 01000 01000",
                8: "01110 10001 10001 01110 10001 10001 01110", 9: "01110 10001 10001 01111 00001 00010 01100"}[int(digit)]
        for character_offset, character in enumerate(f"SLIDE {page}"):
            for row, bits in enumerate(glyphs[character].split()):
                for column, bit in enumerate(bits):
                    if bit == "0":
                        continue
                    for dy in range(2):
                        for dx in range(2):
                            position = (((offset // columns) * 300 + 5 + row * 2 + dy) * sheet_width +
                                        (offset % columns) * 500 + 10 + character_offset * 12 + column * 2 + dx) * 3
                            canvas[position:position + 3] = b"\0\0\0"
    scanlines = bytearray()
    for row in range(sheet_height):
        scanlines.extend(b"\0")
        scanlines.extend(canvas[row * sheet_width * 3:(row + 1) * sheet_width * 3])
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
    encoded = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", sheet_width, sheet_height, 8, 2, 0, 0, 0)) +
               chunk(b"IDAT", zlib.compress(bytes(scanlines), 6)) + chunk(b"IEND", b""))
    destination.write_bytes(encoded)
    # Verify that every emitted row can be read back before binding its hash.
    decoded_width, decoded_height, _ = decode_png_rgb(encoded)
    if (decoded_width, decoded_height) != (sheet_width, sheet_height):
        raise RuntimeError("Contact-sheet PNG round-trip failed")
    return {"backend": "stdlib_png", "page_count": len(pages), "thumbnail_command": command,
            "blank_page_candidates": blank_pages}


def audit_ooxml_saved_slides(report: dict[str, Any], plan: dict[str, Any], min_font_pt: float) -> tuple[int, dict[str, list[list[int]]]]:
    """Audit saved OOXML directly; no third-party presentation object is required."""
    inspection = report["structural"]["inspection"]
    slides = inspection.get("slides", [])
    title_positions: dict[str, list[list[int]]] = {}
    for slide_number, slide in enumerate(slides, 1):
        layout_name = slide.get("layout_name", "")
        for shape in slide.get("shapes", []):
            if shape.get("hidden"):
                continue
            geometry = shape.get("geometry")
            if not geometry or any(geometry.get(key) is None for key in ("left", "top", "width", "height")):
                report["geometry"]["findings"].append({"slide": slide_number, "shape": shape.get("name"),
                    "severity": "warning", "issue": "geometry_unresolved_by_ooxml_inspector",
                    "note": "This cannot be certified by shape XML alone; inspect the actual render."})
            else:
                left, top, width, height = (int(geometry[key]) for key in ("left", "top", "width", "height"))
                if left < -1000 or top < -1000 or left + width > int(inspection.get("slide_width_emu", 0)) + 1000 \
                        or top + height > int(inspection.get("slide_height_emu", 0)) + 1000:
                    report["geometry"]["findings"].append({"slide": slide_number, "shape": shape.get("name"),
                                                           "severity": "error", "issue": "outside_slide_bounds"})
            if shape.get("placeholder_type") in ("title", "ctrTitle"):
                if geometry:
                    title_positions.setdefault(layout_name, []).append([slide_number] + [int(geometry[key]) for key in ("left", "top", "width", "height")])
            for run in shape.get("font_runs", []):
                if float(run["size_pt"]) < min_font_pt and norm(run.get("text")):
                    issue = "table_cell_font_below_requested_floor" if shape.get("has_table") else "explicit_font_below_requested_floor"
                    report["geometry"]["findings"].append({"slide": slide_number, "shape": shape.get("name"),
                        "severity": "warning", "issue": issue, "font_pt": run["size_pt"], "text": norm(run.get("text"))[:120]})
        for picture in slide.get("pictures", []):
            pixels = picture.get("native_pixels")
            geometry = picture.get("geometry")
            if not pixels or not geometry:
                report["warnings"].append(f"Slide {slide_number} picture {picture.get('name')}: inspect aspect ratio in real render; intrinsic PNG/JPEG dimensions unavailable")
                continue
            crop = picture["crop_percentages"]
            visible_width = pixels[0] * max(0.0, 1.0 - crop["left"] - crop["right"])
            visible_height = pixels[1] * max(0.0, 1.0 - crop["top"] - crop["bottom"])
            if visible_width <= 0 or visible_height <= 0 or int(geometry["width"]) <= 0 or int(geometry["height"]) <= 0:
                report["geometry"]["findings"].append({"slide": slide_number, "shape": picture["name"],
                                                       "severity": "error", "issue": "degenerate_picture_crop"})
                continue
            distortion = abs((int(geometry["width"]) / int(geometry["height"])) / (visible_width / visible_height) - 1)
            if distortion > 0.025:
                report["geometry"]["findings"].append({"slide": slide_number, "shape": picture["name"],
                    "severity": "error", "issue": "picture_aspect_distortion", "relative_error": round(distortion, 5)})
        if plan and slide_number <= len(plan.get("slides", [])):
            expected_notes = norm(plan["slides"][slide_number - 1].get("notes"))
            if expected_notes and expected_notes not in norm(slide.get("notes_text")):
                report["structural"]["status"] = "failed"
                report["warnings"].append(f"Slide {slide_number} speaker notes missing or stale")
    reporting_shapes = []
    for slide_number, slide in enumerate(slides, 1):
        visible = [shape for shape in slide.get("shapes", []) if not shape.get("hidden") and shape.get("geometry")
                   and (norm(shape.get("text")) or shape.get("has_table") or shape.get("has_chart") or shape.get("object_type") == "pic")]
        for first_index, first in enumerate(visible):
            first_box = first["geometry"]
            for second in visible[first_index + 1:]:
                second_box = second["geometry"]
                left = max(int(first_box["left"]), int(second_box["left"]))
                top = max(int(first_box["top"]), int(second_box["top"]))
                right = min(int(first_box["left"] + first_box["width"]), int(second_box["left"] + second_box["width"]))
                bottom = min(int(first_box["top"] + first_box["height"]), int(second_box["top"] + second_box["height"]))
                if right <= left or bottom <= top:
                    continue
                smaller = min(int(first_box["width"] * first_box["height"]), int(second_box["width"] * second_box["height"]))
                ratio = (right - left) * (bottom - top) / smaller if smaller else 0
                if ratio > 0.15:
                    report["geometry"]["findings"].append({"slide": slide_number, "shapes": [first["name"], second["name"]],
                        "severity": "error" if ratio > 0.80 else "warning", "issue": "possible_content_overlap",
                        "intersection_over_smaller_shape": round(ratio, 4),
                        "note": "Inspect the actual render; source-migration overlap or inherited labels need Agent review"})
    return len(slides), title_positions


def bind_build_report(args: argparse.Namespace, plan: dict[str, Any], plan_path: Path | None,
                      deck: Path, inspection: dict[str, Any]) -> dict[str, Any]:
    """Bind, rather than invent, the compiler's source-to-saved native verification."""
    migration_required = any(slide.get("source_slide") or any(visual.get("source_shape") is not None
                         for visual in slide.get("visuals", [])) for slide in plan.get("slides", []))
    candidates = [Path(args.build_report).resolve()] if getattr(args, "build_report", None) else []
    if plan_path is not None and plan_path.name == "plan.json" and not candidates:
        conventional = plan_path.parent / "build.json"
        if conventional.is_file():
            candidates.append(conventional.resolve())
    if not candidates:
        result = {"status": "not_supplied",
                  "scope": "Audit inspected the final PPTX structure. No hash-bound compiler report was supplied."}
        if migration_required:
            result.update({"status": "failed", "error": "adapt_start_deck requires --build-report with post-save native-object verification"})
        return result
    build = json_load(candidates[0])
    result: dict[str, Any] = {"status": "bound", "build_report": str(candidates[0]),
                              "compiler_backend": build.get("backend", "legacy_python-pptx"),
                              "scope": "This record binds the compiler's post-save source-object comparison to the deck and plan; it is not a second independent source artifact comparison."}
    errors = []
    if build.get("status", "built" if build.get("completed_at") else None) != "built":
        errors.append("Build report does not describe a completed build")
    if build.get("output_sha256") != sha256_file(deck):
        errors.append("Build-report output_sha256 differs from the audited PPTX; rebuild and rerun the build report")
    if build.get("plan_sha256"):
        if build["plan_sha256"] != sha256_file(plan_path or "missing-plan"):
            errors.append("Build-report plan_sha256 differs from the audited source plan")
    else:
        result["plan_binding"] = "legacy report has no plan hash; notes, objects and deck hash are checked, but full plan identity requires rebuilding"
    if int(build.get("saved_slide_count", -1)) != int(inspection.get("slide_count", -2)):
        errors.append("Saved slide count differs between build report and final PPTX inspection")
    if getattr(args, "template", None) and build.get("template_sha256"):
        template = Path(args.template).resolve()
        if not template.is_file() or sha256_file(template) != build["template_sha256"]:
            errors.append("The audited template differs from the build-report template hash")
    starting = build.get("starting_deck")
    if starting:
        start_path = Path(starting)
        result["starting_deck_sha256"] = build.get("starting_deck_sha256")
        if start_path.is_file():
            if sha256_file(start_path) != build.get("starting_deck_sha256"):
                errors.append("The current starting deck differs from its hash-bound build input")
            else:
                result["starting_deck_available_and_hash_matches"] = True
        else:
            result["starting_deck_verification"] = "source path unavailable during audit; compiler evidence has been bound but not rederived"
    if starting and build.get("mode"):
        result["mode"] = build["mode"]
    saved_by_number = {int(item.get("slide_number", 0)): item for item in inspection.get("slides", [])}
    stdlib_checks = list(build.get("roundtrip_validation", {}).get("native_migration_checks", []))
    for check in stdlib_checks:
        if check.get("status") not in ("verified", "structure_and_relationships_verified"):
            errors.append(f"Slide {check.get('slide_number')} has an unverified stdlib native-object migration")
    expected_reference_count = 0
    bound_reference_count = 0
    post_save_checks = []
    for number, slide in enumerate(plan.get("slides", []), 1):
        actual = saved_by_number.get(number, {})
        if len(slide.get("charts", [])) > actual.get("native_chart_count", 0):
            errors.append(f"Slide {number} has fewer saved native charts than the plan")
        if len(slide.get("tables", [])) > actual.get("native_table_count", 0):
            errors.append(f"Slide {number} has fewer saved native tables than the plan")
        compiled_slide = next((item for item in build.get("slides", []) if int(item.get("slide_number", 0)) == number), {})
        for check in compiled_slide.get("post_save_native_verification", []):
            post_save_checks.append({"slide": number, **check})
            if check.get("status") != "verified":
                errors.append(f"Slide {number} has an unresolved post-save native migration mismatch")
        for visual in slide.get("visuals", []):
            if visual.get("source_shape") is None:
                continue
            expected_reference_count += 1
            reference = next((item for item in compiled_slide.get("objects", [])
                              if (item.get("source_shape") is not None or item.get("source_shape_id") is not None or item.get("source_shape_name")) and
                              str(item.get("status", "")).startswith("verified") and
                              (str(item.get("source_shape_id", "")) == str(visual["source_shape"]) or
                               str(item.get("source_shape_name", "")) == str(visual["source_shape"]))), None)
            if reference is None:
                errors.append(f"Slide {number} source_shape {visual['source_shape']!r} lacks a verified compiler migration reference")
            else:
                bound_reference_count += 1
        for record in compiled_slide.get("migration", {}).get("native_migration_checks", []):
            if record.get("status") not in ("verified", "structure_and_relationships_verified"):
                errors.append(f"Slide {number} has an unverified stdlib native-object migration")
        if len(compiled_slide.get("objects", [])) == 0 and len(build.get("slides", [])) == 0:
            errors.append(f"Slide {number} is absent from the build report")
    result.update({"plan_sha256": build.get("plan_sha256"), "deck_sha256": build.get("output_sha256"),
                   "post_save_native_checks": post_save_checks + stdlib_checks,
                   "verified_source_shape_reference_count": bound_reference_count,
                   "expected_source_shape_reference_count": expected_reference_count})
    if migration_required and build.get("mode") != "adapt_start_deck":
        errors.append("The plan requires source-deck adaptation but the bound compiler mode differs")
    if migration_required and not any(item.get("migration") for item in build.get("slides", [])):
        errors.append("The plan requires adaptation but no migration ledger is present")
    if errors:
        result.update({"status": "failed", "errors": errors})
    return result


def command_audit(args: argparse.Namespace) -> int:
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
    if args.review_record:
        review = json_load(args.review_record)
        if not isinstance(review, dict):
            raise ValueError("Review record must be a JSON object")
        if review.get("deck_sha256") != report["deck_sha256"]:
            raise ValueError("Review record deck_sha256 does not match the PPTX being audited")
        report["review"] = review
        if isinstance(review.get("scientific_review"), dict):
            report["scientific_review"] = review["scientific_review"]
        if isinstance(review.get("visual_review"), dict):
            report["visual_review"] = review["visual_review"]
    inspection = inspect_presentation(deck)
    report["structural"]["inspection"] = inspection
    if inspection.get("status") != "ok" or inspection.get("package_test") != "ok":
        report["structural"]["status"] = "failed"
        for key in ("error", "package_error"):
            if inspection.get(key):
                report["warnings"].append(f"PPTX inspection {key}: {inspection[key]}")
    else:
        report["structural"]["status"] = "passed"
    if inspection.get("inspection_backend") == "stdlib_ooxml":
        saved_slide_count, title_positions = audit_ooxml_saved_slides(report, plan, args.min_font_pt)
    else:
        try:
            from pptx import Presentation
            presentation = Presentation(str(deck))
        except ImportError:
            report["structural"]["status"] = "failed"
            raise RuntimeError("Inspection backend and available presentation readers disagree; audit cannot certify this deck")
        saved_slide_count = len(presentation.slides)
        slide_width, slide_height = int(presentation.slide_width), int(presentation.slide_height)
        title_positions = {}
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
                if getattr(shape, "has_table", False):
                    for row in shape.table.rows:
                        for cell in row.cells:
                            for paragraph in cell.text_frame.paragraphs:
                                for run in paragraph.runs:
                                    if run.font.size is not None and run.font.size.pt < args.min_font_pt and norm(run.text):
                                        report["geometry"]["findings"].append({"slide": slide_number, "shape": shape.name, "severity": "warning",
                                            "issue": "table_cell_font_below_requested_floor", "font_pt": run.font.size.pt, "text": norm(run.text)[:120]})
            if plan and slide_number <= len(plan.get("slides", [])):
                expected_notes = norm(plan["slides"][slide_number - 1].get("notes"))
                if expected_notes:
                    notes_text = ""
                    if getattr(slide, "has_notes_slide", False):
                        notes_text = slide.notes_slide.notes_text_frame.text
                    if norm(expected_notes) not in norm(notes_text):
                        report["structural"]["status"] = "failed"
                        report["warnings"].append(f"Slide {slide_number} speaker notes missing or stale")
    report["structural"]["native_comparison"] = bind_build_report(args, plan, plan_path, deck, inspection)
    if report["structural"]["native_comparison"].get("status") == "failed":
        report["structural"]["status"] = "failed"
        comparison = report["structural"]["native_comparison"]
        report["warnings"].extend(comparison.get("errors", [comparison.get("error", "Native comparison failed")]))
    expected_slides = len(plan.get("slides", [])) if plan else None
    if expected_slides is not None and saved_slide_count != expected_slides:
        report["structural"]["status"] = "failed"
        report["warnings"].append(f"PPTX slide count {saved_slide_count} != plan {expected_slides}")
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
        for label in ("masters", "layouts", "themes", "referenced_assets"):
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
        render_deadline = time.monotonic() + args.max_render_seconds
        pdf = render_dir / (deck.stem + ".pdf")
        attempts = []
        for attempt_number in (1, 2):
            remaining = render_deadline - time.monotonic()
            if remaining <= 0:
                break
            profile = Path(tempfile.mkdtemp(prefix="slideflow-lo-profile-"))
            command = [str(renderer), "--headless", f"-env:UserInstallation={profile.as_uri()}", "--convert-to", "pdf", "--outdir", str(render_dir), str(deck)]
            conversion = run_command(command, timeout=max(1, min(args.render_timeout, int(remaining))))
            conversion["attempt"] = attempt_number
            attempts.append(conversion)
            shutil.rmtree(profile, ignore_errors=True)
            if conversion["returncode"] == 0 and pdf.exists() and pdf.stat().st_size > 0:
                break
            if pdf.exists():
                pdf.unlink()
        report["render"]["conversion_attempts"] = attempts
        report["render"]["conversion"] = attempts[-1] if attempts else {"returncode": None, "error": "Render time budget exhausted before conversion"}
        if not attempts or attempts[-1]["returncode"] != 0 or not pdf.exists() or pdf.stat().st_size == 0:
            report["render"].update({"status": "failed", "error": "Real PPTX to PDF conversion failed after at most one isolated-profile retry"})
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
            if renderer_png and render_deadline > time.monotonic():
                prefix = render_dir / "slide"
                remaining = max(1, min(args.render_timeout, int(render_deadline - time.monotonic())))
                png_run = run_command([renderer_png, "-png", "-r", str(args.preview_dpi), str(pdf), str(prefix)], timeout=remaining)
                pngs = sorted(render_dir.glob("slide-*.png"), key=lambda path: int(re.fullmatch(r"slide-(\d+)\.png", path.name).group(1)))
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
                        try:
                            contact = render_dir / "contact-sheet.png"
                            fallback_contact = stdlib_contact_sheet(pdf, renderer_png, contact)
                            report["render"].update(fallback_contact)
                            report["render"]["contact_sheet"] = str(contact)
                            report["render"]["contact_sheet_sha256"] = sha256_file(contact)
                            blank_pages = fallback_contact["blank_page_candidates"]
                            if blank_pages:
                                report["warnings"].append("Blank/near-blank render candidates: " + ", ".join(map(str, blank_pages)))
                        except (OSError, ValueError, RuntimeError) as exc:
                            report["render"]["contact_sheet_status"] = "unavailable"
                            report["render"]["contact_sheet_error"] = str(exc)
                            report["warnings"].append("Pillow unavailable and the real-PDF stdlib contact-sheet path did not complete; inspect every real per-page PNG")
            else:
                report["render"]["status"] = "partial" if not renderer_png else "failed"
                message = "pdftoppm unavailable; PDF exists but no real PNG previews" if not renderer_png else "Render time budget exhausted before PNG generation"
                report["render"]["error"] = message
                report["warnings"].append(message)
            if pdf_pages is not None and pdf_pages != saved_slide_count:
                report["render"]["status"] = "failed"
                report["render"]["error"] = f"PDF pages {pdf_pages} != PPTX slides {saved_slide_count}"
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
                        if title_expected and not exported_text_contains(title_expected, page_text):
                            title_findings.append({"slide": index + 1, "title": title_expected,
                                                   "note": "May indicate clipping, conversion, glyph or text-extraction failure; inspect PNG"})
                    report["render"]["title_text_not_extracted"] = title_findings
                    if title_findings:
                        report["warnings"].append("Some expected title text was not extracted from rendered PDF; visually inspect those pages")
    if plan:
        slides = plan.get("slides", [])
        roles = [str(item.get("role", "content")) for item in slides]
        claims = [(path, item) for item in slides for path, item in iter_claim_objects(item)]
        claims_with_evidence = [path for path, item in claims if item.get("evidence_ids")]
        evidence_records = [item for item in slides for item in item.get("evidence", [])]
        action_titles = [item for item in slides
                         if norm(item.get("title")) and len(norm(item.get("title"))) >= 8 and norm(item.get("title")).lower() not in GENERIC_TITLES]
        agent_review = "present" if isinstance(report.get("review"), dict) else "required"
        report["coverage_evidence"] = {
            "purpose": "Deterministic presence record for the six scored rubric elements; presence is not correctness and agent review remains required.",
            "paper_narrative": {"slide_count": len(slides), "roles": roles, "content_slide_count": len([r for r in roles if r not in ("cover", "agenda", "section", "closing", "qa", "references")]),
                                "action_title_count": len(action_titles), "title_evidence_page_count": len([s for s in slides if s.get("title_evidence_ids")]),
                                "agent_review": agent_review},
            "page_structure": {"per_slide": [{"slide": index + 1, "role": role, "layout_used": next((item.get("layout_name") for item in inspection.get("slides", []) if item.get("slide_number") == index + 1), None),
                                              "bullets": len(item.get("bullets", [])), "visuals": len(item.get("visuals", [])),
                                              "tables": len(item.get("tables", [])), "charts": len(item.get("charts", []))}
                                             for index, (item, role) in enumerate(zip(slides, roles))]},
            "figure_citation": {"visual_count": sum(len(item.get("visuals", [])) for item in slides),
                                "table_count": sum(len(item.get("tables", [])) for item in slides),
                                "chart_count": sum(len(item.get("charts", [])) for item in slides),
                                "evidence_record_count": len(evidence_records),
                                "evidence_with_locator_count": len([e for e in evidence_records if norm(e.get("locator"))]),
                                "claim_count": len(claims), "claim_with_evidence_count": len(claims_with_evidence)},
            "talk_track": {"slides_with_notes_in_plan": len([s for s in slides if norm(s.get("notes"))]),
                           "total_duration_seconds": sum(float(s.get("duration_seconds", 0) or 0) for s in slides),
                           "timing_seconds": plan.get("timing_seconds"),
                           "notes_verified_against_deck": report.get("structural", {}).get("status")},
            "template_constraint": {"masters": len(inspection.get("masters", [])), "layouts": len(next(iter(inspection.get("masters", [])), {}).get("layouts", [])),
                                   "relationship_chains": inspection.get("relationship_chains"),
                                   "template_preservation_labels": list((report.get("structural", {}).get("template_preservation") or {}).keys())},
            "export_render": {"pdf_sha256_present": bool(report.get("render", {}).get("pdf_sha256")),
                              "pdf_page_count": report.get("render", {}).get("pdf_page_count"),
                              "png_page_count": len(report.get("render", {}).get("png_pages", [])),
                              "contact_sheet_present": bool(report.get("render", {}).get("contact_sheet")),
                              "unembedded_font_candidates": report.get("render", {}).get("unembedded_font_candidates", [])},
        }
    report["output_freshness"] = {"deck_mtime": deck.stat().st_mtime, "audit_mtime": time.time()}
    output_path = Path(args.out).resolve()
    json_dump(output_path, report)
    if plan:
        emit_evidence_map(plan, deck, output_path.parent / "evidence_map.json", report, plan_path.parent)
    summary = {"audit": str(output_path), "structural": report["structural"].get("status"),
               "geometry": report["geometry"].get("status"), "render": report["render"].get("status"),
               "warnings": report["warnings"]}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    hard_failure = report["structural"].get("status") == "failed" or report["geometry"].get("status") == "failed" or report["render"].get("status") == "failed"
    return 2 if hard_failure else 0


def emit_evidence_map(plan: dict[str, Any], deck: Path, destination: Path, audit: dict[str, Any],
                      plan_dir: Path | None = None) -> None:
    records = []
    provenance_warnings = []
    for number, slide in enumerate(plan.get("slides", []), 1):
        visual_assets = []
        for visual_index, visual in enumerate(slide.get("visuals", [])):
            asset: dict[str, Any] = {"visual_index": visual_index, "source_slide": visual.get("source_slide", slide.get("source_slide")),
                                     "source_shape": visual.get("source_shape"), "declared_path": visual.get("path")}
            if visual.get("path"):
                image_path = Path(str(visual["path"]))
                if not image_path.is_absolute() and plan_dir is not None:
                    image_path = (plan_dir / image_path).resolve()
                if image_path.exists() and image_path.is_file():
                    asset.update({"path": str(image_path), "sha256": sha256_file(image_path), "bytes": image_path.stat().st_size})
                    sidecar_value = visual.get("provenance_sidecar", str(image_path) + ".json")
                    sidecar = Path(sidecar_value)
                    if not sidecar.is_absolute() and plan_dir is not None:
                        sidecar = plan_dir / sidecar
                    if sidecar.exists():
                        asset["crop_provenance"] = json_load(sidecar)
                    else:
                        provenance_warnings.append(f"slide {number} visual[{visual_index}] has no crop/provenance sidecar; original uncropped image or provenance must be reviewed")
            visual_assets.append(asset)
        claims = [{"path": path, "text": item.get("text", item.get("caption", "")),
                   "evidence_ids": item.get("evidence_ids", []), "data": copy.deepcopy(item)}
                  for path, item in iter_claim_objects(slide)]
        records.append({
            "slide_number": number, "slide_id": slide.get("slide_id"), "role": slide.get("role"),
            "title": slide.get("title"), "layout_requested": slide.get("layout"),
            "layout_used": next((item.get("layout_name") for item in audit.get("structural", {}).get("inspection", {}).get("slides", [])
                                  if item.get("slide_number") == number), None),
            "title_evidence_ids": slide.get("title_evidence_ids", []),
            "claims": claims, "visual_assets": visual_assets,
            "source_slide": slide.get("source_slide"), "migration": copy.deepcopy(slide.get("migration", {})),
            "evidence": slide.get("evidence", []), "notes": slide.get("notes", ""),
            "duration_seconds": slide.get("duration_seconds"), "uncertainty": slide.get("uncertainty", []),
            "changes": slide.get("changes", []),
        })
    json_dump(destination, {"schema_version": SCHEMA_VERSION, "case_id": plan.get("case_id", ""),
                            "presentation": str(deck), "presentation_sha256": sha256_file(deck),
                            "created_at": utc_now(), "slide_count": len(records), "slides": records,
                            "visual_provenance_warnings": provenance_warnings,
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
            known_value = value_for_field(name, context)
            if name in required and supplied is None and known_value is None:
                result[name] = None
                missing.append(path + "." + name + " (required semantics were not supplied)")
                continue
            value, child_missing = fill_contract(subschema, supplied, context, path + "." + name)
            if name in result or name in required or value is not None:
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
        # Unknown semantics must not be fabricated as a numeric zero, false or empty evidence list.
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


def finding_is_resolved(audit: dict[str, Any], kind: str, slide: int) -> bool:
    for item in audit.get("review", {}).get("resolved_findings", []):
        if item.get("kind") == kind and int(item.get("slide", -1)) == slide and norm(item.get("reason")):
            return True
    return False


def complete_review_errors(audit: dict[str, Any], case_id: str) -> list[str]:
    review = audit.get("review")
    if not isinstance(review, dict):
        return ["complete requires an Agent-authored review record bound to this deck; actual output remains partial"]
    errors = []
    slide_count = int(audit.get("structural", {}).get("inspection", {}).get("slide_count", 0))
    expected_status = "reviewed"
    if review.get("deck_sha256") != audit.get("deck_sha256"):
        errors.append("review record is not bound to the audited deck SHA-256")
    if not norm(review.get("reviewer")) or not norm(review.get("reviewed_at")):
        errors.append("review record requires reviewer and reviewed_at")
    for section, label in (("scientific_review", "scientific"), ("visual_review", "visual")):
        if review.get(section, {}).get("status") != expected_status:
            errors.append(f"{label} review status is not {expected_status}")
    pages = review.get("pages", [])
    if not isinstance(pages, list):
        return errors + ["review pages must be an array"]
    reviewed_pages = {int(item.get("slide", -1)) for item in pages if isinstance(item, dict) and str(item.get("slide", "")).lstrip("-").isdigit()}
    if len(pages) != slide_count or reviewed_pages != set(range(1, slide_count + 1)):
        errors.append("review record must contain every rendered slide exactly")
    for page in pages:
        if not isinstance(page, dict) or not str(page.get("slide", "")).lstrip("-").isdigit():
            errors.append("review page entries require integer slide identifiers")
            continue
        slide = int(page.get("slide", -1))
        if page.get("visual_status") != expected_status or page.get("scientific_status") not in (expected_status, "not_applicable"):
            errors.append(f"review slide {slide} lacks explicit scientific/visual disposition")
        if not norm(page.get("note")):
            errors.append(f"review slide {slide} lacks a source/render-specific note")
    return errors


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
    elif args.audit:
        preview_errors.append("Audit has no hash-bound PNG page list; unrelated directories are not searched for substitutes")
    expected_page_count = audit.get("structural", {}).get("inspection", {}).get("slide_count")
    if expected_page_count and len(render.get("png_pages", [])) != expected_page_count:
        preview_errors.append(f"Rendered PNG page count {len(render.get('png_pages', []))} != PPTX slide count {expected_page_count}")
    previews = [str(path.relative_to(output_dir)) if path.is_relative_to(output_dir) else str(path)
                for path in preview_paths]
    status = args.status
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
    if pdf and pdf.exists() and render.get("pdf_sha256") and sha256_file(pdf) != render.get("pdf_sha256"):
        failures.append("rendered PDF hash differs from audit")
    if pdf and pdf.exists() and not render.get("pdf_sha256"):
        failures.append("rendered PDF has no audit hash")
    if audit.get("structural", {}).get("status") == "failed" or render.get("status") != "rendered":
        failures.append("structural/render checks are not all in a successfully rendered state")
    for finding in audit.get("geometry", {}).get("findings", []):
        if finding.get("severity") == "error" and not finding_is_resolved(audit, finding.get("issue", ""), int(finding.get("slide", -1))):
            failures.append(f"unresolved geometry error on slide {finding.get('slide')}: {finding.get('issue')}")
    for slide in render.get("blank_page_candidates", []):
        if not finding_is_resolved(audit, "blank_page", int(slide)):
            failures.append(f"blank/near-blank rendered page unresolved: slide {slide}")
    for item in render.get("title_text_not_extracted", []):
        slide = int(item.get("slide", -1))
        if not finding_is_resolved(audit, "title_text_not_extracted", slide):
            failures.append(f"rendered title extraction unresolved: slide {slide}")
    if status == "complete":
        failures.extend(complete_review_errors(audit, case_id))
    if status == "complete" and failures:
        status = "partial"
    supplied_uncertainty = draft.get("uncertainty", [])
    if not isinstance(supplied_uncertainty, list):
        supplied_uncertainty = [str(supplied_uncertainty)]
    uncertainty = list(supplied_uncertainty)
    if status != "complete":
        uncertainty.extend(item for item in failures if item not in uncertainty)
        if not any("See result.checks" in item for item in uncertainty):
            uncertainty.append("See result.checks and change records for unresolved limits.")
    evidence_content = json_load(evidence_map) if evidence_map.exists() else {}
    page_records = evidence_content.get("slides", []) if isinstance(evidence_content, dict) else []
    pptx_record = next((item for item in artifacts if item["media_type"].endswith("presentation")), None)
    pdf_record = next((item for item in artifacts if item["media_type"] == "application/pdf"), None)
    context = {
        "case_id": case_id, "status": status,
        "message": draft.get("message", "Complete deliverables generated; scientific and visual review must be read in the audit." if status == "complete" else "Partial deliverable; inspect uncertainty, checks and missing artifacts."),
        "uncertainty": uncertainty,
        "sources": draft.get("sources", []), "changes": draft.get("changes", []),
        "artifact_list": artifacts,
        "pptx": pptx_record or "", "pdf": pdf_record or "",
        "pptx_path": pptx_record.get("path", "") if pptx_record else "",
        "pdf_path": pdf_record.get("path", "") if pdf_record else "",
        "previews": previews, "evidence_map": artifact_record(output_dir, evidence_map, "application/json") or "",
        "content_map": page_records,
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
            # The actual command/artifact state overrides any contradictory draft label.
            result["status"] = status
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
    if isinstance(result, dict) and result.get("status") != "complete" and "uncertainty" in result:
        existing = result.get("uncertainty", [])
        if not isinstance(existing, list):
            existing = [str(existing)]
        result["uncertainty"] = existing + [item for item in context["uncertainty"] if item not in existing]
    result_path = output_dir / "result.json"
    json_dump(result_path, result)
    json_dump(output_dir / "delivery_manifest.json", {"schema_version": SCHEMA_VERSION, "created_at": utc_now(),
              "case_id": case_id, "status": result.get("status", status) if isinstance(result, dict) else status,
              "artifacts": artifacts, "previews": previews, "unresolved_contract_fields": missing,
              "contract_schema_errors": schema_errors, "preview_integrity_errors": preview_errors,
              "finalization_failures": failures,
              "audit_deck_sha256": audit.get("deck_sha256"), "actual_deck_sha256": sha256_file(deck) if deck and deck.exists() else None,
              "audit_pdf_sha256": render.get("pdf_sha256"), "actual_pdf_sha256": sha256_file(pdf) if pdf and pdf.exists() else None})
    reproduction = {"schema_version": SCHEMA_VERSION, "created_at": utc_now(), "case_id": case_id,
                    "status": result.get("status", status) if isinstance(result, dict) else status,
                    "deck_sha256": sha256_file(deck) if deck and deck.exists() else None,
                    "pdf_sha256": sha256_file(pdf) if pdf and pdf.exists() else None,
                    "audit_pdf_sha256": render.get("pdf_sha256"), "png_count": len(render.get("png_pages", [])),
                    "png_sha256": render.get("png_sha256", {}), "evidence_map_sha256": sha256_file(evidence_map) if evidence_map.exists() else None,
                    "audit_report_sha256": sha256_file(Path(args.audit)) if args.audit and Path(args.audit).exists() else None,
                    "environment": {"python": sys.version.split()[0],
                                    "render_command_used": (render.get("conversion") or {}).get("command", [])[:3] or None},
                    "reproduction_commands": [
                        "python3 scripts/slideflow.py probe --input-dir /input --work-dir /app/work --output-dir /app/output",
                        "python3 scripts/slideflow.py validate-plan --plan /app/work/plan.json --inventory /app/work/inventory.json --input-dir /input",
                        "python3 scripts/deck_compiler.py --plan /app/work/plan.json --template ACTUAL_TEMPLATE.pptx --mode from_template --output /app/output/presentation.pptx --report /app/work/build.json",
                        "python3 scripts/slideflow.py audit --deck /app/output/presentation.pptx --plan /app/work/plan.json --template ACTUAL_TEMPLATE.pptx --render-dir /app/output/preview --out /app/output/qa_report.json [--review-record /app/work/review-record.json]",
                        "python3 scripts/slideflow.py finalize --case /input/case.json --output-dir /app/output --deck /app/output/presentation.pptx --audit /app/output/qa_report.json --status complete",
                    ],
                    "note": "Hashes bind this record to the exact deck/PDF/PNG and reports; command list is the canonical template, not a claim about undocumented manual steps."}
    json_dump(output_dir / "reproducibility.json", reproduction)
    print(json.dumps({"result": str(result_path), "status": result.get("status") if isinstance(result, dict) else status,
                      "unresolved_contract_fields": missing, "artifacts": len(artifacts), "previews": len(previews)}, ensure_ascii=False, indent=2))
    return 0 if not missing else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=SCHEMA_VERSION)
    sub = parser.add_subparsers(dest="command", required=True)
    probe = sub.add_parser("probe", help="Inventory actual inputs, tools, fonts and PDF text")
    probe.add_argument("--input-dir", default="/input")
    probe.add_argument("--work-dir", default="/app/work")
    probe.add_argument("--output-dir", default="/app/output")
    probe.add_argument("--max-probe-seconds", type=int, default=120)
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
    audit.add_argument("--build-report", help="Hash-bound compiler build report; required for native source-deck migration review")
    audit.add_argument("--review-record", help="Agent-authored source/visual review bound to deck_sha256; unresolved findings stay visible")
    audit.add_argument("--render-dir", required=True)
    audit.add_argument("--out", required=True)
    audit.add_argument("--renderer")
    audit.add_argument("--render-timeout", type=int, default=240)
    audit.add_argument("--max-render-seconds", type=int, default=420, help="Shared cap for conversion retry and PNG generation")
    audit.add_argument("--preview-dpi", type=int, default=120)
    audit.add_argument("--min-font-pt", type=float, default=12.0)
    audit.set_defaults(func=command_audit)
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
