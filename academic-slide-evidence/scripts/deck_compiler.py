#!/usr/bin/env python3
"""Compile an Agent-authored academic slide plan into a real master/layout PPTX.

Scientific wording and values remain the Agent's responsibility. This compiler preserves
OOXML inheritance, uses native editable objects and records all fallbacks and migrations.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import posixpath
import re
import sys
from typing import Any
import zipfile
from xml.etree import ElementTree as ET

try:
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData, XyChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
    from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER
    from pptx.enum.text import MSO_AUTO_SIZE, PP_ALIGN
    from pptx.util import Emu, Pt
    from pptx.opc.package import PartFactory
    from pptx.opc.packuri import PackURI
    PYTHON_PPTX_AVAILABLE = True
    PYTHON_PPTX_IMPORT_ERROR = None
except ImportError as import_error:
    # Function bodies retain the proven python-pptx implementation, but importing
    # this CLI must also work with Python's standard library alone.
    PYTHON_PPTX_AVAILABLE = False
    PYTHON_PPTX_IMPORT_ERROR = f"{type(import_error).__name__}: {import_error}"
    Presentation = None

# Trusted sibling modules must be discoverable even under python -I isolation.
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def dump(path: str | Path, value: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + f".tmp-{os.getpid()}")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, target)


def text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def remove_all_slides(presentation: Any) -> dict[str, Any]:
    slide_ids = list(presentation.slides._sldIdLst)
    removed_ids: set[str] = set()
    removed_relationships: set[str] = set()
    for slide_id in slide_ids:
        relationship_id = slide_id.rId
        removed_ids.add(str(slide_id.get("id", "")))
        removed_relationships.add(relationship_id)
        presentation.part.drop_rel(relationship_id)
        presentation.slides._sldIdLst.remove(slide_id)
    root = presentation.part._element
    removed_section_members = 0
    for node in list(root.xpath(".//*[local-name()='sldId' and namespace-uri()='http://purl.oclc.org/ooxml/presentationml/main']")):
        if node.get("id") in removed_ids:
            node.getparent().remove(node)
            removed_section_members += 1
    removed_custom_shows = 0
    removed_custom_ids: set[str] = set()
    relationship_attribute = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    for node in list(root.xpath(".//*[local-name()='custShow']//*[local-name()='sld']")):
        relationship_id = node.get(relationship_attribute)
        if relationship_id in removed_relationships:
            custom_show = node.getparent().getparent()
            custom_show.getparent().remove(custom_show)
            removed_custom_ids.add(str(custom_show.get("id", "")))
            removed_custom_shows += 1
    return {"removed_slide_count": len(slide_ids), "removed_section_members": removed_section_members,
            "removed_custom_show_count": removed_custom_shows, "removed_custom_show_ids": sorted(removed_custom_ids)}


def placeholder_type(shape: Any) -> str:
    try:
        return str(shape.placeholder_format.type)
    except Exception:
        return ""


def is_type(shape: Any, *names: str) -> bool:
    value = placeholder_type(shape).upper()
    return any(name in value for name in names)


def placeholders(slide_or_layout: Any) -> list[Any]:
    return list(slide_or_layout.placeholders)


def layout_score(layout: Any, slide_spec: dict[str, Any]) -> float:
    role = slide_spec.get("role", "content")
    shapes = placeholders(layout)
    types = [placeholder_type(shape).upper() for shape in shapes]
    score = 0.0
    has_title = any("TITLE" in value for value in types)
    has_body = any(any(key in value for key in ("BODY", "OBJECT")) for value in types)
    has_picture = any("PICTURE" in value for value in types)
    has_subtitle = any("SUBTITLE" in value for value in types)
    if role == "cover":
        score += 15 if has_title else -20
        score += 8 if has_subtitle else 0
        if slide_spec.get("subtitle") and not has_subtitle:
            score -= 6
    elif role == "section":
        score += 12 if any("SECTION_HEADER" in value for value in types) else 4 if has_title else -10
    else:
        score += 15 if has_title else -20
        if slide_spec.get("bullets") or slide_spec.get("placeholder_text"):
            score += 12 if has_body else -10
        if slide_spec.get("visuals"):
            score += 8 if has_picture else 0
        if slide_spec.get("tables") or slide_spec.get("charts"):
            score += 8 if has_body else -4
        if not slide_spec.get("bullets") and not slide_spec.get("placeholder_text") and not slide_spec.get("visuals"):
            score += 2 if has_title else 0
    score -= 0.15 * max(0, len(shapes) - 4)
    return score


def select_layout(presentation: Any, slide_spec: dict[str, Any], report: dict[str, Any]) -> Any:
    requested = slide_spec.get("layout") or {}
    if isinstance(requested, str):
        requested = {"name": requested}
    master_index = int(requested.get("master_index", slide_spec.get("master_index", 0)))
    masters = list(presentation.slide_masters)
    if not masters:
        raise ValueError("Template has no slide master; refusing to simulate template inheritance")
    if master_index < 0 or master_index >= len(masters):
        raise ValueError(f"Requested master_index {master_index} outside 0..{len(masters)-1}")
    candidates = [(master_index, layout_index, layout) for layout_index, layout in enumerate(masters[master_index].slide_layouts)]
    if requested.get("allow_any_master", False):
        candidates = [(mi, li, layout) for mi, master in enumerate(masters) for li, layout in enumerate(master.slide_layouts)]
    if requested.get("name"):
        exact = [item for item in candidates if item[2].name == requested["name"]]
        if exact:
            return exact[0][2]
        if requested.get("allow_fallback", slide_spec.get("allow_layout_fallback", True)) is False:
            raise ValueError(f"Required layout not found on selected master: {requested['name']}")
        report["fallbacks"].append({"slide_id": slide_spec.get("slide_id"), "kind": "layout_name_missing",
                                    "requested": requested["name"], "action": "ranked alternative on a real template master"})
    elif "layout_index" in requested:
        index = int(requested["layout_index"])
        if 0 <= index < len(masters[master_index].slide_layouts):
            return masters[master_index].slide_layouts[index]
        if requested.get("allow_fallback", slide_spec.get("allow_layout_fallback", True)) is False:
            raise ValueError(f"Required layout_index {index} unavailable")
        report["fallbacks"].append({"slide_id": slide_spec.get("slide_id"), "kind": "layout_index_missing",
                                    "requested": index, "action": "ranked alternative on selected master"})
    elif not candidates:
        raise ValueError("Selected master has no slide layouts")
    ranked = sorted(candidates, key=lambda item: (-layout_score(item[2], slide_spec), item[0], item[1]))
    if not ranked:
        raise ValueError("No usable layout in actual template")
    chosen = ranked[0]
    report["layout_choices"].append({"slide_id": slide_spec.get("slide_id"), "master_index": chosen[0],
                                     "layout_index": chosen[1], "layout_name": chosen[2].name,
                                     "layout_partname": str(chosen[2].part.partname), "score": layout_score(chosen[2], slide_spec)})
    return chosen[2]


def find_placeholder(slide: Any, selector: Any, occurrence: int = 0) -> Any | None:
    shapes = list(slide.placeholders)
    if selector is None:
        return None
    key = str(selector)
    if key.startswith("idx:"):
        wanted = int(key.split(":", 1)[1])
        return next((shape for shape in shapes if shape.placeholder_format.idx == wanted), None)
    if key.isdigit():
        wanted = int(key)
        return next((shape for shape in shapes if shape.placeholder_format.idx == wanted), None)
    if key == "title":
        return slide.shapes.title
    if key == "subtitle":
        return next((shape for shape in shapes if is_type(shape, "SUBTITLE")), None)
    if key in ("body", "content", "text"):
        candidates = [shape for shape in shapes if is_type(shape, "BODY", "OBJECT") and not is_type(shape, "TITLE", "SUBTITLE")]
        return candidates[occurrence] if occurrence < len(candidates) else None
    if key in ("picture", "image"):
        candidates = [shape for shape in shapes if is_type(shape, "PICTURE")]
        return candidates[occurrence] if occurrence < len(candidates) else None
    if key in ("footer", "source"):
        return next((shape for shape in shapes if is_type(shape, "FOOTER")), None)
    if key in ("slide_number", "page_number"):
        return next((shape for shape in shapes if is_type(shape, "SLIDE_NUMBER")), None)
    matches = [shape for shape in shapes if shape.name == key]
    return matches[0] if matches else None


def set_shape_text(shape: Any, entries: list[Any], font_pt: float | None = None) -> None:
    if not getattr(shape, "has_text_frame", False):
        raise ValueError(f"Placeholder {shape.name} cannot accept text")
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.auto_size = MSO_AUTO_SIZE.NONE
    for index, entry in enumerate(entries):
        item = {"text": entry} if isinstance(entry, str) else entry
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.text = str(item.get("text", ""))
        paragraph.level = int(item.get("level", 0))
        if item.get("bold") is not None:
            for run in paragraph.runs:
                run.font.bold = bool(item["bold"])
        size = item.get("font_pt", font_pt)
        if size is not None:
            for run in paragraph.runs:
                run.font.size = Pt(float(size))
        if item.get("align") == "center":
            paragraph.alignment = PP_ALIGN.CENTER


def estimate_lines(value: str, width_pt: float, font_pt: float) -> int:
    if not value:
        return 1
    # One CJK glyph is approximately one em; do not apply the narrower Latin average to Chinese text.
    capacity = max(4.0, width_pt / max(1.0, font_pt))
    lines = 0
    for explicit_line in value.splitlines() or [""]:
        visual_length = sum(1.0 if ord(char) > 255 else 0.55 for char in explicit_line)
        lines += max(1, math.ceil(visual_length / capacity))
    return lines


def fitted_size(shape: Any, entries: list[Any], requested: float, floor: float) -> tuple[float, bool]:
    for entry in entries:
        if not isinstance(entry, str) and entry.get("font_pt") is not None and float(entry["font_pt"]) < floor:
            raise ValueError(f"Explicit font {float(entry['font_pt']):g}pt is below the {floor:g}pt role floor; reflow instead of shrinking")
    width_pt = int(shape.width) / 12700.0
    height_pt = int(shape.height) / 12700.0
    usable_height = max(10.0, height_pt - 8.0)
    for size in range(int(requested), int(floor) - 1, -1):
        needed = 0.0
        for entry in entries:
            item = {"text": entry} if isinstance(entry, str) else entry
            level = int(item.get("level", 0))
            entry_size = float(item.get("font_pt", size)) if not isinstance(item, str) else float(size)
            lines = estimate_lines(str(item.get("text", "")), width_pt - level * 15, entry_size)
            needed += lines * entry_size * 1.20 + entry_size * 0.35
        if needed <= usable_height:
            return float(size), float(size) < requested
    required = sum(max(1, estimate_lines(str(({"text": item} if isinstance(item, str) else item).get("text", "")),
                                              width_pt, floor)) * floor * 1.20 + floor * 0.35 for item in entries)
    if required > usable_height * 1.08:
        raise ValueError(f"Text cannot fit {shape.name} at the {floor:g}pt floor; shorten/reflow/split instead of illegible shrinking")
    return float(floor), True


def add_text_fallback(slide: Any, template_shape: Any | None, entries: list[Any], font_pt: float,
                      report: dict[str, Any], slide_id: str, purpose: str, floor_pt: float = 16) -> Any:
    if template_shape is not None:
        left, top, width, height = template_shape.left, template_shape.top, template_shape.width, template_shape.height
    else:
        presentation_size = slide.part.package.presentation_part.presentation.slide_width
        left = int(presentation_size * 0.07)
        width = int(presentation_size * 0.86)
        if purpose == "title":
            top, height = Emu(320000), Emu(1050000)
        else:
            top, height = Emu(1200000), Emu(4300000)
    shape = slide.shapes.add_textbox(left, top, width, height)
    actual_size, shrunk = fitted_size(shape, entries, font_pt, floor_pt)
    set_shape_text(shape, entries, actual_size)
    if shrunk:
        report.setdefault("warnings", []).append({"slide_id": slide_id, "code": "missing_placeholder_fallback_text_shrunk",
                                   "purpose": purpose, "requested_pt": font_pt, "actual_pt": actual_size, "floor_pt": floor_pt})
    report["fallbacks"].append({"slide_id": slide_id, "kind": "ordinary_textbox_for_missing_placeholder", "purpose": purpose,
                                "disclosure": "This is not placeholder inheritance; the selected real layout/master is retained"})
    return shape


def geometry_box(left: Any, top: Any, width: Any, height: Any) -> Any:
    return type("Box", (), {"left": Emu(int(left)), "top": Emu(int(top)),
                            "width": Emu(int(width)), "height": Emu(int(height))})()


def shared_content_regions(slide: Any, slide_spec: dict[str, Any], slide_id: str,
                           report: dict[str, Any]) -> dict[tuple[str, int], Any]:
    """Partition only implicit uses of the same body box; explicit geometry/layout wins."""
    body_shape = find_placeholder(slide, slide_spec.get("body_placeholder", "body"))
    if body_shape is None:
        return {}
    shared: list[tuple[str, int]] = []
    for kind, collection in (("table", slide_spec.get("tables", [])), ("chart", slide_spec.get("charts", []))):
        for index, item in enumerate(collection):
            explicit = all(key in item for key in ("left", "top", "width", "height"))
            placeholder = find_placeholder(slide, item.get("placeholder", "body"))
            if not explicit and placeholder is not None and placeholder._element is body_shape._element:
                shared.append((kind, index))
    for index, visual in enumerate(slide_spec.get("visuals", [])):
        if visual.get("source_shape") or all(key in visual for key in ("left", "top", "width", "height")):
            continue
        picture_placeholder = find_placeholder(slide, visual.get("placeholder", "picture"), int(visual.get("occurrence", 0)))
        geometry_shape = find_placeholder(slide, visual.get("geometry_from", "body"))
        if picture_placeholder is None and geometry_shape is not None and geometry_shape._element is body_shape._element:
            shared.append(("visual", index))
    if not shared:
        return {}
    for selector in slide_spec.get("placeholder_text", {}):
        selected = find_placeholder(slide, selector)
        if selected is not None and selected._element is body_shape._element and slide_spec.get("bullets"):
            raise ValueError(f"Slide {slide_id} mixes separate body text entries with bullets; consolidate them before shared-region partitioning")
    full_left, full_top, full_width, full_height = (int(body_shape.left), int(body_shape.top), int(body_shape.width), int(body_shape.height))
    gap = 110000
    has_text = bool(slide_spec.get("bullets"))
    text_height = int(full_height * 0.38) if has_text else 0
    if has_text:
        # Materialize the complete inherited rectangle first; setting only height can leave width=0 on python-pptx placeholders.
        body_shape.left, body_shape.top = Emu(full_left), Emu(full_top)
        body_shape.width, body_shape.height = Emu(full_width), Emu(full_height)
        body_shape.height = Emu(text_height)
    object_top = full_top + text_height + (gap if has_text else 0)
    object_height = full_height - text_height - (gap if has_text else 0)
    if object_height < body_shape.width * 0.06:
        raise ValueError(f"Slide {slide_id} has insufficient body-region height for text plus native/visual objects")
    count = len(shared)
    columns = 1 if count == 1 else 2 if count <= 4 else math.ceil(math.sqrt(count))
    rows = math.ceil(count / columns)
    cell_width = (full_width - gap * (columns - 1)) / columns
    cell_height = (object_height - gap * (rows - 1)) / rows
    regions: dict[tuple[str, int], Any] = {}
    region_record = []
    for position, key in enumerate(shared):
        row, column = divmod(position, columns)
        box = geometry_box(full_left + column * (cell_width + gap), object_top + row * (cell_height + gap),
                           cell_width, cell_height)
        regions[key] = box
        region_record.append({"kind": key[0], "index": key[1], "left": int(box.left), "top": int(box.top),
                              "width": int(box.width), "height": int(box.height)})
    report.setdefault("shared_region_partitions", []).append({"slide_id": slide_id, "body_text_height": text_height,
                  "object_count": count, "grid": [rows, columns], "regions": region_record})
    return regions


def attach_caption(slide: Any, object_spec: dict[str, Any], box: Any,
                          slide_spec: dict[str, Any], purpose: str) -> tuple[Any, Any | None, dict[str, Any] | None]:
    caption = str(object_spec.get("caption", "")).strip()
    if not caption:
        return box, None, None
    selector = object_spec.get("caption_placeholder")
    caption_shape = find_placeholder(slide, selector) if selector else None
    if caption_shape is not None:
        set_shape_text(caption_shape, [caption], float(slide_spec.get("style", {}).get("caption_pt", 12)))
        return box, caption_shape, {"purpose": f"{purpose}_caption", "shape": caption_shape.name,
                                   "mode": "actual_placeholder", "text": caption}
    caption_pt = float(slide_spec.get("style", {}).get("caption_pt", 12))
    caption_lines = estimate_lines(caption, int(box.width) / 12700.0 - 8.0, caption_pt)
    caption_height = int((caption_lines * caption_pt * 1.25 + 6) * 12700)
    if caption_height > int(box.height) * 0.45 or int(box.height) - caption_height < 750000:
        raise ValueError(f"Caption leaves insufficient visual-object area for {purpose}; shorten or enlarge its region")
    content_box = geometry_box(box.left, box.top, box.width, int(box.height) - caption_height)
    caption_box = geometry_box(box.left, int(box.top) + int(box.height) - caption_height, box.width, caption_height)
    caption_shape = slide.shapes.add_textbox(caption_box.left, caption_box.top, caption_box.width, caption_box.height)
    caption_size, shrunk = fitted_size(caption_shape, [caption], caption_pt, 9)
    set_shape_text(caption_shape, [caption], caption_size)
    return content_box, caption_shape, {"purpose": f"{purpose}_caption", "shape": caption_shape.name,
                                       "mode": "reserved_textbox", "text": caption, "font_pt": caption_size,
                                       "geometry": {"left": int(caption_shape.left), "top": int(caption_shape.top),
                                                    "width": int(caption_shape.width), "height": int(caption_shape.height)}}


def citation_text(slide_spec: dict[str, Any]) -> str:
    if slide_spec.get("citation_text"):
        return str(slide_spec["citation_text"])
    parts = []
    for evidence in slide_spec.get("evidence", []):
        source = Path(str(evidence.get("source_file", "source"))).name
        parts.append(f"{evidence.get('evidence_id')}: {source}, p.{evidence.get('page')}, {evidence.get('locator')}")
    return " | ".join(parts)[:500]


def notes_text(slide_spec: dict[str, Any], source_notes: str = "") -> str:
    lines = [str(slide_spec.get("notes", "")).strip()]
    if source_notes.strip():
        lines.extend(["", "[Original starting-deck notes]", source_notes.strip()])
    lines.extend(["", "[Evidence map — not part of the spoken script]"])
    for evidence in slide_spec.get("evidence", []):
        lines.append(f"{evidence.get('evidence_id')} | {evidence.get('source_file')} | p.{evidence.get('page')} | "
                     f"{evidence.get('locator')} | quote: {evidence.get('quote')}")
    uncertainties = slide_spec.get("uncertainty", [])
    if uncertainties:
        lines.append("[Uncertainty] " + " | ".join(str(item) for item in uncertainties))
    return "\n".join(lines).strip()


def insert_picture_contain(slide: Any, placeholder: Any | None, image_path: Path, box: Any,
                           fit: str) -> tuple[Any, dict[str, Any]]:
    from PIL import Image
    with Image.open(image_path) as image:
        native_width, native_height = image.size
    if native_width <= 0 or native_height <= 0 or box.width <= 0 or box.height <= 0:
        raise ValueError(f"Degenerate picture or container: {image_path}")
    native_ratio = native_width / native_height
    box_ratio = float(box.width) / float(box.height)
    if fit == "fill" and placeholder is not None and is_type(placeholder, "PICTURE"):
        picture = placeholder.insert_picture(str(image_path))
        return picture, {"fit": "fill-with-explicit-crop", "native_pixels": [native_width, native_height],
                         "crop": [float(picture.crop_left), float(picture.crop_top), float(picture.crop_right), float(picture.crop_bottom)]}
    if fit == "contain":
        if native_ratio >= box_ratio:
            width = int(box.width)
            height = int(round(width / native_ratio))
        else:
            height = int(box.height)
            width = int(round(height * native_ratio))
        left = int(box.left + (box.width - width) / 2)
        top = int(box.top + (box.height - height) / 2)
        if placeholder is not None and is_type(placeholder, "PICTURE"):
            picture = placeholder.insert_picture(str(image_path))
            picture.crop_left = picture.crop_right = picture.crop_top = picture.crop_bottom = 0
            picture.left, picture.top, picture.width, picture.height = left, top, width, height
        else:
            picture = slide.shapes.add_picture(str(image_path), left, top, width, height)
        return picture, {"fit": "contain", "native_pixels": [native_width, native_height], "crop": [0, 0, 0, 0]}
    raise ValueError("fit must be contain; fill is permitted only in a real picture placeholder with recorded crop")


def add_native_table(slide: Any, table_spec: dict[str, Any], box: Any, font_pt: float) -> Any:
    columns = table_spec.get("columns", [])
    rows = table_spec.get("rows", [])
    if not columns or not all(isinstance(row, list) and len(row) == len(columns) for row in rows):
        raise ValueError("Native table requires columns and rows with equal cell counts")
    graphic_frame = slide.shapes.add_table(len(rows) + 1, len(columns), box.left, box.top, box.width, box.height)
    table = graphic_frame.table
    for column, value in enumerate(columns):
        table.cell(0, column).text = str(value)
    for row_index, row in enumerate(rows, 1):
        for column, value in enumerate(row):
            table.cell(row_index, column).text = str(value)
    row_height_pt = int(box.height) / 12700.0 / max(1, len(table.rows))
    usable_width_pt = max(12.0, int(box.width) / 12700.0 / max(1, len(columns)) - 9.0)
    actual_font = None
    for candidate in range(int(font_pt), 8, -1):
        fits = True
        for row_index, row in enumerate(table.rows):
            for cell in row.cells:
                lines = estimate_lines(cell.text, usable_width_pt, candidate)
                if lines * candidate * 1.20 + 6.0 > row_height_pt:
                    fits = False
                    break
            if not fits:
                break
        if fits:
            actual_font = float(candidate)
            break
    if actual_font is None:
        raise ValueError(f"Native table cannot fit at the 9pt floor in the declared {row_height_pt:.1f}pt row height; reflow or enlarge")
    for row_index, row in enumerate(table.rows):
        for cell in row.cells:
            cell.margin_left = cell.margin_right = Emu(50000)
            cell.margin_top = cell.margin_bottom = Emu(35000)
            cell.text_frame.word_wrap = True
            cell.text_frame.auto_size = MSO_AUTO_SIZE.NONE
            for paragraph in cell.text_frame.paragraphs:
                for run in paragraph.runs:
                    run.font.size = Pt(actual_font)
                    if row_index == 0:
                        run.font.bold = True
    return graphic_frame


def finite_numeric(values: Any) -> bool:
    return isinstance(values, list) and bool(values) and all(
        isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) for value in values)


def add_native_chart(slide: Any, chart_spec: dict[str, Any], box: Any) -> Any:
    series = chart_spec.get("series", [])
    kind_name = str(chart_spec.get("kind", "column")).lower()
    kinds = {
        "column": XL_CHART_TYPE.COLUMN_CLUSTERED, "bar": XL_CHART_TYPE.BAR_CLUSTERED,
        "line": XL_CHART_TYPE.LINE_MARKERS, "area": XL_CHART_TYPE.AREA,
        "pie": XL_CHART_TYPE.PIE, "scatter": XL_CHART_TYPE.XY_SCATTER,
    }
    if kind_name not in kinds:
        raise ValueError(f"Unsupported native chart kind: {kind_name}; use an original sourced image instead of an invented chart type")
    if not series:
        raise ValueError("Native chart requires at least one series")
    if kind_name == "scatter":
        data = XyChartData()
        for item in series:
            x_values, y_values = item.get("x_values"), item.get("values")
            if not finite_numeric(x_values) or not finite_numeric(y_values) or len(x_values) != len(y_values):
                raise ValueError("XY scatter needs equal-length, finite numeric x_values and values per series")
            points = data.add_series(str(item.get("name", "Series")))
            for x_value, y_value in zip(x_values, y_values):
                points.add_data_point(x_value, y_value)
    else:
        data = CategoryChartData()
        data.categories = [str(item) for item in chart_spec.get("categories", [])]
        if not data.categories:
            raise ValueError("Category chart requires categories")
        for item in series:
            values = item.get("values", [])
            if len(values) != len(data.categories) or not finite_numeric(values):
                raise ValueError("Each chart series needs one finite numeric value per category")
            data.add_series(str(item.get("name", "Series")), values)
    graphic_frame = slide.shapes.add_chart(kinds[kind_name], box.left, box.top, box.width, box.height, data)
    chart = graphic_frame.chart
    chart.has_title = bool(chart_spec.get("chart_title"))
    if chart.has_title:
        chart.chart_title.text_frame.text = str(chart_spec["chart_title"])
    chart.has_legend = chart_spec.get("legend", len(series) > 1)
    if chart.has_legend:
        chart.legend.position = XL_LEGEND_POSITION.BOTTOM
        chart.legend.include_in_layout = False
    if chart_spec.get("value_axis_title") and hasattr(chart, "value_axis"):
        chart.value_axis.has_title = True
        chart.value_axis.axis_title.text_frame.text = str(chart_spec["value_axis_title"])
    if chart_spec.get("category_axis_title") and hasattr(chart, "category_axis"):
        chart.category_axis.has_title = True
        chart.category_axis.axis_title.text_frame.text = str(chart_spec["category_axis_title"])
    return graphic_frame


def top_level_geometry_transform(element: Any, scale: float, dx: float, dy: float) -> None:
    # Top-level xfrm only. Group children retain local coordinates and aspect ratios.
    xfrms = element.xpath("./p:spPr/a:xfrm | ./p:grpSpPr/a:xfrm | ./p:xfrm")
    if not xfrms:
        return
    xfrm = xfrms[0]
    ns = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    off = xfrm.find(ns + "off")
    ext = xfrm.find(ns + "ext")
    if off is not None:
        off.set("x", str(round(int(off.get("x", "0")) * scale + dx)))
        off.set("y", str(round(int(off.get("y", "0")) * scale + dy)))
    if ext is not None:
        ext.set("cx", str(round(int(ext.get("cx", "0")) * scale)))
        ext.set("cy", str(round(int(ext.get("cy", "0")) * scale)))


def next_shape_id(slide: Any) -> int:
    ids = []
    for node in slide.shapes._spTree.xpath(".//p:cNvPr"):
        try:
            ids.append(int(node.get("id")))
        except Exception:
            pass
    return max(ids or [1]) + 1


def should_migrate(shape: Any, migration: dict[str, Any]) -> tuple[bool, str]:
    shape_id = str(shape.shape_id)
    include = {str(item) for item in migration.get("include_shape_ids", [])}
    exclude = {str(item) for item in migration.get("exclude_shape_ids", [])}
    if shape_id in exclude or shape.name in set(migration.get("exclude_shape_names", [])):
        return False, "explicitly excluded by reviewed migration plan"
    if include and shape_id not in include and shape.name not in set(migration.get("include_shape_names", [])):
        return False, "not selected by include_shape_ids/include_shape_names"
    shape_type = str(shape.shape_type).upper()
    if any(key in shape_type for key in ("PICTURE", "CHART", "TABLE", "GROUP", "MEDIA", "LINKED_PICTURE", "EMBEDDED_OLE_OBJECT")):
        return True, "native visual/media object migrated with relationships"
    if getattr(shape, "has_chart", False) or getattr(shape, "has_table", False):
        return True, "native chart/table migrated with related parts"
    if "LINE" in shape_type or "CONNECTOR" in shape_type:
        return True, "connector retained for scientific diagram"
    if "AUTO_SHAPE" in shape_type and migration.get("copy_diagram_shapes", True):
        return True, "editable diagram/autoshape retained"
    if "FREEFORM" in shape_type:
        return True, "editable freeform retained"
    if getattr(shape, "has_text_frame", False) and text(shape.text):
        return False, "source text represented by reviewed target placeholder content, not duplicated"
    if migration.get("keep_source_decorations", False):
        return True, "source decorative object explicitly retained"
    return False, "old-template decoration or empty text object not migrated"


class CrossPackagePartCloner:
    """Clone related OPC parts into unique target partnames and remap each part's relationship IDs."""
    REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"

    def __init__(self, target_package: Any):
        self.target_package = target_package
        self.memo: dict[Any, Any] = {}
        self.renames: dict[str, str] = {}
        self.used = {str(part.partname).casefold() for part in target_package.iter_parts()}

    def unique_partname(self, source_part: Any) -> Any:
        self.used.update(str(part.partname).casefold() for part in self.target_package.iter_parts())
        original = str(source_part.partname)
        if original.casefold() not in self.used:
            candidate = original
        else:
            stem, extension = posixpath.splitext(original)
            match = re.fullmatch(r"(.*?)(\d+)", stem)
            prefix = match.group(1) if match else stem + "_imported"
            number = 1
            while True:
                candidate = f"{prefix}{number}{extension}"
                if candidate.casefold() not in self.used:
                    break
                number += 1
        self.used.add(candidate.casefold())
        if candidate != original:
            self.renames[original] = candidate
        return PackURI(candidate)

    def clone(self, source_part: Any) -> Any:
        if source_part in self.memo:
            return self.memo[source_part]
        new_part = PartFactory(self.unique_partname(source_part), source_part.content_type,
                               self.target_package, source_part.blob)
        self.memo[source_part] = new_part
        relationship_map: dict[str, str] = {}
        for rel in source_part.rels.values():
            if rel.is_external:
                new_id = new_part.relate_to(rel.target_ref, rel.reltype, is_external=True)
            else:
                new_id = new_part.relate_to(self.clone(rel.target_part), rel.reltype)
            relationship_map[rel.rId] = new_id
        element = getattr(new_part, "_element", None)
        if element is not None:
            for node in element.iter():
                for attr_name, old_id in list(node.attrib.items()):
                    if attr_name.startswith(self.REL_NS) and old_id in relationship_map:
                        node.set(attr_name, relationship_map[old_id])
        return new_part

    def assert_unique(self) -> None:
        seen: set[str] = set()
        duplicates: set[str] = set()
        for part in self.target_package.iter_parts():
            key = str(part.partname).casefold()
            if key in seen:
                duplicates.add(str(part.partname))
            seen.add(key)
        if duplicates:
            raise ValueError("Cross-package migration produced duplicate OPC partnames: " + ", ".join(sorted(duplicates)))


