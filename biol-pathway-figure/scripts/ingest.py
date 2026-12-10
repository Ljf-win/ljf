#!/usr/bin/env python3
"""ingest.py — S0 input discovery + early honest partial result.

Scans the input directory WITHOUT assuming fixed file names; parses
case.json / task.md / artifacts/figure-workorder.json when present; inventories
every material file (type, size, first bytes, PDF page count when pdftotext is
available). Immediately writes a legal partial result.json so a crash at any
later stage never leaves an empty deliverable.

Usage:
  python3 ingest.py --input /input --output /app/output [--work /app/work]
"""
import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys

RESULT_FIELDS = ["case_id", "status", "editable_source", "export_artifact",
                 "content_map", "compliance_checks", "exceptions"]
LIST_FIELDS = {"export_artifact", "compliance_checks", "exceptions"}

MAX_FILE_BYTES = 50 * 1024 * 1024  # skip anything larger; record it
TEXT_EXT = {".txt", ".md", ".json", ".csv", ".tsv", ".yaml", ".yml", ".xml", ".tex"}


def read_text(path, cap=200000):
    if not os.path.exists(path):
        return None
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            with open(path, "r", encoding=enc) as f:
                return f.read(cap)
        except (UnicodeDecodeError, ValueError):
            continue
    return None


def file_profile(path):
    st = os.stat(path)
    prof = {"path": path, "bytes": st.st_size}
    name = os.path.basename(path)
    ext = os.path.splitext(name)[1].lower()
    prof["ext"] = ext
    if ext in TEXT_EXT:
        text = read_text(path)
        if text is not None:
            prof["kind"] = "text"
            prof["head"] = text[:400]
        else:
            prof["kind"] = "binary_textish"
    elif ext == ".pdf":
        prof["kind"] = "pdf"
        prof["pages"] = pdf_pages(path)
    elif ext in {".png", ".jpg", ".jpeg", ".gif", ".tif", ".tiff"}:
        prof["kind"] = "image"
    elif ext in {".xlsx", ".xls"}:
        prof["kind"] = "spreadsheet"
    elif ext in {".svg", ".drawio"}:
        prof["kind"] = "editable_source"
    else:
        prof["kind"] = "other"
    return prof


def pdf_pages(path):
    for tool in ("pdftotext", "pdfinfo"):
        if shutil.which(tool):
            try:
                out = subprocess.run([tool, path, "-"], capture_output=True,
                                     text=True, timeout=60)
                if tool == "pdfinfo":
                    m = re.search(r"^Pages:\s+(\d+)", out.stdout, re.M)
                    if m:
                        return int(m.group(1))
                else:
                    return out.stdout.count("\f") + 1
            except Exception:
                pass
    return None


def extract_pdf_text(path, work_dir):
    """Extract the full text of one PDF into work/extracted/<name>.txt with
    '===== PAGE n =====' markers. Saves the agent many per-page tool calls.
    Returns (relpath_in_work, method) or (None, reason)."""
    os.makedirs(work_dir, exist_ok=True)
    out_path = os.path.join(work_dir, os.path.splitext(os.path.basename(path))[0] + ".txt")
    rel = os.path.join("extracted", os.path.basename(out_path))
    if shutil.which("pdftotext"):
        try:
            r = subprocess.run(["pdftotext", "-layout", path, "-"],
                               capture_output=True, text=True, timeout=120)
            if r.returncode == 0 and r.stdout.strip():
                pages = r.stdout.split("\f")
                while pages and not pages[-1].strip():
                    pages.pop()  # trailing form feed artifact
                with open(out_path, "w", encoding="utf-8") as f:
                    for i, pg in enumerate(pages, 1):
                        f.write(f"\n===== PAGE {i} =====\n")
                        f.write(pg.strip())
                        f.write("\n")
                return rel, "pdftotext -layout"
        except Exception:
            pass
    for mod_name in ("pypdf", "PyPDF2"):
        try:
            import importlib.util
            if importlib.util.find_spec(mod_name):
                mod = importlib.import_module(mod_name)
                reader = mod.PdfReader(path)
                with open(out_path, "w", encoding="utf-8") as f:
                    for i, page in enumerate(reader.pages, 1):
                        f.write(f"\n===== PAGE {i} =====\n")
                        try:
                            f.write(page.extract_text() or "")
                        except Exception:
                            pass
                        f.write("\n")
                return rel, mod_name
        except Exception:
            continue
    return None, "no extractor available"


