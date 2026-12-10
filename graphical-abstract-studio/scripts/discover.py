#!/usr/bin/env python3
"""Discover actual case materials and produce source-reading artifacts.

Reads the real case/task and input directory; never infers scientific content from
file names. Extracts every PDF with pdftotext, locates explicitly requested figure
pages, renders those pages when pdftoppm is available, inventories CSV columns and
SVG IDs, and records unavailable tools instead of claiming success.

Usage:
  python3 discover.py --case /input/case.json --task /input/task.md \
      --input-dir /input --out-dir /app/work/discovery
Exit: 0 inventory written; 2 unreadable case or invalid arguments.
"""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

PDF_SUFFIXES = {".pdf"}
CSV_SUFFIXES = {".csv", ".tsv"}
SVG_SUFFIXES = {".svg"}
RASTER_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".gif"}
TEXT_SUFFIXES = {".txt", ".md", ".json", ".yaml", ".yml", ".xml", ".html", ".htm"}
PATH_SUFFIXES = PDF_SUFFIXES | CSV_SUFFIXES | SVG_SUFFIXES | RASTER_SUFFIXES | TEXT_SUFFIXES


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(command, timeout=120):
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return subprocess.CompletedProcess(command, 2, "", str(exc))


def case_references(value):
    if isinstance(value, dict):
        for child in value.values():
            yield from case_references(child)
    elif isinstance(value, list):
        for child in value:
            yield from case_references(child)
    elif isinstance(value, str):
        candidate = value.strip()
        if candidate and len(candidate) < 1000 and Path(candidate).suffix.lower() in PATH_SUFFIXES:
            yield candidate


def material_files(input_dir, case, case_path):
    files = set()
    if input_dir.is_dir():
        for path in input_dir.rglob("*"):
            if path.is_file() and not path.is_symlink() and path.name not in {"case.json", "task.md"}:
                files.add(path.resolve())
    for raw in case_references(case):
        path = Path(raw)
        candidates = [path] if path.is_absolute() else [case_path.parent / path, input_dir / path]
        for candidate in candidates:
            if candidate.is_file() and not candidate.is_symlink():
                files.add(candidate.resolve())
                break
    return sorted(files, key=lambda p: str(p))


def figure_targets(task_text):
    targets = set()
    for match in re.finditer(r"\b(?:figure|fig\.?)\s*0*(\d+)\b", task_text, re.I):
        targets.add(str(int(match.group(1))))
    return sorted(targets, key=int)


def pdf_inventory(path, out_dir, targets, tools):
    item = {"path": str(path), "kind": "pdf"}
    if not tools.get("pdfinfo"):
        item["warnings"] = ["pdfinfo unavailable; page count not verified"]
    else:
        completed = run([tools["pdfinfo"], str(path)], timeout=30)
        item["pdfinfo_exit"] = completed.returncode
        if completed.returncode == 0:
            match = re.search(r"^Pages:\s*(\d+)", completed.stdout, re.M)
            if match:
                item["pages"] = int(match.group(1))
    if not tools.get("pdftotext"):
        item["text"] = {"status": "missing", "reason": "pdftotext unavailable"}
        return item
    text_path = out_dir / "text" / (path.stem + ".txt")
    text_path.parent.mkdir(parents=True, exist_ok=True)
    completed = run([tools["pdftotext"], "-layout", str(path), str(text_path)], timeout=120)
    item["text"] = {"status": "written" if completed.returncode == 0 else "failed",
                    "path": str(text_path), "exit": completed.returncode}
    if completed.returncode != 0:
        item["text"]["error"] = completed.stderr.strip()[:1000]
        return item
    raw = text_path.read_text(encoding="utf-8", errors="replace")
    pages = raw.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    item["text"]["characters"] = len(raw)
    item["text"]["extracted_pages"] = len(pages)
    matches = []
    for page_number, page_text in enumerate(pages, 1):
        for target in targets:
            if re.search(rf"\b(?:figure|fig\.?)\s*0*{re.escape(target)}\b", page_text, re.I):
                matches.append({"figure": target, "page": page_number})
    item["target_pages"] = matches
    rendered = []
    if tools.get("pdftoppm"):
        for match in matches[:4]:
            page = match["page"]
            prefix = out_dir / "pages" / f"{path.stem}-fig{match['figure']}-page-{page}"
            prefix.parent.mkdir(parents=True, exist_ok=True)
            completed = run([tools["pdftoppm"], "-f", str(page), "-l", str(page),
                             "-r", "160", "-png", "-singlefile", str(path), str(prefix)], timeout=120)
            output = prefix.with_suffix(".png")
            rendered.append({"figure": match["figure"], "page": page,
                             "status": "written" if completed.returncode == 0 and output.is_file() else "failed",
                             "path": str(output), "exit": completed.returncode})
    elif matches:
        rendered = [{"status": "missing", "reason": "pdftoppm unavailable"}]
    item["rendered_target_pages"] = rendered
    return item