def assert_unique_zip_members(path: Path) -> None:
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        duplicates = sorted({name for name in names if names.count(name) > 1})
        bad_member = archive.testzip()
    if duplicates:
        raise ValueError("Saved PPTX has duplicate ZIP member names: " + ", ".join(duplicates))
    if bad_member:
        raise ValueError("Saved PPTX failed ZIP CRC validation at " + bad_member)


def migrate_native_shapes(source_slide: Any, target_slide: Any, source_size: tuple[int, int],
                          target_size: tuple[int, int], migration: dict[str, Any],
                          part_cloner: CrossPackagePartCloner) -> dict[str, Any]:
    ledger = []
    source_width, source_height = source_size
    target_width, target_height = target_size
    scale = min(target_width / source_width, target_height / source_height)
    dx = (target_width - source_width * scale) / 2
    dy = (target_height - source_height * scale) / 2
    for shape in source_slide.shapes:
        keep, reason = should_migrate(shape, migration)
        item = {"source_shape_id": shape.shape_id, "source_shape_name": shape.name,
                "source_shape_type": str(shape.shape_type), "source_text": text(shape.text)[:1000] if getattr(shape, "has_text_frame", False) else "",
                "migrated": keep, "disposition": reason}
        if not keep:
            ledger.append(item)
            continue
        element = copy.deepcopy(shape.element)
        relationship_map = {}
        relationship_namespace = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
        for node in element.iter():
            for attribute_name, old_id in list(node.attrib.items()):
                if not attribute_name.startswith(relationship_namespace) or not old_id:
                    continue
                if old_id in relationship_map:
                    node.set(attribute_name, relationship_map[old_id])
                    continue
                try:
                    relationship = source_slide.part.rels[old_id]
                    if relationship.is_external:
                        new_id = target_slide.part.relate_to(relationship.target_ref, relationship.reltype, is_external=True)
                    else:
                        # Fresh target-owned parts avoid media/chart/workbook partname collisions and preserve descendants.
                        new_id = target_slide.part.relate_to(part_cloner.clone(relationship.target_part), relationship.reltype)
                    relationship_map[old_id] = new_id
                    node.set(attribute_name, new_id)
                except Exception as exc:
                    raise ValueError(f"Failed to migrate relationship {old_id} for source shape {shape.name}: {exc}") from exc
        top_level_geometry_transform(element, scale, dx, dy)
        new_id = next_shape_id(target_slide)
        for node in element.xpath(".//p:cNvPr"):
            node.set("id", str(new_id))
            new_id += 1
        target_slide.shapes._spTree.insert_element_before(element, "p:extLst")
        item["relationship_id_map"] = relationship_map
        item["uniform_geometry_scale"] = scale
        ledger.append(item)
    return {"objects": ledger, "uniform_scale": scale, "offset_emu": [dx, dy],
            "migrated_count": sum(item["migrated"] for item in ledger),
            "not_migrated_count": sum(not item["migrated"] for item in ledger)}


