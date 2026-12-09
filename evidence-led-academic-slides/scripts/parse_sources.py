#!/usr/bin/env python3
"""Index real research files with page/slide locators and extraction status."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

TEXT_SUFFIXES = {".md", ".txt", ".tex", ".csv", ".tsv", ".json", ".jsonl",
                 ".yaml", ".yml", ".xml", ".html", ".htm", ".py", ".r", ".m"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def source_id(index: int, path: Path) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", path.stem).strip("-")[:60] or "source"
    return f"s{index:03d}-{slug}"


def run(command: list[str], timeout: int = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, text=True, encoding="utf-8", errors="replace",
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)


def pdf_extract(path: Path, text_path: Path) -> dict[str, Any]:
    info = run(["pdfinfo", str(path)])
    if info.returncode != 0:
        return {"status": "metadata_failed", "error": info.stderr.strip()}
    match = re.search(r"^Pages:\s+(\d+)", info.stdout, re.MULTILINE)
    page_count = int(match.group(1)) if match else None
    extracted = run(["pdftotext", "-layout", str(path), "-"])
    if extracted.returncode != 0:
        return {"status": "text_failed", "page_count": page_count,
                "error": extracted.stderr.strip()}
    pages = extracted.stdout.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    records = []
    chunks = []
    for number, page_text in enumerate(pages, 1):
        line_start = sum(chunk.count("\n") for chunk in chunks) + 1
        delimiter = f"===== PDF PAGE {number} =====\n"
        chunks.extend([delimiter, page_text, "\n"])
        records.append({"page": number, "characters": len(page_text),
                        "line_start": line_start,
                        "empty": not bool(page_text.strip())})
    text_path.write_text("".join(chunks), encoding="utf-8")
    return {"status": "parsed", "page_count": page_count or len(pages),
            "extracted_page_count": len(pages), "pages": records,
            "text_path": str(text_path), "stderr": extracted.stderr.strip() or None}


def pptx_extract(path: Path, text_path: Path) -> dict[str, Any]:
    try:
        from pptx import Presentation
        prs = Presentation(str(path))
        records, chunks = [], []
        for number, slide in enumerate(prs.slides, 1):
            shapes = []
            for shape in slide.shapes:
                text = shape.text if getattr(shape, "has_text_frame", False) else ""
                if text.strip():
                    shapes.append({"shape": shape.name, "text": text})
                    chunks.append(f"[slide {number}; shape {shape.name}]\n{text}\n")
            notes = None
            if slide.has_notes_slide:
                notes = slide.notes_slide.notes_text_frame.text
                if notes.strip():
                    chunks.append(f"[slide {number}; notes]\n{notes}\n")
            records.append({"slide": number, "shapes": shapes, "notes": notes})
        text_path.write_text("\n".join(chunks), encoding="utf-8")
        return {"status": "parsed", "slide_count": len(prs.slides),
                "slides": records, "text_path": str(text_path)}
    except Exception as exc:
        return {"status": "parse_failed", "error": f"{type(exc).__name__}: {exc}"}


def docx_extract(path: Path, text_path: Path) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(path) as archive:
            root = ET.fromstring(archive.read("word/document.xml"))
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        paragraphs = []
        for para in root.findall(".//w:p", ns):
            text = "".join(node.text or "" for node in para.findall(".//w:t", ns))
            if text:
                paragraphs.append(text)
        text_path.write_text("\n".join(paragraphs) + "\n", encoding="utf-8")
        return {"status": "parsed", "paragraph_count": len(paragraphs),
                "text_path": str(text_path)}
    except Exception as exc:
        return {"status": "parse_failed", "error": f"{type(exc).__name__}: {exc}"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, nargs="+", default=[Path("/input")])
    parser.add_argument("--out", type=Path, default=Path("/app/work"))
    args = parser.parse_args()
    out = args.out.resolve()
    text_dir = out / "source-text"
    text_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for root_arg in args.input:
        root = root_arg.resolve()
        if root.is_file():
            paths.append(root)
        elif root.is_dir():
            paths.extend(path for path in root.rglob("*") if path.is_file() and not path.is_symlink())
        else:
            print(f"Input not found: {root}", file=sys.stderr)
            return 2
    paths = sorted(set(paths), key=str)
    records = []
    failures = 0
    for index, path in enumerate(paths, 1):
        suffix = path.suffix.lower()
        sid = source_id(index, path)
        record: dict[str, Any] = {
            "source_id": sid, "path": str(path), "name": path.name,
            "suffix": suffix, "bytes": path.stat().st_size, "sha256": sha256(path),
        }
        text_path = text_dir / f"{sid}.txt"
        try:
            if suffix == ".pdf":
                record.update(pdf_extract(path, text_path))
            elif suffix == ".pptx":
                record.update(pptx_extract(path, text_path))
            elif suffix == ".docx":
                record.update(docx_extract(path, text_path))
            elif suffix in TEXT_SUFFIXES:
                text = path.read_text(encoding="utf-8")
                text_path.write_text(text, encoding="utf-8")
                record.update({"status": "parsed", "text_path": str(text_path),
                               "line_count": text.count("\n") + 1, "characters": len(text)})
            elif suffix in IMAGE_SUFFIXES:
                try:
                    from PIL import Image
                    with Image.open(path) as image:
                        record.update({"status": "image", "width": image.width,
                                       "height": image.height, "format": image.format})
                except Exception as exc:
                    record.update({"status": "parse_failed", "error": str(exc)})
            else:
                record.update({"status": "not_extracted",
                               "reason": "Unsupported suffix; inspect actual type before use."})
        except Exception as exc:
            record.update({"status": "parse_failed", "error": f"{type(exc).__name__}: {exc}"})
        if record["status"] in {"parse_failed", "metadata_failed", "text_failed"}:
            failures += 1
        records.append(record)
    # Stable case-level summary expected by the workflow.
    sources = [r for r in records if r["status"] in {"parsed", "image"}]
    payload = {
        "schema_version": "research-source-index/v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "inputs": [str(path.resolve()) for path in args.input],
        "sources": sources,
        "all_files": records,
        "failures": [{"source_id": r["source_id"], "path": r["path"],
                      "status": r["status"], "error": r.get("error")}
                     for r in records if r["status"] in {"parse_failed", "metadata_failed", "text_failed"}],
    }
    index_path = out / "sources.json"
    index_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # Also write the canonical manifest used by external delivery checks.
    (out / "materials-index.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": "parsed_with_errors" if failures else "parsed",
                      "files": len(records), "usable_sources": len(sources),
                      "failures": failures, "index": str(index_path)}, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
