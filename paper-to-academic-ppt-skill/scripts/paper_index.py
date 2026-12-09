#!/usr/bin/env python3
"""Index a real PDF, render selected pages, or export a faithful crop.

No scientific interpretation is performed here. PDF page numbers are 1-based;
page_index values are 0-based. Coordinates are PDF points unless --relative is used.
Requires PyMuPDF for coordinates/rendering; pdftotext is a text-only fallback.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

CAPTION_RE = re.compile(
    r"^\s*(?:fig(?:ure)?\.?|table|图|表)\s*([A-Z]?\d+|[IVX]+)\b",
    re.IGNORECASE,
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def normalize_for_match(text: str) -> str:
    """Conservative normalization for exact-quote checks; never paraphrases text."""
    text = unicodedata.normalize("NFKC", text or "")
    text = text.translate(str.maketrans({
        "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi",
        "\ufb04": "ffl", "\u00ad": "", "\u2212": "-", "\u2013": "-",
        "\u2014": "-", "\u00a0": " ", "\u2009": " ", "\u202f": " ",
    }))
    text = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", text)
    return re.sub(r"\s+", " ", text).strip()


def compact_for_match(text: str) -> str:
    return re.sub(r"\s+", "", normalize_for_match(text))


def parse_pages(spec: str, page_count: int) -> list[int]:
    if not spec or spec.strip().lower() in {"all", "*"}:
        return list(range(1, page_count + 1))
    wanted: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        match = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        if not match:
            raise ValueError(f"Invalid page selector: {part!r}; use 1,3,5-8")
        start = int(match.group(1))
        end = int(match.group(2) or start)
        if start < 1 or end < start or end > page_count:
            raise ValueError(f"Page selector {part!r} outside 1-{page_count}")
        wanted.update(range(start, end + 1))
    return sorted(wanted)


def open_fitz(path: Path):
    try:
        import fitz
    except ImportError as exc:
        raise RuntimeError("PyMuPDF is required; install pymupdf>=1.23,<2") from exc
    doc = fitz.open(path)
    if doc.needs_pass:
        doc.close()
        raise PermissionError("PDF is encrypted and needs a password; no text was invented")
    return doc


def caption_candidates(text: str, source_prefix: str) -> list[dict]:
    lines = text.splitlines()
    found = []
    for number, line in enumerate(lines):
        match = CAPTION_RE.match(line)
        if not match:
            continue
        # A caption candidate remains a candidate until the Agent checks the page.
        caption = "\n".join(lines[number:number + 4]).strip()[:1600]
        found.append({
            "candidate_id": f"{source_prefix}_caption{len(found) + 1:02d}",
            "kind": "figure" if line.lower().lstrip().startswith(("fig", "图")) else "table",
            "label": match.group(0).strip(),
            "number": match.group(1),
            "text": caption,
            "line_number": number + 1,
            "verification": "candidate_only_check_rendered_page",
        })
    return found


def index_with_fitz(pdf: Path, out: Path) -> dict:
    import fitz
    doc = open_fitz(pdf)
    source_hash = sha256_file(pdf)
    prefix = f"{source_hash[:12]}"
    text_dir = out / "text"
    text_dir.mkdir(parents=True, exist_ok=True)
    page_records = []
    for page_index in range(doc.page_count):
        page = doc.load_page(page_index)
        page_number = page_index + 1
        raw_dict = page.get_text("dict", sort=True)
        blocks = []
        for block in raw_dict.get("blocks", []):
            if block.get("type") != 0:
                continue
            lines = []
            for line in block.get("lines", []):
                span_text = "".join(span.get("text", "") for span in line.get("spans", []))
                if span_text:
                    lines.append(span_text)
            text = "\n".join(lines).strip()
            if text:
                blocks.append({
                    "block_id": f"{prefix}:p{page_number:04d}:b{len(blocks) + 1:03d}",
                    "bbox": [round(float(value), 3) for value in block.get("bbox", [])],
                    "text": text,
                })
        plain_text = page.get_text("text", sort=True)
        text_path = text_dir / f"page_{page_number:04d}.txt"
        text_path.write_text(plain_text, encoding="utf-8")
        images = []
        for image_index, info in enumerate(page.get_image_info(xrefs=True), 1):
            images.append({
                "image_id": f"{prefix}:p{page_number:04d}:i{image_index:03d}",
                "xref": info.get("xref"),
                "bbox": [round(float(v), 3) for v in info.get("bbox", [])],
                "pixel_width": info.get("width"),
                "pixel_height": info.get("height"),
                "note": "Embedded raster candidate; vector figures may have no image entry",
            })
        page_records.append({
            "page_number": page_number,
            "page_index": page_index,
            "printed_page_label": page.get_label() or None,
            "width_points": page.rect.width,
            "height_points": page.rect.height,
            "rotation": page.rotation,
            "text_path": str(text_path),
            "text_sha256": hashlib.sha256(plain_text.encode("utf-8")).hexdigest(),
            "text_characters": len(plain_text.strip()),
            "blocks": blocks,
            "caption_candidates": caption_candidates(plain_text, f"{prefix}:p{page_number:04d}"),
            "images": images,
        })
    low_text = [p["page_number"] for p in page_records if p["text_characters"] < 40]
    result = {
        "schema_version": "paper-index/v1",
        "status": "indexed_with_low_text_pages" if low_text else "indexed",
        "source": {
            "path": str(pdf.resolve()), "sha256": source_hash, "bytes": pdf.stat().st_size,
        },
        "engine": {"name": "PyMuPDF", "version": fitz.__version__},
        "page_count": doc.page_count,
        "metadata": doc.metadata,
        "pages": page_records,
        "low_text_pages_requiring_visual_or_ocr": low_text,
        "limitations": [
            "Caption candidates and embedded images are not validated evidence by themselves.",
            "A PDF page number is not the printed page number; both are retained when available.",
            "Vector figures and tables may require page rendering rather than image extraction.",
        ],
    }
    doc.close()
    return result


def index_with_pdftotext(pdf: Path, out: Path) -> dict:
    completed = subprocess.run(
        ["pdftotext", "-layout", str(pdf), "-"], capture_output=True, check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr.decode("utf-8", "replace")[:1000])
    text = completed.stdout.decode("utf-8", "replace")
    source_hash = sha256_file(pdf)
    text_dir = out / "text"
    text_dir.mkdir(parents=True, exist_ok=True)
    pages = []
    for index, page_text in enumerate(text.split("\f")):
        if index == len(text.split("\f")) - 1 and not page_text.strip():
            continue
        number = index + 1
        path = text_dir / f"page_{number:04d}.txt"
        path.write_text(page_text, encoding="utf-8")
        pages.append({
            "page_number": number, "page_index": index, "printed_page_label": None,
            "text_path": str(path), "text_characters": len(page_text.strip()),
            "text_sha256": hashlib.sha256(page_text.encode("utf-8")).hexdigest(),
            "blocks": [], "caption_candidates": caption_candidates(page_text, f"{source_hash[:12]}:p{number:04d}"),
            "images": [], "width_points": None, "height_points": None,
        })
    low_text = [p["page_number"] for p in pages if p["text_characters"] < 40]
    return {
        "schema_version": "paper-index/v1", "status": "partial_text_only",
        "source": {"path": str(pdf.resolve()), "sha256": source_hash, "bytes": pdf.stat().st_size},
        "engine": {"name": "pdftotext", "version": "system"},
        "page_count": len(pages), "pages": pages, "metadata": {},
        "low_text_pages_requiring_visual_or_ocr": low_text,
        "limitations": ["Text-only fallback; no reliable geometry, labels, or embedded-image inventory."],
    }


def command_index(args: argparse.Namespace) -> int:
    pdf = Path(args.pdf).expanduser().resolve()
    out = Path(args.out).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    if not pdf.is_file():
        write_json(out / "index_error.json", {"status": "failed", "error": "input_not_found", "path": str(pdf)})
        print(f"Input PDF not found: {pdf}", file=sys.stderr)
        return 2
    try:
        try:
            result = index_with_fitz(pdf, out)
        except ImportError:
            result = index_with_pdftotext(pdf, out)
        write_json(out / "index.json", result)
        print(json.dumps({
            "status": result["status"], "index": str(out / "index.json"),
            "pages": result["page_count"], "low_text_pages": result["low_text_pages_requiring_visual_or_ocr"],
        }, ensure_ascii=False, indent=2))
        return 0
    except PermissionError as exc:
        write_json(out / "index_error.json", {"status": "blocked", "error": "encrypted_pdf", "detail": str(exc)})
        print(str(exc), file=sys.stderr)
        return 3
    except Exception as exc:
        write_json(out / "index_error.json", {"status": "failed", "error": type(exc).__name__, "detail": str(exc)})
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 4


def command_render(args: argparse.Namespace) -> int:
    pdf = Path(args.pdf).expanduser().resolve()
    out = Path(args.out).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    try:
        doc = open_fitz(pdf)
        pages = parse_pages(args.pages, doc.page_count)
        records = []
        for number in pages:
            page = doc.load_page(number - 1)
            pixmap = page.get_pixmap(dpi=args.dpi, alpha=False)
            target = out / f"page_{number:04d}.png"
            pixmap.save(target)
            records.append({"page_number": number, "path": str(target), "dpi": args.dpi})
        sidecar = {
            "source_path": str(pdf), "source_sha256": sha256_file(pdf),
            "render_engine": "PyMuPDF", "renders": records,
        }
        write_json(out / "render_index.json", sidecar)
        print(json.dumps(sidecar, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        write_json(out / "render_error.json", {"status": "failed", "detail": str(exc)})
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 4


def command_crop(args: argparse.Namespace) -> int:
    pdf = Path(args.pdf).expanduser().resolve()
    target = Path(args.out).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        doc = open_fitz(pdf)
        if not 1 <= args.page <= doc.page_count:
            raise ValueError(f"Page {args.page} outside 1-{doc.page_count}")
        page = doc.load_page(args.page - 1)
        values = [float(v) for v in args.bbox.split(",")]
        if len(values) != 4:
            raise ValueError("bbox must be x0,y0,x1,y1")
        if args.relative:
            x0, y0, x1, y1 = values
            values = [x0 * page.rect.width, y0 * page.rect.height,
                      x1 * page.rect.width, y1 * page.rect.height]
        import fitz
        clip = fitz.Rect(*values) & page.rect
        if clip.is_empty or clip.width < 2 or clip.height < 2:
            raise ValueError("Crop is empty after intersection with the actual PDF page")
        pixmap = page.get_pixmap(dpi=args.dpi, clip=clip, alpha=False)
        pixmap.save(target)
        sidecar = {
            "source_path": str(pdf), "source_sha256": sha256_file(pdf),
            "pdf_page_number": args.page, "printed_page_label": page.get_label() or None,
            "bbox_points": [clip.x0, clip.y0, clip.x1, clip.y1],
            "relative_input": bool(args.relative), "dpi": args.dpi,
            "output": str(target), "transform": "single_raster_crop_no_resampling_after_export",
        }
        write_json(target.with_suffix(target.suffix + ".json"), sidecar)
        print(json.dumps(sidecar, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 4


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p_index = sub.add_parser("index", help="Extract per-page text, blocks, captions and images")
    p_index.add_argument("--pdf", required=True)
    p_index.add_argument("--out", required=True)
    p_index.set_defaults(func=command_index)
    p_render = sub.add_parser("render", help="Render selected PDF pages to real PNG files")
    p_render.add_argument("--pdf", required=True)
    p_render.add_argument("--out", required=True)
    p_render.add_argument("--pages", default="all")
    p_render.add_argument("--dpi", type=int, default=160)
    p_render.set_defaults(func=command_render)
    p_crop = sub.add_parser("crop", help="Crop a source figure/panel without altering its content")
    p_crop.add_argument("--pdf", required=True)
    p_crop.add_argument("--out", required=True)
    p_crop.add_argument("--page", required=True, type=int)
    p_crop.add_argument("--bbox", required=True, help="x0,y0,x1,y1 in PDF points")
    p_crop.add_argument("--relative", action="store_true", help="Treat bbox values as fractions 0-1")
    p_crop.add_argument("--dpi", type=int, default=220)
    p_crop.set_defaults(func=command_crop)
    args = parser.parse_args()
    if hasattr(args, "dpi") and not 50 <= args.dpi <= 500:
        parser.error("--dpi must be between 50 and 500")
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
