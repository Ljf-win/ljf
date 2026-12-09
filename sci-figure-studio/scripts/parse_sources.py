#!/usr/bin/env python3
"""parse_sources.py - turn case materials into a locator-indexed inventory.

The inventory is the only thing downstream extraction should read:
  - sha256 + status per file (so evidence locators are unambiguous)
  - PDF: per-page text (pdftotext -layout + -raw), page count, caption
    inventory (lines matching "Figure N"/"Table N"/"Fig. N")
  - text/markdown: whole content
  - CSV/TSV: parsed tables
  - SVG: element inventory (ids, text content, data-* attributes) so the
    Agent can address elements in edit tasks
  - DOCX: extracted paragraph text via stdlib zipfile+xml (no dependency)

Usage:
  python parse_sources.py --input FILE_OR_DIR --out /app/work/materials_index.json
  [--skill-root /skills/weekly-skill]

Exit: 0 = at least one file parsed; 2 = nothing parsed. Per-file errors are
recorded in the inventory ("status": "error") and never fabricated.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile

PAGE_RE = re.compile(r"\f")
CAP_RE = re.compile(
    r"^\s*(?:Figure|Fig\.?|Table|Chart|Scheme|Plate)\s*\d+[A-Za-z]?",
    re.IGNORECASE,
)


def sha256_of(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd, timeout=120):
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return 127, b"", b"tool not found"
    except subprocess.TimeoutExpired:
        return 124, b"", b"timeout"


def parse_pdf(path: str) -> dict:
    out = {"kind": "pdf", "pages": [], "n_pages": 0, "captions": [],
           "extractor": None}

    def _pages_from(text):
        pages = [p for p in PAGE_RE.split(text) if p.strip()]
        return pages or ([text] if text.strip() else [])

    # extraction chain: pdftotext -> mutool -> pypdf -> pymupdf(fitz) -> raw
    extractors = []
    if shutil.which("pdftotext"):
        extractors.append(("pdftotext", lambda: run(["pdftotext", "-layout", path, "-"])))
    if shutil.which("mutool"):
        extractors.append(("mutool", lambda: run(["mutool", "draw", "-F", "txt", "-o", "-", path])))
    for name, fn in extractors:
        code, raw, err = fn()
        if code == 0 and raw.strip():
            text = raw.decode("utf-8", "replace")
            out["pages"] = _pages_from(text)
            out["n_pages"] = len(out["pages"])
            out["extractor"] = name
            break
    if not out["pages"]:
        for mod in ("pypdf", "fitz"):
            try:
                m = __import__(mod)
            except Exception:
                continue
            try:
                if mod == "pypdf":
                    reader = m.PdfReader(path)
                    text = "\n\f".join((pg.extract_text() or "") for pg in reader.pages)
                else:
                    doc = m.open(path)
                    text = "\n\f".join((pg.get_text() or "") for pg in doc)
            except Exception:
                text = ""
            if text.strip():
                out["pages"] = _pages_from(text)
                out["n_pages"] = len(out["pages"])
                out["extractor"] = mod
                break
    if not out["pages"]:
        try:
            # last resort: read as plain text (handles text-only "pdf" stubs)
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                content = fh.read()
            if content.strip():
                out["pages"] = [content]
                out["n_pages"] = 1
                out["extractor"] = "raw"
        except Exception:
            pass
    if not out["pages"]:
        out["status"] = "no_text"
        out["hint"] = "scanned PDF: run OCR (ocr-tool) then re-parse, or render pages to PNG and read visually"
    for i, p in enumerate(out["pages"], 1):
        for line in p.splitlines():
            if CAP_RE.match(line.strip()):
                out["captions"].append({"page": i, "text": line.strip()})
    return out


def parse_svg(path: str) -> dict:
    out = {"kind": "svg", "elements": []}
    try:
        root = ET.parse(path).getroot()
    except Exception as e:
        out["status"] = "error"
        out["error"] = str(e)
        return out
    tag = lambda el: el.tag.split("}")[-1]
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        t = tag(el)
        if t in ("g", "rect", "text", "path", "polygon", "polyline", "line", "circle", "ellipse"):
            eid = el.get("id")
            texts = [("".join(x.itertext())).strip() for x in el.iter() if tag(x) == "text"]
            data = {k: v for k, v in el.attrib.items() if k.startswith("data-")}
            if eid or texts or data:
                out["elements"].append({
                    "id": eid, "tag": t,
                    "texts": [x for x in texts if x][:20],
                    "data": data,
                })
    return out


def parse_csv(path: str) -> dict:
    out = {"kind": "csv", "tables": []}
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as fh:
            content = fh.read()
        sniffer = csv.Sniffer()
        try:
            dialect = sniffer.sniff(content[:4096])
        except csv.Error:
            dialect = csv.excel
        rows = list(csv.reader(io.StringIO(content), dialect))
        out["tables"].append({"rows": rows[:500], "n_rows": len(rows)})
    except Exception as e:
        out["status"] = "error"
        out["error"] = str(e)
    return out


def parse_docx(path: str) -> dict:
    out = {"kind": "docx", "paragraphs": []}
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml")
        root = ET.fromstring(xml)
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        for p in root.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"):
            txt = "".join(t.text or "" for t in p.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"))
            if txt.strip():
                out["paragraphs"].append(txt)
    except Exception as e:
        out["status"] = "error"
        out["error"] = str(e)
    return out


def parse_text(path: str) -> dict:
    out = {"kind": "text", "pages": []}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            content = fh.read()
        out["pages"] = [content] if content.strip() else []
    except Exception as e:
        out["status"] = "error"
        out["error"] = str(e)
    return out


PARSERS = {
    ".pdf": parse_pdf,
    ".svg": parse_svg,
    ".csv": parse_csv,
    ".tsv": parse_csv,
    ".docx": parse_docx,
    ".txt": parse_text,
    ".md": parse_text,
    ".text": parse_text,
    ".json": parse_text,
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    src = args.input
    files = []
    if os.path.isdir(src):
        for root, _dirs, names in os.walk(src):
            for n in sorted(names):
                if n.startswith("."):
                    continue
                p = os.path.join(root, n)
                if os.path.isfile(p):
                    files.append(p)
    elif os.path.isfile(src):
        files = [src]
    else:
        print(json.dumps({"error": "input_not_found", "input": src}))
        return 2

    files = [f for f in files if os.path.splitext(f)[1].lower() in PARSERS]
    index = {"files": []}
    for p in sorted(files):
        ext = os.path.splitext(p)[1].lower()
        rec = {
            "path": p,
            "sha256": sha256_of(p),
            "ext": ext,
            "size": os.path.getsize(p),
        }
        try:
            rec.update(PARSERS[ext](p))
            rec.setdefault("status", "ok")
        except Exception as e:
            rec["status"] = "error"
            rec["error"] = str(e)
        index["files"].append(rec)

    ok = [f for f in index["files"] if f.get("status") == "ok"]
    index["summary"] = {
        "n_files": len(index["files"]),
        "n_parsed": len(ok),
        "total_text_chars": sum(len("\n".join(f.get("pages", []))) for f in ok),
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(index, fh, ensure_ascii=False, indent=1)
    print(json.dumps(index["summary"]))
    return 0 if index["summary"]["n_parsed"] > 0 else 2


if __name__ == "__main__":
    sys.exit(main())
