#!/usr/bin/env python3
"""Apply guarded local slide edits and preserve non-target OOXML parts."""
from __future__ import annotations

import argparse
import json
import posixpath
import shutil
import sys
import zipfile
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pptx import Presentation

from build_deck import (
    add_bullet_box, add_image_visual, add_textbox, append_change, body_placeholder,
    choose_layout, emu_bounds, fill_placeholder, find_shape, now, sha256, write_json,
)


def shape_title(slide: Any) -> str:
    title = slide.shapes.title
    if title is not None:
        return title.text
    named = next((shape for shape in slide.shapes if shape.name == "EditableTitle"), None)
    if named is not None and getattr(named, "has_text_frame", False):
        return named.text
    return next((shape.text for shape in slide.shapes
                 if getattr(shape, "has_text_frame", False) and shape.text.strip()), "")


def replace_in_paragraph(paragraph: Any, expected: str, replacement: str, count: int) -> int:
    replaced = 0
    for run in paragraph.runs:
        if expected in run.text and (count < 0 or replaced < count):
            occurrences = run.text.count(expected)
            allowed = occurrences if count < 0 else min(occurrences, count - replaced)
            run.text = run.text.replace(expected, replacement, allowed)
            replaced += allowed
    if replaced or not paragraph.runs:
        return replaced
    full = "".join(run.text for run in paragraph.runs)
    while expected in full and (count < 0 or replaced < count):
        start = full.index(expected)
        end = start + len(expected)
        cursor = 0
        inserted = False
        for run in paragraph.runs:
            run_start, run_end = cursor, cursor + len(run.text)
            cursor = run_end
            if run_end <= start or run_start >= end:
                continue
            left = run.text[:max(0, start - run_start)]
            right = run.text[max(0, min(len(run.text), end - run_start)):]
            if not inserted:
                run.text = left + replacement + right
                inserted = True
            else:
                run.text = left + right
        replaced += 1
        full = "".join(run.text for run in paragraph.runs)
    return replaced


def set_entire_text(shape: Any, text: str) -> None:
    frame = shape.text_frame
    # Retain the first run's direct character properties where possible.
    saved = None
    for paragraph in frame.paragraphs:
        if paragraph.runs:
            saved = paragraph.runs[0]._r
            break
    frame.text = text
    if saved is not None and frame.paragraphs and frame.paragraphs[0].runs:
        target = frame.paragraphs[0].runs[0]
        for tag in ("rPr",):
            old = getattr(saved, tag, None)
            if old is not None:
                current = getattr(target._r, tag, None)
                if current is not None:
                    target._r.remove(current)
                import copy
                target._r.insert(0, copy.deepcopy(old))


def resolve_related(source_part: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join(posixpath.dirname(source_part), target))


def rels_name(part: str) -> str:
    return posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")


def related_notes(parts: list[str], archive: zipfile.ZipFile) -> set[str]:
    from xml.etree import ElementTree as ET
    result: set[str] = set()
    for part in parts:
        rels = rels_name(part)
        if rels not in archive.namelist():
            continue
        root = ET.fromstring(archive.read(rels))
        for rel in root:
            if rel.attrib.get("Type", "").endswith("/notesSlide"):
                result.add(resolve_related(part, rel.attrib["Target"]))
    return result


