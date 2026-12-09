#!/usr/bin/env python3
"""Inspect real template layouts and starting-deck objects before planning edits."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from pptx import Presentation


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def box(shape):
    return {key: int(getattr(shape, key, 0) or 0) for key in ("left", "top", "width", "height")}


def shape_record(shape):
    record = {"name": shape.name, "shape_type": str(shape.shape_type), "box_emu": box(shape)}
    if shape.is_placeholder:
        record["placeholder"] = {"index": shape.placeholder_format.idx, "type": str(shape.placeholder_format.type)}
    if getattr(shape, "has_text_frame", False):
        record["text"] = shape.text
        record["characters"] = len(shape.text)
        record["explicit_font_sizes_pt"] = sorted({run.font.size.pt for paragraph in shape.text_frame.paragraphs for run in paragraph.runs if run.font.size})
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deck", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    path = Path(args.deck).resolve()
    prs = Presentation(str(path))
    result = {
        "schema_version": "deck-inspection/v1", "path": str(path), "sha256": sha256(path),
        "slide_width_emu": prs.slide_width, "slide_height_emu": prs.slide_height,
        "slide_inches": [prs.slide_width / 914400, prs.slide_height / 914400],
        "masters": len(prs.slide_masters), "slides": [], "layouts": [],
        "warning": "Inspect actual slides/rendered previews; layout names alone do not establish suitability or visual correctness",
    }
    for index, layout in enumerate(prs.slide_layouts):
        result["layouts"].append({
            "layout_index": index, "name": layout.name,
            "placeholders": [shape_record(shape) for shape in layout.placeholders],
        })
    for index, slide in enumerate(prs.slides, 1):
        result["slides"].append({
            "slide_number": index, "layout_name": slide.slide_layout.name,
            "title": slide.shapes.title.text if slide.shapes.title is not None else None,
            "notes_characters": len(slide.notes_slide.notes_text_frame.text) if slide.has_notes_slide and slide.notes_slide.notes_text_frame else 0,
            "shapes": [shape_record(shape) for shape in slide.shapes],
        })
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"deck": str(path), "slides": len(prs.slides), "layouts": len(prs.slide_layouts), "inspection": str(target)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
