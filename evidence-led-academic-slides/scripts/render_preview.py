#!/usr/bin/env python3
"""Export the exact PPTX to PDF and real per-slide PNG previews."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw
from pptx import Presentation


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run(command: list[str], timeout: int = 240, **kwargs) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, text=True, encoding="utf-8", errors="replace",
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, **kwargs)


def page_count(pdf: Path) -> int:
    result = run(["pdfinfo", str(pdf)], timeout=60)
    if result.returncode != 0:
        raise RuntimeError(f"pdfinfo failed: {result.stderr.strip()}")
    match = re.search(r"^Pages:\s+(\d+)", result.stdout, re.MULTILINE)
    if not match:
        raise RuntimeError("pdfinfo returned no page count")
    return int(match.group(1))


def contact_sheet(images: list[Path], target: Path) -> None:
    if not images:
        raise ValueError("No rendered images for contact sheet")
    columns = min(3, len(images))
    thumb_width, thumb_height = 400, 225
    label_height, margin = 28, 16
    rows = math.ceil(len(images) / columns)
    canvas = Image.new("RGB", (columns * (thumb_width + margin) + margin,
                               rows * (thumb_height + label_height + margin) + margin), "#d9dde3")
    draw = ImageDraw.Draw(canvas)
    for index, path in enumerate(images):
        row, column = divmod(index, columns)
        x = margin + column * (thumb_width + margin)
        y = margin + row * (thumb_height + label_height + margin)
        with Image.open(path) as source:
            image = source.convert("RGB")
            image.thumbnail((thumb_width, thumb_height))
            cell = Image.new("RGB", (thumb_width, thumb_height), "white")
            cell.paste(image, ((thumb_width - image.width) // 2, (thumb_height - image.height) // 2))
        canvas.paste(cell, (x, y))
        draw.text((x + 6, y + thumb_height + 6), f"Slide {index + 1}", fill="black")
    canvas.save(target)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pptx", type=Path, required=True)
    parser.add_argument("--pdf", type=Path, required=True)
    parser.add_argument("--outdir", type=Path, required=True)
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--dpi", type=int, default=120)
    parser.add_argument("--renderer", default="libreoffice")
    args = parser.parse_args()
    pptx, pdf = args.pptx.resolve(), args.pdf.resolve()
    outdir, log_path = args.outdir.resolve(), args.log.resolve()
    outdir.mkdir(parents=True, exist_ok=True)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    record = {"created_at": datetime.now(timezone.utc).isoformat(), "pptx": str(pptx),
              "renderer": args.renderer, "status": "started", "commands": []}
    try:
        if not pptx.is_file():
            raise FileNotFoundError(f"Missing PPTX: {pptx}")
        deck_hash = sha256(pptx)
        expected_pages = len(Presentation(str(pptx)).slides)
        renderer_path = shutil.which(args.renderer)
        if not renderer_path:
            raise FileNotFoundError(f"Office renderer not found: {args.renderer}")
        with tempfile.TemporaryDirectory(prefix="slide-office-export-", dir=outdir.parent) as temporary:
            temp = Path(temporary)
            export_dir = temp / "export"
            profile = temp / "profile"
            export_dir.mkdir()
            profile.mkdir()
            command = [renderer_path, "--headless", f"-env:UserInstallation={profile.as_uri()}",
                       "--convert-to", "pdf", "--outdir", str(export_dir), str(pptx)]
            converted = run(command)
            record["commands"].append({"argv": command, "returncode": converted.returncode,
                                       "stdout": converted.stdout, "stderr": converted.stderr})
            exported = export_dir / f"{pptx.stem}.pdf"
            if converted.returncode != 0 or not exported.is_file():
                raise RuntimeError(f"LibreOffice export failed: {converted.stderr.strip() or converted.stdout.strip()}")
            if not exported.read_bytes().startswith(b"%PDF-"):
                raise RuntimeError("Exported file lacks a PDF header")
            pdf.parent.mkdir(parents=True, exist_ok=True)
            temporary_pdf = pdf.with_suffix(pdf.suffix + ".tmp")
            shutil.copyfile(exported, temporary_pdf)
            temporary_pdf.replace(pdf)
            actual_pages = page_count(pdf)
            if actual_pages != expected_pages:
                raise RuntimeError(f"PDF has {actual_pages} pages but PPTX has {expected_pages}")
            png_prefix = temp / "slide"
            rendered = run(["pdftoppm", "-r", str(args.dpi), "-png", str(pdf), str(png_prefix)])
            record["commands"].append({"argv": ["pdftoppm", "-r", str(args.dpi), "-png", str(pdf), str(png_prefix)],
                                       "returncode": rendered.returncode,
                                       "stdout": rendered.stdout, "stderr": rendered.stderr})
            if rendered.returncode != 0:
                raise RuntimeError(f"pdftoppm failed: {rendered.stderr.strip()}")
            generated = []
            for path in temp.glob("slide-*.png"):
                match = re.fullmatch(r"slide-(\d+)\.png", path.name)
                if match:
                    generated.append((int(match.group(1)), path))
            generated.sort()
            if len(generated) != expected_pages:
                raise RuntimeError(f"Rendered {len(generated)} PNGs for {expected_pages} slides")
            for old in outdir.iterdir():
                if re.fullmatch(r"slide-\d{3}\.png", old.name) or old.name == "contact-sheet.png":
                    old.unlink()
            final_images = []
            for number, path in generated:
                target = outdir / f"slide-{number:03d}.png"
                shutil.copyfile(path, target)
                final_images.append(target)
            contact_sheet(final_images, outdir / "contact-sheet.png")
        record.update({
            "status": "rendered", "pptx_sha256": deck_hash,
            "pdf": str(pdf), "pdf_sha256": sha256(pdf), "pdf_bytes": pdf.stat().st_size,
            "pptx_slide_count": expected_pages, "pdf_page_count": actual_pages,
            "png_count": len(final_images), "dpi": args.dpi,
            "rendered_images": [{"slide": index, "path": str(path), "sha256": sha256(path)}
                                for index, path in enumerate(final_images, 1)],
            "contact_sheet": str(outdir / "contact-sheet.png"),
            "warnings": [command["stderr"] for command in record["commands"] if command.get("stderr")],
        })
        log_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({key: value for key, value in record.items() if key != "commands"}, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        record.update({"status": "failed", "error": f"{type(exc).__name__}: {exc}"})
        log_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(record, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