def source_notes(slide: Any) -> str:
    if not getattr(slide, "has_notes_slide", False):
        return ""
    try:
        return slide.notes_slide.notes_text_frame.text
    except Exception:
        return ""


def native_shape_signature(shape: Any) -> dict[str, Any] | None:
    if getattr(shape, "has_table", False):
        return {"kind": "table", "cells": [[cell.text for cell in row.cells] for row in shape.table.rows]}
    if getattr(shape, "has_chart", False):
        chart = shape.chart
        categories = []
        try:
            categories = [str(item) for item in chart.plots[0].categories]
        except Exception:
            categories = ["unsupported-category-axis"]
        series = []
        for item in chart.series:
            try:
                values = list(item.values)
            except Exception:
                values = ["unsupported-series-values"]
            series.append({"name": str(item.name), "values": values})
        # XY charts need independent x-coordinate verification, not just a Y/category comparison.
        xml_series = chart._chartSpace.xpath(".//*[local-name()='scatterChart']//*[local-name()='ser']")
        for index, nodes in enumerate(xml_series):
            points = nodes.xpath("./*[local-name()='xVal']//*[local-name()='pt']")
            if not points:
                continue
            x_values = [float(pt.xpath("./*[local-name()='v']")[0].text) for pt in points]
            if index < len(series):
                series[index]["x_values"] = x_values
        signature: dict[str, Any] = {"kind": "chart", "chart_type": str(chart.chart_type),
                                     "categories": categories, "series": series}
        try:
            workbook = chart.part.chart_workbook.xlsx_part
            signature["embedded_workbook_sha256"] = hashlib.sha256(workbook.blob).hexdigest() if workbook else None
        except Exception:
            signature["embedded_workbook_sha256"] = "unavailable"
        return signature
    if "PICTURE" in str(shape.shape_type).upper():
        try:
            return {"kind": "picture", "image_sha256": hashlib.sha256(shape.image.blob).hexdigest()}
        except Exception:
            return {"kind": "picture", "image_sha256": "unavailable"}
    return None


