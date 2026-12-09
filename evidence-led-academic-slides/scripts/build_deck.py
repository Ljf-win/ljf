#!/usr/bin/env python3
"""Assemble an editable, template-based academic deck from a sourced outline."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE, PP_PLACEHOLDER
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

EMU_PER_INCH = 914400
CHART_TYPES = {
    "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
    "bar": XL_CHART_TYPE.BAR_CLUSTERED,
    "line": XL_CHART_TYPE.LINE_MARKERS,
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def emu_bounds(bounds: list[float] | tuple[float, float, float, float]) -> tuple[int, int, int, int]:
    if len(bounds) != 4 or any(float(value) < 0 for value in bounds) or float(bounds[2]) <= 0 or float(bounds[3]) <= 0:
        raise ValueError(f"Invalid [x,y,width,height] bounds in inches: {bounds}")
    return tuple(int(round(float(value) * EMU_PER_INCH)) for value in bounds)  # type: ignore[return-value]


def set_bullet(paragraph: Any) -> None:
    props = paragraph._p.get_or_add_pPr()
    for child in list(props):
        if child.tag.endswith("buNone") or child.tag.endswith("buChar") or child.tag.endswith("buAutoNum"):
            props.remove(child)
    bullet = OxmlElement("a:buChar")
    bullet.set("char", "•")
    props.append(bullet)


def format_run(run: Any, size: float, bold: bool = False, color: RGBColor | None = None) -> None:
    run.font.size = Pt(size)
    run.font.bold = bold
    if color is not None:
        run.font.color.rgb = color


def add_textbox(slide: Any, text: str, bounds: tuple[int, int, int, int],
                font_size: float = 20, bold: bool = False,
                color: RGBColor | None = None, name: str = "EditableText") -> Any:
    shape = slide.shapes.add_textbox(*bounds)
    shape.name = name
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.auto_size = MSO_AUTO_SIZE.NONE
    frame.margin_left = frame.margin_right = Inches(0.04)
    frame.margin_top = frame.margin_bottom = Inches(0.02)
    paragraph = frame.paragraphs[0]
    paragraph.text = text
    paragraph.alignment = PP_ALIGN.LEFT
    for run in paragraph.runs:
        format_run(run, font_size, bold, color)
    return shape


def add_bullet_box(slide: Any, bullets: list[str], bounds: tuple[int, int, int, int],
                   font_size: float = 20) -> Any:
    shape = add_textbox(slide, "", bounds, font_size, name="EditableBullets")
    frame = shape.text_frame
    frame.clear()
    for index, value in enumerate(bullets):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.text = value
        paragraph.space_after = Pt(max(6, font_size * 0.45))
        paragraph.line_spacing = 1.08
        set_bullet(paragraph)
        for run in paragraph.runs:
            format_run(run, font_size)
    return shape


def find_shape(slide: Any, reference: Any) -> Any | None:
    if reference is None:
        return None
    if isinstance(reference, int) or (isinstance(reference, str) and reference.isdigit()):
        index = int(reference)
        return next((shape for shape in slide.shapes if shape.is_placeholder and
                     shape.placeholder_format.idx == index), None)
    if reference == "title":
        return slide.shapes.title
    matches = [shape for shape in slide.shapes if shape.name == reference]
    if len(matches) > 1:
        raise ValueError(f"Shape name is ambiguous: {reference}")
    return matches[0] if matches else None


def choose_layout(prs: Any, record: dict[str, Any]) -> Any:
    if record.get("layout_index") is not None:
        index = int(record["layout_index"])
        if index < 0 or index >= len(prs.slide_layouts):
            raise ValueError(f"Slide {record.get('slide')}: layout index {index} out of range")
        return prs.slide_layouts[index]
    if record.get("layout_name"):
        name = str(record["layout_name"])
        matches = [layout for layout in prs.slide_layouts if layout.name == name]
        if len(matches) != 1:
            raise ValueError(f"Slide {record.get('slide')}: expected one layout named {name!r}, got {len(matches)}")
        return matches[0]
    # Prefer an existing title-and-content layout, otherwise the first non-blank layout.
    for layout in prs.slide_layouts:
        if "content" in layout.name.lower() or "object" in layout.name.lower():
            return layout
    return prs.slide_layouts[min(1, len(prs.slide_layouts) - 1)]


def body_placeholder(slide: Any, record: dict[str, Any]) -> Any | None:
    selected = find_shape(slide, record.get("body_placeholder_idx"))
    if selected is not None:
        return selected
    for shape in slide.placeholders:
        try:
            kind = shape.placeholder_format.type
        except ValueError:
            continue
        if kind not in {PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE,
                        PP_PLACEHOLDER.SUBTITLE, PP_PLACEHOLDER.PICTURE} and shape.has_text_frame:
            return shape
    return None


def fill_placeholder(shape: Any, title: str | None = None,
                     bullets: list[str] | None = None) -> None:
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.auto_size = MSO_AUTO_SIZE.NONE
    values = bullets if bullets is not None else [title or ""]
    for index, value in enumerate(values):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.text = value
        if bullets is not None:
            paragraph.level = 0
            paragraph.space_after = Pt(8)


def default_regions(prs: Any, slide: Any, has_visual: bool,
                    body: Any | None, record: dict[str, Any]) -> dict[str, tuple[int, int, int, int]]:
    width, height = prs.slide_width, prs.slide_height
    margin = int(width * 0.045)
    title_shape = slide.shapes.title
    if title_shape is not None:
        top = title_shape.top + title_shape.height + int(height * 0.025)
    else:
        top = int(height * 0.19)
    bottom = int(height * 0.90)
    available = max(1, bottom - top)
    if has_visual:
        left = (margin, top, int(width * 0.44) - margin, available)
        right = (int(width * 0.50), top, width - int(width * 0.50) - margin, available)
    else:
        left = (margin, top, width - 2 * margin, available)
        right = (margin, top, width - 2 * margin, available)
    if body is not None:
        if has_visual and record.get("body_bounds") is None:
            body.left, body.top, body.width, body.height = left
        left = (body.left, body.top, body.width, body.height)
    if record.get("body_bounds") is not None:
        left = emu_bounds(record["body_bounds"])
    return {"body": left, "visual": right}


def resolve_visual_path(path_value: str, outline_dir: Path) -> Path:
    path = Path(path_value)
    if not path.is_absolute():
        path = outline_dir / path
    path = path.resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Visual file does not exist: {path}")
    return path


def contain_box(image_path: Path, bounds: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    left, top, width, height = bounds
    with Image.open(image_path) as image:
        pixel_width, pixel_height = image.size
    scale = min(width / pixel_width, height / pixel_height)
    new_width, new_height = int(pixel_width * scale), int(pixel_height * scale)
    return left + (width - new_width) // 2, top + (height - new_height) // 2, new_width, new_height


def add_image_visual(slide: Any, visual: dict[str, Any], bounds: tuple[int, int, int, int],
                     outline_dir: Path, crop: bool = False) -> Any:
    image_path = resolve_visual_path(visual["path"], outline_dir)
    if crop:
        left, top, width, height = bounds
        picture = slide.shapes.add_picture(str(image_path), left, top, width, height)
    else:
        picture = slide.shapes.add_picture(str(image_path), *contain_box(image_path, bounds))
    picture.name = visual.get("name", "SourceFigure")
    return picture


def set_cell(cell: Any, text: str, font_size: float, bold: bool = False) -> None:
    cell.text = str(text)
    cell.margin_left = cell.margin_right = Inches(0.06)
    cell.margin_top = cell.margin_bottom = Inches(0.035)
    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
    for paragraph in cell.text_frame.paragraphs:
        for run in paragraph.runs:
            format_run(run, font_size, bold)


def add_table_visual(slide: Any, visual: dict[str, Any], bounds: tuple[int, int, int, int]) -> Any:
    columns = visual.get("columns", [])
    rows = visual.get("rows", [])
    if not columns or not rows or any(len(row) != len(columns) for row in rows):
        raise ValueError("Table requires columns and rows with matching widths")
    shape = slide.shapes.add_table(len(rows) + 1, len(columns), *bounds)
    shape.name = "EvidenceTable"
    for column, value in enumerate(columns):
        set_cell(shape.table.cell(0, column), str(value), 13, True)
    for row_index, row in enumerate(rows, 1):
        for column, value in enumerate(row):
            set_cell(shape.table.cell(row_index, column), str(value), 12)
    return shape


def add_chart_visual(slide: Any, visual: dict[str, Any], bounds: tuple[int, int, int, int]) -> Any:
    kind = visual.get("chart_type", "column")
    if kind not in CHART_TYPES:
        raise ValueError(f"Unsupported chart type {kind!r}; use column, bar or line with valid category semantics")
    categories = visual.get("categories", [])
    series = visual.get("series", [])
    if not categories or not series:
        raise ValueError("Chart requires categories and series")
    chart_data = CategoryChartData()
    chart_data.categories = categories
    for item in series:
        values = item.get("values", [])
        if len(values) != len(categories):
            raise ValueError("Chart series length must match categories")
        numeric = []
        for value in values:
            if isinstance(value, bool) or value is None:
                raise ValueError(f"Invalid chart number: {value!r}")
            numeric.append(float(value))
        chart_data.add_series(item["name"], numeric)
    shape = slide.shapes.add_chart(CHART_TYPES[kind], *bounds, chart_data)
    shape.name = "EvidenceChart"
    chart = shape.chart
    chart.has_legend = len(series) > 1 or bool(visual.get("show_legend"))
    if chart.has_legend:
        chart.legend.position = XL_LEGEND_POSITION.BOTTOM
        chart.legend.include_in_layout = False
    chart.font.size = Pt(11)
    chart.value_axis.has_major_gridlines = True
    if visual.get("y_axis_title"):
        chart.value_axis.has_title = True
        chart.value_axis.axis_title.text_frame.text = visual["y_axis_title"]
    if visual.get("x_axis_title"):
        chart.category_axis.has_title = True
        chart.category_axis.axis_title.text_frame.text = visual["x_axis_title"]
    return shape


def add_diagram_visual(slide: Any, visual: dict[str, Any], bounds: tuple[int, int, int, int]) -> list[Any]:
    items = visual.get("items", [])
    if not items:
        raise ValueError("Diagram requires items")
    left, top, width, height = bounds
    gap = int(width * 0.025)
    item_width = int((width - gap * (len(items) - 1)) / len(items))
    item_height = min(height, int(height * 0.52))
    shapes = []
    for index, item in enumerate(items):
        item_left = left + index * (item_width + gap)
        shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, item_left,
                                       top + (height - item_height) // 2, item_width, item_height)
        shape.name = f"ConceptStep{index + 1}"
        shape.text = str(item)
        shape.text_frame.word_wrap = True
        shape.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
        for paragraph in shape.text_frame.paragraphs:
            paragraph.alignment = PP_ALIGN.CENTER
            for run in paragraph.runs:
                format_run(run, 14, True)
        shapes.append(shape)
    return shapes


def notes_text(record: dict[str, Any]) -> str:
    evidence = []
    for index, item in enumerate(record.get("evidence", []), 1):
        evidence.append(f"E{index} | {item.get('source_id')} | {item.get('locator')}\n{item.get('excerpt')}")
    uncertainty = record.get("uncertainty") or []
    sections = [record.get("notes", ""),
                f"ROLE: {record.get('role')}\nCLAIM: {record.get('claim')}",
                "EVIDENCE:\n" + "\n\n".join(evidence)]
    if uncertainty:
        sections.append("UNCERTAINTY / LIMITS:\n" + "\n".join(f"- {value}" for value in uncertainty))
    return "\n\n".join(section for section in sections if section.strip())


def source_footer(record: dict[str, Any]) -> str:
    values = []
    seen = set()
    for item in record.get("evidence", []):
        text = f"{item.get('source_id', '?')} | {item.get('locator', '?')}"
        if text not in seen:
            values.append(text)
            seen.add(text)
    return "Sources: " + "; ".join(values)


def remove_all_slides(prs: Any) -> None:
    slide_ids = list(prs.slides._sldIdLst)
    for slide_id in slide_ids:
        prs.part.drop_rel(slide_id.rId)
        prs.slides._sldIdLst.remove(slide_id)


def append_change(path: Path, record: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outline", type=Path, required=True)
    parser.add_argument("--template", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--allow-default-template", action="store_true",
                        help="For local examples only; never use to replace a required formal template")
    args = parser.parse_args()
    outline_path = args.outline.resolve()
    out = args.out.resolve()
    report_path = args.report.resolve()
    try:
        data = json.loads(outline_path.read_text(encoding="utf-8"))
        slides = data.get("slides", [])
        constraints = data.get("constraints", {})
        expected = constraints.get("total_slides")
        if not slides:
            raise ValueError("Outline has no slides")
        if expected is not None and len(slides) != int(expected):
            raise ValueError(f"Outline has {len(slides)} slides but total_slides={expected}")
        numbers = [record.get("slide") for record in slides]
        if numbers != list(range(1, len(slides) + 1)):
            raise ValueError(f"Slide numbers must be contiguous and one-based: {numbers}")
        if args.template is not None:
            template = args.template.resolve()
            if not template.is_file():
                raise FileNotFoundError(f"Required template missing: {template}")
            prs = Presentation(str(template))
        elif args.allow_default_template:
            prs = Presentation()
        else:
            raise ValueError("A real --template is required unless --allow-default-template is explicit for a local example")
        remove_all_slides(prs)
        warnings: list[str] = []
        assembly: list[dict[str, Any]] = []
        for record in slides:
            for field in ("role", "title", "claim", "notes", "time_seconds"):
                if record.get(field) in (None, ""):
                    raise ValueError(f"Slide {record.get('slide')} missing {field}")
            if not record.get("evidence"):
                raise ValueError(f"Slide {record.get('slide')} has no evidence")
            slide = prs.slides.add_slide(choose_layout(prs, record))
            title_shape = find_shape(slide, record.get("title_placeholder_idx")) or slide.shapes.title
            if title_shape is not None and title_shape.has_text_frame:
                fill_placeholder(title_shape, title=record["title"])
            else:
                title_bounds = (int(prs.slide_width * 0.045), int(prs.slide_height * 0.045),
                                int(prs.slide_width * 0.91), int(prs.slide_height * 0.12))
                add_textbox(slide, record["title"], title_bounds, 28, True, name="EditableTitle")
            body = body_placeholder(slide, record)
            visual = record.get("visual")
            regions = default_regions(prs, slide, bool(visual), body, record)
            bullets = record.get("bullets", [])
            if body is not None:
                fill_placeholder(body, bullets=bullets)
            elif bullets:
                add_bullet_box(slide, bullets, regions["body"], float(record.get("font_size", 20)))
            visual_shapes: list[str] = []
            if visual:
                placeholder = find_shape(slide, visual.get("placeholder_idx", record.get("visual_placeholder_idx")))
                if placeholder is not None:
                    visual_bounds = (placeholder.left, placeholder.top, placeholder.width, placeholder.height)
                else:
                    visual_bounds = regions["visual"]
                if visual.get("bounds") is not None:
                    visual_bounds = emu_bounds(visual["bounds"])
                caption = visual.get("caption")
                if caption:
                    visual_height = max(1, visual_bounds[3] - int(prs.slide_height * 0.07))
                    caption_bounds = (visual_bounds[0], visual_bounds[1] + visual_height + int(prs.slide_height * 0.01),
                                      visual_bounds[2], max(1, visual_bounds[3] - visual_height))
                    visual_bounds = (visual_bounds[0], visual_bounds[1], visual_bounds[2], visual_height)
                kind = visual.get("kind")
                if kind == "image":
                    shape = add_image_visual(slide, visual, visual_bounds, outline_path.parent,
                                             bool(visual.get("crop", False)))
                    visual_shapes.append(shape.name)
                elif kind == "table":
                    visual_shapes.append(add_table_visual(slide, visual, visual_bounds).name)
                elif kind == "chart":
                    visual_shapes.append(add_chart_visual(slide, visual, visual_bounds).name)
                elif kind == "diagram":
                    visual_shapes.extend(shape.name for shape in add_diagram_visual(slide, visual, visual_bounds))
                else:
                    raise ValueError(f"Slide {record['slide']}: unsupported visual kind {kind!r}")
                if caption:
                    add_textbox(slide, caption, caption_bounds, 10, name="EvidenceCaption")
            notes = notes_text(record)
            slide.notes_slide.notes_text_frame.text = notes
            footer_bounds = (int(prs.slide_width * 0.045), int(prs.slide_height * 0.935),
                             int(prs.slide_width * 0.91), int(prs.slide_height * 0.04))
            add_textbox(slide, source_footer(record), footer_bounds, 8.5, name="EvidenceSources")
            assembly.append({"slide": record["slide"], "layout": slide.slide_layout.name,
                             "title": record["title"], "visual_shapes": visual_shapes,
                             "notes_characters": len(notes)})
        total_time = sum(float(record["time_seconds"]) for record in slides)
        if constraints.get("duration_seconds") is not None and total_time != float(constraints["duration_seconds"]):
            raise ValueError(f"Slide timing sums to {total_time}, expected {constraints['duration_seconds']}")
        out.parent.mkdir(parents=True, exist_ok=True)
        backup: Path | None = None
        if out.exists():
            versions = report_path.parent / "versions"
            versions.mkdir(parents=True, exist_ok=True)
            backup = versions / f"{out.stem}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}{out.suffix}"
            shutil.copy2(out, backup)
        temporary = out.with_suffix(out.suffix + ".tmp")
        prs.save(str(temporary))
        temporary.replace(out)
        final_map = deepcopy(data)
        final_map["delivery_deck"] = str(out)
        final_map["delivery_deck_sha256"] = sha256(out)
        content_map_path = out.parent / "content-map.json"
        write_json(content_map_path, final_map)
        notes_md = ["# Speaker notes", ""]
        for record in slides:
            notes_md.extend([f"## Slide {record['slide']}: {record['title']}", "", notes_text(record), ""])
        (out.parent / "speaker-notes.md").write_text("\n".join(notes_md), encoding="utf-8")
        timing = {"case_id": data.get("case_id"), "constraints": constraints,
                  "total_seconds": total_time, "slides": [{"slide": r["slide"], "seconds": r["time_seconds"]}
                                                            for r in slides]}
        write_json(out.parent / "timing-plan.json", timing)
        sources = []
        for source in data.get("sources", []):
            record = dict(source)
            source_path = Path(source["path"])
            if not source_path.is_absolute():
                source_path = outline_path.parent / source_path
            if source_path.is_file():
                record["path"] = str(source_path.resolve())
                record["sha256"] = sha256(source_path)
            else:
                warnings.append(f"Source listed but not found for hashing: {source_path}")
                record["sha256"] = None
            sources.append(record)
        write_json(out.parent / "sources.json", {"sources": sources})
        change = {"timestamp": now(), "revision": "assembly", "reason": "Assemble editable delivery from sourced outline",
                  "slides": [r["slide"] for r in slides], "output": str(out),
                  "output_sha256": sha256(out), "content_map": str(content_map_path),
                  "rollback": str(backup) if backup else None}
        append_change(out.parent / "change-records.jsonl", change)
        report = {"status": "assembled", "deck": str(out), "sha256": sha256(out),
                  "slide_count": len(prs.slides), "total_seconds": total_time,
                  "slides": assembly, "warnings": warnings, "created_at": now(),
                  "content_map": str(content_map_path)}
        write_json(report_path, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        error = {"status": "failed", "error": f"{type(exc).__name__}: {exc}", "created_at": now()}
        write_json(report_path, error)
        print(json.dumps(error, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