def find_case_id(input_dir):
    case_path = os.path.join(input_dir, "case.json")
    if os.path.exists(case_path):
        text = read_text(case_path)
        if text:
            try:
                return json.loads(text).get("case_id")
            except Exception:
                m = re.search(r'"case_id"\s*:\s*"([^"]+)"', text)
                if m:
                    return m.group(1)
    return None


def find_output_contract(input_dir):
    """Return the output_contract field list declared by case.json (fallback:
    the 7-field default). The agent must fill exactly these keys in result.json."""
    case_path = os.path.join(input_dir, "case.json")
    text = read_text(case_path)
    if text:
        try:
            contract = json.loads(text).get("output_contract")
            if isinstance(contract, list) and contract:
                return [str(f) for f in contract]
        except Exception:
            pass
        m = re.search(r'"output_contract"\s*:\s*\[([^\]]*)\]', text)
        if m:
            fields = re.findall(r'"([^"]+)"', m.group(1))
            if fields:
                return fields
    return list(RESULT_FIELDS)


def empty_result(case_id, fields, status="partial"):
    out = {}
    for k in fields:
        if k == "case_id":
            out[k] = case_id
        elif k == "status":
            out[k] = status
        elif k in LIST_FIELDS:
            out[k] = []
        else:
            out[k] = None
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--work", default="/app/work")
    args = ap.parse_args()

    os.makedirs(args.output, exist_ok=True)
    os.makedirs(args.work, exist_ok=True)

    case_id = find_case_id(args.input) or "unknown"
    fields = find_output_contract(args.input)
    result = empty_result(case_id, fields, "partial")
    result["compliance_checks"] = [{"id": "CC-ingest", "check": "input_discovery",
                                    "status": "pass", "detail": "S0 ingest ran"}]
    out_json = os.path.join(args.output, "result.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    print(f"partial result.json written: {out_json}")

    inventory = {"case_id": case_id, "files": [], "notes": []}
    seen = set()
    for root, dirs, files in os.walk(args.input):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(root, name)
            rel = os.path.relpath(path, args.input)
            try:
                if os.path.getsize(path) > MAX_FILE_BYTES:
                    inventory["files"].append({"path": rel, "bytes": -1,
                                               "kind": "skipped_oversize"})
                    inventory["notes"].append(f"oversize file skipped: {rel}")
                    continue
                prof = file_profile(path)
                prof["path"] = rel
                inventory["files"].append(prof)
                seen.add(rel)
            except OSError as ex:
                inventory["notes"].append(f"unreadable {rel}: {ex}")

    # surface the important inputs directly for the agent
    inventory["case_json"] = read_text(os.path.join(args.input, "case.json"))
    inventory["task_md"] = read_text(os.path.join(args.input, "task.md"))
    wf = os.path.join(args.input, "artifacts", "figure-workorder.json")
    inventory["workorder"] = read_text(wf) if os.path.exists(wf) else None
    if inventory["workorder"] is None:
        inventory["notes"].append("artifacts/figure-workorder.json not found; "
                                  "derive the work order from task.md alone.")

    # extract full text of every PDF in one scripted pass (agent then reads
    # work/extracted/*.txt in chunks instead of N per-page tool calls)
    extracted_dir = os.path.join(args.work, "extracted")
    for prof in inventory["files"]:
        if prof.get("kind") == "pdf":
            src = os.path.join(args.input, prof["path"])
            rel, method = extract_pdf_text(src, extracted_dir)
            if rel:
                prof["extracted"] = rel
                prof["extract_method"] = method
                prof["extracted_chars"] = os.path.getsize(
                    os.path.join(args.work, rel))
            else:
                inventory["notes"].append(
                    f"no text extracted from {prof['path']} ({method}); "
                    "probably scanned - use pdf-render-tool + OCR per page.")
    inventory["extracted_dir"] = os.path.relpath(extracted_dir, args.work)
    inventory["notes"].append(
        "extracted text lives in work/extracted/; read it in ~1500-token "
        "chunks with line offsets, keeping the PAGE markers as locator anchors.")

    out_inv = os.path.join(args.work, "inventory.json")
    with open(out_inv, "w", encoding="utf-8") as f:
        json.dump(inventory, f, ensure_ascii=False, indent=1)
    print(f"inventory: {len(inventory['files'])} files -> {out_inv}")
    for n in inventory["notes"]:
        print(f"note: {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