def verify_saved_migrations(plan: dict[str, Any], source_presentation: Any, reopened: Any,
                            build_report: dict[str, Any]) -> None:
    failures = []
    for index, slide_report in enumerate(build_report.get("slides", []), 1):
        migration = slide_report.get("migration")
        if not migration:
            continue
        slide_spec = plan["slides"][index - 1]
        source_slide = source_presentation.slides[int(slide_spec.get("source_slide", index)) - 1]
        target_slide = reopened.slides[index - 1]
        checks = []
        for item in migration.get("objects", []):
            if not item.get("migrated"):
                continue
            source_shape = next((shape for shape in source_slide.shapes if shape.shape_id == item["source_shape_id"]), None)
            if source_shape is None:
                failures.append(f"{slide_report['slide_id']}: source shape {item['source_shape_id']} disappeared before verification")
                continue
            expected = native_shape_signature(source_shape)
            if expected is None:
                continue
            candidates = [shape for shape in target_slide.shapes if shape.name == source_shape.name]
            actual_signatures = [native_shape_signature(shape) for shape in candidates]
            matched = any(actual == expected for actual in actual_signatures if actual is not None)
            record = {"source_shape_id": item["source_shape_id"], "source_shape_name": source_shape.name,
                      "kind": expected["kind"], "status": "verified" if matched else "mismatch"}
            checks.append(record)
            if not matched:
                failures.append(f"{slide_report['slide_id']}/{source_shape.name}: saved native {expected['kind']} differs from source")
        slide_report["post_save_native_verification"] = checks
    if failures:
        raise ValueError("Native migration verification failed: " + "; ".join(failures))


