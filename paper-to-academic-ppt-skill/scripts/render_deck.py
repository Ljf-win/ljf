#!/usr/bin/env python3
"""Really export the built PPTX to PDF/PNG and record renderer/font provenance."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run_command(command: list[str], timeout: int) -> dict:
    started = time.monotonic()
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
        return {
            "command": command, "exit_code": completed.returncode,
            "stdout": completed.stdout[-4000:], "stderr": completed.stderr[-4000:],
            "duration_seconds": round(time.monotonic() - started, 3),
        }
    except subprocess.TimeoutExpired as exc:
        return {
            "command": command, "exit_code": 124, "stdout": (exc.stdout or "")[-1000:] if isinstance(exc.stdout, str) else "",
            "stderr": f"Timed out after {timeout}s", "duration_seconds": round(time.monotonic() - started, 3),
        }


def extract_font_names(pptx: Path) -> list[str]:
    names = set()
    with zipfile.ZipFile(pptx) as archive:
        for name in archive.namelist():
            if not (name.startswith("ppt/") and name.endswith(".xml")):
                continue
            text = archive.read(name).decode("utf-8", "replace")
            for value in re.findall(r'typeface="([^"]+)"', text):
                if value and not value.startswith("+") and not value.startswith("-"):
                    names.add(value)
    return sorted(names)


def font_record(pptx: Path) -> list[dict]:
    records = []
    for name in extract_font_names(pptx):
        match_path = shutil.which("fc-match")
        if not match_path:
            records.append({"requested_typeface": name, "resolution_status": "fontconfig_unavailable"})
            continue
        completed = subprocess.run([match_path, "--format=%{family}\n%{file}\n", name], capture_output=True, text=True, check=False)
        lines = completed.stdout.splitlines()
        resolved = lines[0].strip() if lines else ""
        records.append({
            "requested_typeface": name, "resolved_family": resolved or None,
            "resolved_file": lines[1].strip() if len(lines) > 1 else None,
            "substitution_requires_visual_check": bool(resolved and resolved.lower().replace(" ", "") != name.lower().replace(" ", "")),
            "fc_match_exit_code": completed.returncode,
        })
    return records


def make_contact_sheet(image_paths: list[Path], target: Path) -> None:
    from PIL import Image, ImageOps, ImageDraw
    if not image_paths:
        return
    thumb_width, thumb_height = 480, 270
    columns = min(3, len(image_paths))
    rows = (len(image_paths) + columns - 1) // columns
    margin = 24
    sheet = Image.new("RGB", (columns * (thumb_width + margin) + margin,
                              rows * (thumb_height + 50) + margin), "#d9d9d9")
    draw = ImageDraw.Draw(sheet)
    for index, path in enumerate(image_paths):
        with Image.open(path) as source:
            thumbnail = ImageOps.contain(source.convert("RGB"), (thumb_width, thumb_height))
        x = margin + (index % columns) * (thumb_width + margin)
        y = margin + (index // columns) * (thumb_height + 50)
        sheet.paste(thumbnail, (x, y))
        draw.text((x, y + thumb_height + 8), f"Slide {index + 1}", fill="black")
    sheet.save(target)


def command_render(args: argparse.Namespace) -> int:
    pptx = Path(args.pptx).resolve()
    output = Path(args.output).resolve()
    work = Path(args.work).resolve()
    rendered = output / "rendered"
    png_dir = rendered / "png"
    rendered.mkdir(parents=True, exist_ok=True)
    png_dir.mkdir(parents=True, exist_ok=True)
    if not pptx.is_file():
        print(f"PPTX not found: {pptx}", file=sys.stderr)
        return 2
    office = shutil.which("soffice") or shutil.which("libreoffice")
    if not office:
        failure = {
            "schema_version": "real-render/v1", "status": "failed", "error": "office_renderer_not_found",
            "pptx": str(pptx), "pptx_sha256": sha256_file(pptx), "time": now(),
        }
        write_json(rendered / "render_manifest.json", failure)
        print("LibreOffice/soffice not found; use the office-renderer in environment/resources.yaml and rerun. No preview was fabricated.", file=sys.stderr)
        return 3
    profile = work / "libreoffice-profile"
    profile.mkdir(parents=True, exist_ok=True)
    pdf = rendered / "presentation.pdf"
    commands = []
    version = run_command([office, "--version"], 30)
    commands.append(version)
    export_command = [
        office, f"-env:UserInstallation={profile.as_uri()}", "--headless", "--norestore", "--nolockcheck",
        "--convert-to", "pdf:impress_pdf_Export", "--outdir", str(rendered), str(pptx),
    ]
    export = run_command(export_command, args.timeout)
    commands.append(export)
    produced_pdf = rendered / f"{pptx.stem}.pdf"
    if export["exit_code"] == 0 and produced_pdf.is_file() and produced_pdf.stat().st_size > 0:
        if produced_pdf != pdf:
            os.replace(produced_pdf, pdf)
    else:
        failure = {
            "schema_version": "real-render/v1", "status": "failed", "error": "office_export_failed",
            "pptx": str(pptx), "pptx_sha256": sha256_file(pptx),
            "commands": commands, "office_version": version["stdout"].strip(),
            "note": "Earlier PDF/PNG files, if any, are not evidence for this run.",
        }
        write_json(rendered / "render_manifest.json", failure)
        print(json.dumps(failure, ensure_ascii=False, indent=2), file=sys.stderr)
        return 4
    try:
        import fitz
        doc = fitz.open(pdf)
        # Delete only this pipeline's own normalized images before producing current ones.
        for old in png_dir.glob("slide_[0-9][0-9][0-9].png"):
            old.unlink()
        png_records = []
        for index, page in enumerate(doc, 1):
            pixmap = page.get_pixmap(dpi=args.dpi, alpha=False)
            target = png_dir / f"slide_{index:03d}.png"
            pixmap.save(target)
            png_records.append({
                "page": index, "path": str(target), "relative_path": target.relative_to(output).as_posix(),
                "width_pixels": pixmap.width, "height_pixels": pixmap.height,
                "dpi": args.dpi, "sha256": sha256_file(target),
            })
        page_count = doc.page_count
        doc.close()
        make_contact_sheet([Path(record["path"]) for record in png_records], rendered / "contact_sheet.png")
    except Exception as exc:
        failure = {
            "schema_version": "real-render/v1", "status": "failed", "error": "pdf_to_png_failed",
            "detail": f"{type(exc).__name__}: {exc}", "pptx_sha256": sha256_file(pptx),
            "pdf": str(pdf), "pdf_sha256": sha256_file(pdf), "commands": commands,
        }
        write_json(rendered / "render_manifest.json", failure)
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 5
    fonts = font_record(pptx)
    manifest = {
        "schema_version": "real-render/v1", "status": "rendered",
        "created_at": now(), "source_pptx": str(pptx), "source_pptx_sha256": sha256_file(pptx),
        "pdf": str(pdf), "pdf_relative_path": pdf.relative_to(output).as_posix(),
        "pdf_sha256": sha256_file(pdf), "pdf_page_count": page_count,
        "office_version": version["stdout"].strip(), "commands": commands,
        "png_dpi": args.dpi, "png_pages": png_records,
        "contact_sheet": str(rendered / "contact_sheet.png"),
        "font_discovery": fonts,
        "font_substitution_candidates": [record["requested_typeface"] for record in fonts if record.get("substitution_requires_visual_check")],
        "visual_review_status": "not_automatically_certified_inspect_contact_sheet_and_individual_pngs",
        "limitations": ["Successful conversion does not certify scientific quality, legibility, or absence of renderer-specific clipping."],
    }
    write_json(rendered / "render_manifest.json", manifest)
    print(json.dumps({
        "status": "rendered", "pdf": str(pdf), "pages": page_count,
        "png_directory": str(png_dir), "contact_sheet": manifest["contact_sheet"],
        "font_substitution_candidates": manifest["font_substitution_candidates"],
    }, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pptx", default="/app/output/presentation.pptx")
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--dpi", type=int, default=140)
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()
    if not 60 <= args.dpi <= 300:
        parser.error("--dpi must be between 60 and 300")
    return command_render(args)


if __name__ == "__main__":
    raise SystemExit(main())