def preserve_package(original: Path, edited: Path, final: Path,
                     changed_slides: set[str], deleted_slides: set[str]) -> dict[str, Any]:
    with zipfile.ZipFile(original) as before, zipfile.ZipFile(edited) as after:
        changed = set(changed_slides)
        changed |= related_notes(list(changed_slides), before)
        for part in list(changed):
            changed.add(rels_name(part))
        volatile = {"[Content_Types].xml", "ppt/presentation.xml",
                    "ppt/_rels/presentation.xml.rels", "docProps/app.xml", "docProps/core.xml"}
        with zipfile.ZipFile(final, "w", compression=zipfile.ZIP_DEFLATED) as target:
            for info in after.infolist():
                name = info.filename
                if name in before.namelist() and name not in changed and name not in volatile:
                    data = before.read(name)
                else:
                    data = after.read(name)
                target.writestr(info, data)
        mismatches = []
        with zipfile.ZipFile(final) as delivered:
            for name in before.namelist():
                protected = ((name.startswith("ppt/slides/slide") and name.endswith(".xml") and
                              name not in changed_slides and name not in deleted_slides) or
                             name.startswith(("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/")))
                if protected and name in delivered.namelist() and before.read(name) != delivered.read(name):
                    mismatches.append(name)
        return {"changed_slide_parts": sorted(changed_slides),
                "deleted_slide_parts": sorted(deleted_slides),
                "preserved_related_parts": sorted(changed - changed_slides),
                "untouched_mismatches": mismatches,
                "preservation_pass": not mismatches}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--ops", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    source = args.source.resolve()
    out = args.out.resolve()
    report_path = args.report.resolve()
    raw_temp = args.report.parent / f".{out.name}.raw.tmp"
    final_temp = args.report.parent / f".{out.name}.preserved.tmp"
    try:
        if out == source:
            raise ValueError("Output must differ from the read-only source deck")
        operations = json.loads(args.ops.read_text(encoding="utf-8")).get("operations", [])
        if not operations:
            raise ValueError("No edit operations supplied")
        original_hash = sha256(source)
        prs = Presentation(str(source))
        changed_parts: set[str] = set()
        deleted_parts: set[str] = set()
        applied = []

        def current_slide(number: int) -> Any:
            if number < 1 or number > len(prs.slides):
                raise IndexError(f"Slide {number} out of range 1..{len(prs.slides)}")
            return prs.slides[number - 1]

        def mark(slide: Any) -> str:
            part = str(slide.part.partname).lstrip("/")
            changed_parts.add(part)
            return part

        def required_shape(slide: Any, reference: Any) -> Any:
            shape = find_shape(slide, reference)
            if shape is None:
                raise ValueError(f"Target shape {reference!r} not found on {slide.part.partname}")
            return shape

        for index, op in enumerate(operations, 1):
            kind = op.get("op")
            if not kind:
                raise ValueError(f"Operation {index} lacks op")
            if kind == "add_slide":
                position = int(op["position"])
                if position < 1 or position > len(prs.slides) + 1:
                    raise IndexError(f"New-slide position out of range: {position}")
                slide = prs.slides.add_slide(choose_layout(prs, op))
                slide_id = prs.slides._sldIdLst[-1]
                prs.slides._sldIdLst.remove(slide_id)
                prs.slides._sldIdLst.insert(position - 1, slide_id)
                if op.get("title"):
                    title = slide.shapes.title
                    if title is not None:
                        fill_placeholder(title, title=op["title"])
                    else:
                        add_textbox(slide, op["title"], emu_bounds([0.55, 0.35, 8.9, 0.7]), 28, True)
                bullets = op.get("bullets", [])
                if bullets:
                    body = body_placeholder(slide, op)
                    if body is not None:
                        fill_placeholder(body, bullets=bullets)
                    else:
                        add_bullet_box(slide, bullets, emu_bounds(op.get("body_bounds", [0.65, 1.35, 8.7, 5.4])))
                if op.get("notes"):
                    slide.notes_slide.notes_text_frame.text = op["notes"]
                part = mark(slide)
            else:
                slide_number = int(op.get("slide", op.get("from", 0)))
                slide = current_slide(slide_number)
                part = str(slide.part.partname).lstrip("/")
                if kind == "replace_text":
                    shape = required_shape(slide, op["shape"])
                    expected = op["expected"]
                    if not expected:
                        raise ValueError("replace_text expected must be non-empty")
                    occurrences = shape.text.count(expected)
                    replace_all = bool(op.get("replace_all", False))
                    if occurrences == 0 or (occurrences > 1 and not replace_all):
                        raise ValueError(f"Operation {index}: expected text occurs {occurrences} times on {part}; guarded replacement refused")
                    remaining = -1 if replace_all else 1
                    replaced = 0
                    for paragraph in shape.text_frame.paragraphs:
                        if remaining == 0:
                            break
                        used = replace_in_paragraph(paragraph, expected, op["replacement"], remaining)
                        replaced += used
                        if remaining > 0:
                            remaining -= used
                    if replaced != occurrences and not (not replace_all and replaced == 1):
                        raise ValueError(f"Operation {index}: cross-paragraph replacement unsupported; target whole frame explicitly")
                    changed_parts.add(part)
                elif kind == "set_text":
                    shape = required_shape(slide, op["shape"])
                    set_entire_text(shape, op["text"])
                    changed_parts.add(part)
                elif kind == "append_bullets":
                    shape = required_shape(slide, op["shape"])
                    bullets = op["bullets"]
                    if not bullets:
                        raise ValueError("append_bullets requires nonempty bullets")
                    previous_properties = shape.text_frame.paragraphs[-1]._p.pPr
                    for value in bullets:
                        paragraph = shape.text_frame.add_paragraph()
                        if previous_properties is not None:
                            if paragraph._p.pPr is not None:
                                paragraph._p.remove(paragraph._p.pPr)
                            paragraph._p.insert(0, deepcopy(previous_properties))
                        paragraph.text = value
                        paragraph.level = int(op.get("level", 0))
                    changed_parts.add(part)
                elif kind == "set_notes":
                    existing = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
                    text = op["text"]
                    if op.get("mode", "replace") == "append" and existing.strip():
                        text = existing.rstrip() + "\n\n" + text
                    slide.notes_slide.notes_text_frame.text = text
                    changed_parts.add(part)
                elif kind == "add_textbox":
                    add_textbox(slide, op["text"], emu_bounds(op["bounds"]),
                                float(op.get("font_size", 18)), bool(op.get("bold", False)))
                    changed_parts.add(part)
                elif kind in {"add_image", "replace_image"}:
                    old_shape = None
                    if kind == "replace_image":
                        old_shape = required_shape(slide, op["shape"])
                        bounds = (old_shape.left, old_shape.top, old_shape.width, old_shape.height)
                        tree = slide.shapes._spTree
                        z_index = list(tree).index(old_shape._element)
                        tree.remove(old_shape._element)
                    else:
                        bounds = emu_bounds(op["bounds"])
                    visual = {"path": op["path"], "crop": bool(op.get("crop", False)),
                              "name": op.get("name", "SourceFigure")}
                    picture = add_image_visual(slide, visual, bounds, args.ops.resolve().parent,
                                               bool(op.get("crop", False)))
                    if op.get("caption"):
                        caption_bounds = (bounds[0], bounds[1] + bounds[3], bounds[2], int(prs.slide_height * 0.05))
                        add_textbox(slide, op["caption"], caption_bounds, 10, name="EvidenceCaption")
                    if old_shape is not None:
                        tree = slide.shapes._spTree
                        tree.remove(picture._element)
                        tree.insert(z_index, picture._element)
                    changed_parts.add(part)
                elif kind == "delete_slide":
                    actual_title = shape_title(slide)
                    if actual_title != op["expected_title"]:
                        raise ValueError(f"Delete guard failed on slide {slide_number}: title {actual_title!r} != {op['expected_title']!r}")
                    slide_id = list(prs.slides._sldIdLst)[slide_number - 1]
                    prs.part.drop_rel(slide_id.rId)
                    prs.slides._sldIdLst.remove(slide_id)
                    deleted_parts.add(part)
                    changed_parts.discard(part)
                elif kind == "move_slide":
                    target = int(op["to"])
                    if target < 1 or target > len(prs.slides):
                        raise IndexError(f"Move destination out of range: {target}")
                    slide_id = list(prs.slides._sldIdLst)[slide_number - 1]
                    prs.slides._sldIdLst.remove(slide_id)
                    prs.slides._sldIdLst.insert(target - 1, slide_id)
                    # Moving changes presentation.xml but not the slide part itself.
                else:
                    raise ValueError(f"Unsupported operation: {kind!r}")
            applied.append({"index": index, "op": kind, "slide_part": part,
                            "reason": op.get("reason"), "change_id": op.get("change_id")})

        report_path.parent.mkdir(parents=True, exist_ok=True)
        prs.save(str(raw_temp))
        preservation = preserve_package(source, raw_temp, final_temp, changed_parts, deleted_parts)
        if preservation["untouched_mismatches"]:
            raise RuntimeError(f"Untouched package parts changed: {preservation['untouched_mismatches']}")
        out.parent.mkdir(parents=True, exist_ok=True)
        backup: Path | None = None
        if out.exists():
            versions = report_path.parent / "versions"
            versions.mkdir(parents=True, exist_ok=True)
            backup = versions / f"{out.stem}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}{out.suffix}"
            shutil.copy2(out, backup)
        final_temp.replace(out)
        final_hash = sha256(out)
        result = {"status": "edited", "source": str(source), "source_sha256": original_hash,
                  "output": str(out), "output_sha256": final_hash,
                  "before_slide_count": len(Presentation(str(source)).slides),
                  "after_slide_count": len(prs.slides), "operations": applied,
                  **preservation, "created_at": now()}
        write_json(report_path, result)
        append_change(out.parent / "change-records.jsonl", {
            "timestamp": now(), "revision": "guarded-local-edit", "operations": applied,
            "source_sha256": original_hash, "output_sha256": final_hash,
            "preservation_pass": preservation["preservation_pass"], "report": str(report_path),
            "rollback": str(backup) if backup else None,
        })
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        error = {"status": "failed", "error": f"{type(exc).__name__}: {exc}", "created_at": now()}
        write_json(report_path, error)
        print(json.dumps(error, ensure_ascii=False), file=sys.stderr)
        return 1
    finally:
        for path in (raw_temp, final_temp):
            if path.exists():
                path.unlink()


if __name__ == "__main__":
    sys.exit(main())