def verify_requested_visual(visual: dict[str, Any], source_slide: Any | None,
                            migration_report: dict[str, Any] | None, target_slide: Any,
                            slide_id: str, source_slide_number: int | None) -> dict[str, Any]:
    if source_slide is None or migration_report is None:
        raise ValueError(f"Slide {slide_id}: source_shape requires adapt_start_deck and its native migration ledger")
    reference = visual.get("source_shape")
    source_shape = next((shape for shape in source_slide.shapes
                         if str(shape.shape_id) == str(reference) or shape.name == str(reference)), None)
    if source_shape is None:
        raise ValueError(f"Slide {slide_id}: requested source_shape {reference!r} does not exist on source_slide")
    ledger = next((item for item in migration_report.get("objects", [])
                   if int(item["source_shape_id"]) == int(source_shape.shape_id)), None)
    if not ledger or not ledger.get("migrated"):
        reason = ledger.get("disposition", "absent from migration ledger") if ledger else "absent from migration ledger"
        raise ValueError(f"Slide {slide_id}: requested source_shape {source_shape.name} is not migrated: {reason}")
    expected = native_shape_signature(source_shape)
    if expected is None:
        raise ValueError(f"Slide {slide_id}: source_shape {source_shape.name} has no verifiable native picture/chart/table signature")
    candidates = [shape for shape in target_slide.shapes if shape.name == source_shape.name]
    matched = next((shape for shape in candidates if native_shape_signature(shape) == expected), None)
    if matched is None:
        raise ValueError(f"Slide {slide_id}: requested source_shape {source_shape.name} was not found with an identical native signature")
    return {"source_slide": source_slide_number,
            "source_shape_id": int(source_shape.shape_id), "source_shape_name": source_shape.name,
            "target_shape_name": matched.name, "native_kind": expected["kind"], "status": "verified_before_save"}


