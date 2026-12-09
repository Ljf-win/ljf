#!/usr/bin/env python3
"""Render selected real PDF pages and optional explicitly bounded crops."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path


def parse_pages(spec: str) -> list[int]:
    pages: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        match = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        if not match:
            raise ValueError(f"Invalid page specification: {part!r}")
        start = int(match.group(1))
        end = int(match.group(2) or start)
        if start < 1 or end < start:
            raise ValueError(f"Invalid page range: {part!r}")
        pages.update(range(start, end + 1))
    return sorted(pages)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_crop(spec: str) -> tuple[int, list[float]]:
    match = re.fullmatch(r"(\d+):([0-9.]+):([0-9.]+):([0-9.]+):([0-9.]+)", spec)
    if not match:
        raise ValueError("Crop must be PAGE:X0:Y0:X1:Y1 with normalized coordinates")
    page = int(match.group(1))
    box = [float(match.group(i)) for i in range(2, 6)]
    x0, y0, x1, y1 = box
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        raise ValueError(f"Invalid normalized crop: {spec}")
    return page, box


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", type=Path, required=True)
    parser.add_argument("--pages", required=True, help="Example: 2,4-6")
    parser.add_argument("--outdir", type=Path, required=True)
    parser.add_argument("--dpi", type=int, default=160)
    parser.add_argument("--crop", action="append", default=[],
                        help="PAGE:X0:Y0:X1:Y1; normalized, repeatable")
    args = parser.parse_args()
    pdf = args.pdf.resolve()
    if not pdf.is_file():
        print(f"Missing PDF: {pdf}", file=sys.stderr)
        return 2
    if args.dpi < 72 or args.dpi > 600:
        print("DPI must be between 72 and 600", file=sys.stderr)
        return 2
    try:
        pages = parse_pages(args.pages)
        crops = [parse_crop(item) for item in args.crop]
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    unknown = [page for page, _ in crops if page not in pages]
    if unknown:
        print(f"Crop requested for pages not selected: {unknown}", file=sys.stderr)
        return 2
    args.outdir.mkdir(parents=True, exist_ok=True)
    outdir = args.outdir.resolve()
    from PIL import Image
    manifest = []
    failures = []
    for page in pages:
        prefix = outdir / f"page-{page:03d}"
        target = prefix.with_suffix(".png")
        command = ["pdftoppm", "-f", str(page), "-l", str(page), "-singlefile",
                   "-r", str(args.dpi), "-png", str(pdf), str(prefix)]
        result = subprocess.run(command, text=True, encoding="utf-8", errors="replace",
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if result.returncode != 0 or not target.is_file():
            failures.append({"page": page, "error": result.stderr.strip(),
                             "returncode": result.returncode})
            continue
        with Image.open(target) as image:
            width, height = image.size
        manifest.append({"page": page, "kind": "full_page", "path": str(target),
                         "dpi": args.dpi, "width": width, "height": height,
                         "sha256": sha256(target), "stderr": result.stderr.strip() or None})
    for index, (page, box) in enumerate(crops, 1):
        source = outdir / f"page-{page:03d}.png"
        if not source.is_file():
            failures.append({"page": page, "crop": box, "error": "Full-page render missing"})
            continue
        with Image.open(source) as image:
            width, height = image.size
            pixels = [round(box[0] * width), round(box[1] * height),
                      round(box[2] * width), round(box[3] * height)]
            if pixels[2] - pixels[0] < 20 or pixels[3] - pixels[1] < 20:
                failures.append({"page": page, "crop": box, "error": "Crop smaller than 20 pixels"})
                continue
            cropped = image.crop(tuple(pixels))
            target = outdir / f"page-{page:03d}-crop-{index:02d}.png"
            cropped.save(target)
        manifest.append({"page": page, "kind": "explicit_crop", "path": str(target),
                         "normalized_box": box, "pixel_box": pixels,
                         "source_full_page": str(source), "width": cropped.width,
                         "height": cropped.height, "sha256": sha256(target)})
    report = {"pdf": str(pdf), "dpi": args.dpi, "artifacts": manifest, "failures": failures}
    report_path = outdir / "render-manifest.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"pages_rendered": sum(a["kind"] == "full_page" for a in manifest),
                      "crops_rendered": sum(a["kind"] == "explicit_crop" for a in manifest),
                      "failures": failures, "manifest": str(report_path)}, indent=2))
    return 1 if failures or not manifest else 0


if __name__ == "__main__":
    sys.exit(main())