def csv_inventory(path):
    item = {"path": str(path), "kind": "data"}
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle, delimiter=delimiter))
        item["columns"] = rows[0] if rows else []
        item["data_rows"] = max(0, len(rows) - 1)
        item["sample_rows"] = rows[1:6]
    except (OSError, UnicodeError, csv.Error) as exc:
        item["error"] = str(exc)
    return item


def svg_inventory(path):
    item = {"path": str(path), "kind": "svg"}
    try:
        root = ET.parse(path).getroot()
        item["viewBox"] = root.get("viewBox")
        item["width"] = root.get("width")
        item["height"] = root.get("height")
        ids = [element.get("id") for element in root.iter() if element.get("id")]
        item["ids"] = ids
        item["id_count"] = len(ids)
    except (OSError, ET.ParseError) as exc:
        item["error"] = str(exc)
    return item


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--task", default="/input/task.md")
    parser.add_argument("--input-dir", default="/input")
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args(argv)
    case_path = Path(args.case).resolve()
    out_dir = Path(args.out_dir).resolve()
    try:
        case = json.loads(case_path.read_text(encoding="utf-8-sig"))
        if not isinstance(case, dict):
            raise ValueError("case.json root must be an object")
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        print(f"discover.py: cannot read actual case: {exc}", file=sys.stderr)
        return 2
    task_path = Path(args.task).resolve()
    try:
        task_text = task_path.read_text(encoding="utf-8-sig")
        task_error = None
    except (OSError, UnicodeError) as exc:
        task_text, task_error = "", str(exc)
    out_dir.mkdir(parents=True, exist_ok=True)
    tools = {name: shutil.which(name) for name in ("pdftotext", "pdfinfo", "pdftoppm", "fc-list", "libreoffice", "soffice")}
    inventory = {
        "case_id": case.get("case_id"),
        "case_path": str(case_path),
        "task_path": str(task_path),
        "task_error": task_error,
        "output_contract_fields": sorted((case.get("output_contract") or {}).keys())
            if isinstance(case.get("output_contract"), dict) else [],
        "requested_figures": figure_targets(task_text),
        "tools": tools,
        "materials": [],
    }
    for path in material_files(Path(args.input_dir).resolve(), case, case_path):
        suffix = path.suffix.lower()
        try:
            base = {"path": str(path), "bytes": path.stat().st_size, "sha256": sha256(path)}
        except OSError as exc:
            inventory["materials"].append({"path": str(path), "error": str(exc)})
            continue
        if suffix in PDF_SUFFIXES:
            item = pdf_inventory(path, out_dir, inventory["requested_figures"], tools)
        elif suffix in CSV_SUFFIXES:
            item = csv_inventory(path)
        elif suffix in SVG_SUFFIXES:
            item = svg_inventory(path)
        elif suffix in RASTER_SUFFIXES:
            item = {"path": str(path), "kind": "raster"}
        else:
            item = {"path": str(path), "kind": "text" if suffix in TEXT_SUFFIXES else "other"}
        item.update(base)
        inventory["materials"].append(item)
    payload = json.dumps(inventory, ensure_ascii=False, indent=2) + "\n"
    (out_dir / "inventory.json").write_text(payload, encoding="utf-8")
    summary = {"inventory": str(out_dir / "inventory.json"), "case_id": inventory["case_id"],
               "output_contract_fields": inventory["output_contract_fields"],
               "requested_figures": inventory["requested_figures"],
               "materials": len(inventory["materials"]),
               "pdf_target_pages": [{"file": m["path"], "targets": m.get("target_pages", [])}
                                    for m in inventory["materials"] if m.get("kind") == "pdf"]}
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