def build(args: argparse.Namespace) -> int:
    backend = getattr(args, "backend", "auto")
    if backend == "stdlib" or (backend == "auto" and not PYTHON_PPTX_AVAILABLE):
        from oxml_deck import build_deck
        report = build_deck(args.plan, args.template, args.mode, args.output, args.report, args.start_deck)
        report["backend_selection"] = {"requested": backend, "selected": "stdlib_ooxml",
                                       "python_pptx_import_error": PYTHON_PPTX_IMPORT_ERROR}
        dump(args.report, report)
        print(json.dumps({"status": "built", "backend": "stdlib_ooxml", "output": report["output"],
                          "sha256": report["output_sha256"], "slides": report["saved_slide_count"],
                          "fallbacks": len(report.get("fallbacks", [])), "report": str(Path(args.report).resolve())}, ensure_ascii=False, indent=2))
        return 0
    if not PYTHON_PPTX_AVAILABLE:
        raise RuntimeError("python-pptx was explicitly required but is unavailable; use --backend stdlib deliberately if its supported objects fit the validated plan")
    plan_path = Path(args.plan).resolve()
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    template_path = Path(args.template).resolve() if args.template else None
    start_path = Path(args.start_deck).resolve() if args.start_deck else None
    if not template_path and not start_path:
        raise ValueError("An actual template or starting deck is required; blank Presentation() is forbidden")
    mode = args.mode
    if mode == "adapt_start_deck" and not start_path:
        raise ValueError("adapt_start_deck requires --start-deck")
    base_path = template_path or start_path
    presentation = Presentation(str(base_path))
    source_presentation = Presentation(str(start_path)) if start_path else None
    template_size = (int(presentation.slide_width), int(presentation.slide_height))
    source_size = ((int(source_presentation.slide_width), int(source_presentation.slide_height))
                   if source_presentation else template_size)
    if plan.get("slide_size") == "source_start_deck" and source_presentation and not template_path:
        presentation.slide_width, presentation.slide_height = source_size
        template_size = source_size
    report: dict[str, Any] = {
        "schema_version": "academic-slide-evidence/build/v1", "created_at": now(), "case_id": plan.get("case_id", ""),
        "status": "built", "plan": str(plan_path), "plan_sha256": sha256(plan_path),
        "mode": mode, "template": str(template_path) if template_path else None,
        "template_sha256": sha256(template_path) if template_path else None,
        "starting_deck": str(start_path) if start_path else None,
        "starting_deck_sha256": sha256(start_path) if start_path else None,
        "slide_size_emu": template_size, "fallbacks": [], "layout_choices": [], "slides": [], "backend": "python-pptx",
        "backend_selection": {"requested": backend, "selected": "python-pptx"},
        "notes": ["Scientific claims are authored and source-checked separately; build success does not certify science or visual quality."],
    }
    report["presentation_reference_cleanup"] = remove_all_slides(presentation)
    part_cloner = CrossPackagePartCloner(presentation.part.package) if mode == "adapt_start_deck" else None
    for slide_index, slide_spec in enumerate(plan.get("slides", []), 1):
        slide_id = slide_spec.get("slide_id", f"S{slide_index:02d}")
        layout = select_layout(presentation, slide_spec, report)
        slide = presentation.slides.add_slide(layout)
        # Remove inherited prompt/sample text while retaining actual placeholder objects and relationships.
        slide_report: dict[str, Any] = {"slide_number": slide_index, "slide_id": slide_id,
                                        "layout_name": layout.name, "layout_partname": str(layout.part.partname),
                                        "master_partname": str(layout.slide_master.part.partname),
                                        "objects": [], "warnings": []}
        style = slide_spec.get("style", {})
        title_floor = float(style.get("title_floor_pt", 22))
        body_floor = float(style.get("body_floor_pt", 16))
        title_requested = float(style.get("title_pt", 30))
        body_requested = float(style.get("body_pt", 20))
        title_shape = find_placeholder(slide, "title")
        if title_shape is None:
            title_shape = add_text_fallback(slide, None, [slide_spec.get("title", "")], title_requested,
                                            report, slide_id, "title", floor_pt=title_floor)
        else:
            entries = [{"text": slide_spec.get("title", ""), "bold": style.get("title_bold")}]
            actual_title_size, shrunk = fitted_size(title_shape, entries, title_requested, title_floor)
            if shrunk:
                slide_report["warnings"].append(f"Title size adjusted to {actual_title_size:g}pt within declared floor")
            set_shape_text(title_shape, entries, actual_title_size)
        slide_report["objects"].append({"purpose": "title", "shape": title_shape.name,
                                        "placeholder": bool(title_shape.is_placeholder)})
        subtitle = slide_spec.get("subtitle")
        if subtitle:
            subtitle_shape = find_placeholder(slide, "subtitle")
            if subtitle_shape is None:
                slide_report["warnings"].append("No subtitle placeholder; subtitle omitted rather than crowding the title")
                report["fallbacks"].append({"slide_id": slide_id, "kind": "subtitle_placeholder_missing", "action": "subtitle disclosed as omitted"})
            else:
                set_shape_text(subtitle_shape, [str(subtitle)], float(style.get("subtitle_pt", 16)))
        shared_regions = shared_content_regions(slide, slide_spec, slide_id, report)
        body_entries = list(slide_spec.get("bullets", []))
        if body_entries:
            body_shape = find_placeholder(slide, slide_spec.get("body_placeholder", "body"))
            if body_shape is None:
                fallback_model = next((shape for shape in layout.shapes if getattr(shape, "has_text_frame", False)
                                       and (not shape.is_placeholder or is_type(shape, "BODY", "OBJECT"))), None)
                body_shape = add_text_fallback(slide, fallback_model, body_entries, body_requested, report, slide_id, "body", floor_pt=body_floor)
            else:
                actual_body_size, shrunk = fitted_size(body_shape, body_entries, body_requested, body_floor)
                if shrunk:
                    slide_report["warnings"].append(f"Body size adjusted to {actual_body_size:g}pt within declared floor")
                set_shape_text(body_shape, body_entries, actual_body_size)
            slide_report["objects"].append({"purpose": "body", "shape": body_shape.name, "placeholder": bool(body_shape.is_placeholder)})
        for selector, raw_entries in slide_spec.get("placeholder_text", {}).items():
            entries = raw_entries if isinstance(raw_entries, list) else [raw_entries]
            shape = find_placeholder(slide, selector)
            if shape is None:
                if slide_spec.get("allow_textbox_fallback", True):
                    shape = add_text_fallback(slide, None, entries, body_requested, report, slide_id, f"placeholder_text:{selector}", floor_pt=body_floor)
                else:
                    raise ValueError(f"Required placeholder {selector} absent on slide {slide_id}")
            else:
                actual_size, shrunk = fitted_size(shape, entries, body_requested, body_floor)
                set_shape_text(shape, entries, actual_size)
            slide_report["objects"].append({"purpose": f"placeholder_text:{selector}", "shape": shape.name,
                                            "placeholder": bool(shape.is_placeholder)})
        source_slide = None
        source_index = None
        migration_report = None
        original_notes = ""
        if mode == "adapt_start_deck":
            source_index = int(slide_spec.get("source_slide", slide_index))
            if source_index < 1 or source_index > len(source_presentation.slides):
                raise ValueError(f"source_slide {source_index} outside starting deck on {slide_id}")
            source_slide = source_presentation.slides[source_index - 1]
            original_notes = source_notes(source_slide)
            migration = slide_spec.get("migration", {})
            migration_report = migrate_native_shapes(source_slide, slide, source_size, template_size, migration, part_cloner)
            slide_report["migration"] = migration_report
        for visual_index, visual in enumerate(slide_spec.get("visuals", [])):
            if visual.get("source_shape") is not None:
                verification = verify_requested_visual(visual, source_slide, migration_report, slide, slide_id, source_index)
                slide_report["objects"].append({"purpose": f"visual[{visual_index}]", **verification})
                if visual.get("caption"):
                    caption_shape = find_placeholder(slide, visual.get("caption_placeholder")) if visual.get("caption_placeholder") else None
                    if caption_shape is None:
                        raise ValueError(f"Source-shape caption on {slide_id} requires an actual caption_placeholder; native source geometry is not silently discarded")
                    set_shape_text(caption_shape, [str(visual["caption"])], float(style.get("caption_pt", 12)))
                    slide_report["objects"].append({"purpose": f"visual[{visual_index}]_caption", "shape": caption_shape.name,
                                                    "placeholder": True, "text": str(visual["caption"])})
                continue
            image_path = Path(visual.get("path", ""))
            if not image_path.is_absolute():
                image_path = (plan_path.parent / image_path).resolve()
            if not image_path.exists():
                raise ValueError(f"Visual source file missing on {slide_id}: {image_path}")
            placeholder = None
            if all(key in visual for key in ("left", "top", "width", "height")):
                box = geometry_box(visual["left"], visual["top"], visual["width"], visual["height"])
                report["fallbacks"].append({"slide_id": slide_id, "kind": "ordinary_picture_with_explicit_geometry",
                                            "disclosure": "Picture coordinates are explicit and aspect-locked; the source figure is not rasterized into an image of the whole slide"})
            else:
                placeholder = find_placeholder(slide, visual.get("placeholder", "picture"), int(visual.get("occurrence", 0)))
                box = shared_regions.get(("visual", visual_index))
                if box is None:
                    box = placeholder if placeholder is not None else find_placeholder(slide, visual.get("geometry_from", "body"))
            if box is None:
                raise ValueError(f"No picture placeholder, shared region or explicit geometry for visual on {slide_id}")
            box, caption_shape, caption_record = attach_caption(
                slide, visual, box, slide_spec, f"visual[{visual_index}]")
            if caption_record is not None:
                slide_report["objects"].append(caption_record)
            picture, geometry_record = insert_picture_contain(slide, placeholder, image_path, box, visual.get("fit", "contain"))
            slide_report["objects"].append({"purpose": f"visual[{visual_index}]", "shape": picture.name,
                                            "source": str(image_path), "source_sha256": sha256(image_path), **geometry_record})
            if caption_record is not None and caption_shape is not None:
                slide_report["objects"][-2]["placeholder"] = bool(caption_shape.is_placeholder)
        for kind, collection, creator in (("table", slide_spec.get("tables", []), "table"), ("chart", slide_spec.get("charts", []), "chart")):
            for object_index, object_spec in enumerate(collection):
                placeholder = find_placeholder(slide, object_spec.get("placeholder", "body"))
                if all(key in object_spec for key in ("left", "top", "width", "height")):
                    box = geometry_box(object_spec["left"], object_spec["top"], object_spec["width"], object_spec["height"])
                else:
                    box = shared_regions.get((kind, object_index)) or placeholder
                if box is None:
                    raise ValueError(f"No declared placeholder, shared region or explicit geometry for native {kind} on {slide_id}")
                box, caption_shape, caption_record = attach_caption(
                    slide, object_spec, box, slide_spec, f"{kind}[{object_index}]")
                if creator == "table":
                    shape = add_native_table(slide, object_spec, box, float(style.get("table_pt", 14)))
                else:
                    shape = add_native_chart(slide, object_spec, box)
                slide_report["objects"].append({"purpose": f"{kind}[{object_index}]", "shape": shape.name,
                                                "editable_native_object": True, "placeholder_geometry_only": True})
                if caption_record is not None:
                    slide_report["objects"].append(caption_record)
                    slide_report["objects"][-1]["placeholder"] = bool(caption_shape.is_placeholder)
        footer_shape = find_placeholder(slide, "footer")
        if footer_shape is not None and slide_spec.get("show_sources", True):
            set_shape_text(footer_shape, [citation_text(slide_spec)], float(style.get("footer_pt", 9)))
        if slide_spec.get("slide_number") is not None:
            number_shape = find_placeholder(slide, "slide_number")
            if number_shape is not None:
                set_shape_text(number_shape, [str(slide_spec["slide_number"])], float(style.get("footer_pt", 9)))
        slide.notes_slide.notes_text_frame.text = notes_text(slide_spec, original_notes)
        # Remove residual empty content placeholders only when they contain template prompt text and were not used.
        used_shape_ids = {item.get("shape") for item in slide_report["objects"]}
        for placeholder in list(slide.placeholders):
            if placeholder.name in used_shape_ids or is_type(placeholder, "TITLE", "SUBTITLE", "FOOTER", "SLIDE_NUMBER"):
                continue
            if getattr(placeholder, "has_text_frame", False) and norm_placeholder_prompt(placeholder.text):
                # Empty placeholders do not render; preserve the placeholder chain rather than deleting them.
                placeholder.text_frame.clear()
        slide_report["notes_characters"] = len(slide.notes_slide.notes_text_frame.text)
        report["slides"].append(slide_report)
    if not presentation.slides:
        raise ValueError("Plan produced zero slides")
    if part_cloner is not None:
        part_cloner.assert_unique()
        report["cross_package_renamed_parts"] = dict(part_cloner.renames)
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.stem + f".building-{os.getpid()}" + output.suffix)
    presentation.save(str(temporary))
    assert_unique_zip_members(temporary)
    # A round-trip is required before replacing the last valid deliverable.
    reopened = Presentation(str(temporary))
    if len(reopened.slides) != len(plan.get("slides", [])):
        temporary.unlink(missing_ok=True)
        raise ValueError("Saved PPTX slide count changed during round-trip")
    for index, slide in enumerate(reopened.slides, 1):
        if not slide.has_notes_slide or not text(slide.notes_slide.notes_text_frame.text):
            temporary.unlink(missing_ok=True)
            raise ValueError(f"Saved PPTX lost speaker notes on slide {index}")
    if mode == "adapt_start_deck":
        try:
            verify_saved_migrations(plan, source_presentation, reopened, report)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
    os.replace(temporary, output)
    report["output"] = str(output)
    report["output_sha256"] = sha256(output)
    report["completed_at"] = now()
    report["saved_slide_count"] = len(reopened.slides)
    report["saved_layout_chain"] = [{"slide": index, "layout": slide.slide_layout.name,
                                    "layout_part": str(slide.slide_layout.part.partname),
                                    "master_part": str(slide.slide_layout.slide_master.part.partname),
                                    "native_tables": sum(getattr(shape, "has_table", False) for shape in slide.shapes),
                                    "native_charts": sum(getattr(shape, "has_chart", False) for shape in slide.shapes)}
                                   for index, slide in enumerate(reopened.slides, 1)]
    dump(args.report, report)
    print(json.dumps({"status": "built", "output": str(output), "sha256": report["output_sha256"],
                      "slides": len(reopened.slides), "fallbacks": len(report["fallbacks"]), "report": str(Path(args.report).resolve())}, ensure_ascii=False, indent=2))
    return 0


def norm_placeholder_prompt(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument("--plan", required=True)
    root.add_argument("--template")
    root.add_argument("--start-deck")
    root.add_argument("--mode", choices=("from_template", "adapt_start_deck"), default="from_template")
    root.add_argument("--output", required=True)
    root.add_argument("--report", required=True)
    root.add_argument("--backend", choices=("auto", "python-pptx", "stdlib"), default="auto",
                      help="Prefer the existing engine in auto; stdlib has no third-party imports but currently preserves rather than creates new charts")
    return root


def main() -> int:
    args = None
    try:
        args = parser().parse_args()
        return build(args)
    except Exception as exc:
        failure = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}
        if args is not None and getattr(args, "report", None):
            try:
                dump(args.report, failure)
            except Exception as report_error:
                failure["report_error"] = str(report_error)
        print(json.dumps(failure, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
