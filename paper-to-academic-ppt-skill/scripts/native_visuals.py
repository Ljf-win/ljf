#!/usr/bin/env python3
"""Native PowerPoint tables/charts from explicit, evidence-bound source values.

Adapted from the user's public academic-slide-evidence resource (MIT license,
public commit 4eca3f05346edf03900e5145be29a6649207ac86). The caller must bind
source_id to same-slide evidence; this module never infers or digitizes values.
"""
from __future__ import annotations

import math
from typing import Any

from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.util import Pt


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def validate_native_visual(spec: dict[str, Any]) -> list[str]:
    """Return structural errors without making scientific judgments."""
    kind = spec.get("kind")
    errors = []
    if "font_size" in spec and (not _number(spec["font_size"]) or not 12 <= spec["font_size"] <= 20):
        errors.append("native visual font_size must be a finite number between 12 and 20 pt")
    if not spec.get("source_id"):
        errors.append("native visual requires source_id bound to same-slide evidence")
    if kind == "native_table":
        columns = spec.get("columns")
        rows = spec.get("rows")
        if not isinstance(columns, list) or not columns or not all(isinstance(v, str) and v.strip() for v in columns):
            errors.append("native_table requires nonempty string columns")
        if not isinstance(rows, list) or not rows:
            errors.append("native_table requires at least one data row")
        elif isinstance(columns, list):
            for index, row in enumerate(rows):
                if not isinstance(row, list) or len(row) != len(columns):
                    errors.append(f"native_table row {index} must have exactly {len(columns)} cells")
                elif not all(isinstance(v, str) or _number(v) for v in row):
                    errors.append(f"native_table row {index} contains a non-scalar or non-finite cell")
    elif kind == "native_chart":
        categories = spec.get("categories")
        series = spec.get("series")
        if not isinstance(categories, list) or not categories or not all(isinstance(v, str) and v.strip() for v in categories):
            errors.append("native_chart requires nonempty string categories")
        if not isinstance(series, list) or not series:
            errors.append("native_chart requires at least one series")
        elif isinstance(categories, list):
            for item in series:
                values = item.get("values") if isinstance(item, dict) else None
                if not isinstance(values, list) or len(values) != len(categories) or not all(_number(v) for v in values):
                    errors.append("each native_chart series needs one finite numeric value per category")
        if spec.get("chart_type", "column") not in {"column", "bar", "line", "area", "pie"}:
            errors.append("native_chart chart_type must be column, bar, line, area, or pie; categorical data are not an XY scatter")
    else:
        errors.append(f"unsupported native visual kind: {kind}")
    return errors


def native_value_audit_text(spec: dict[str, Any]) -> str:
    """Expose exact displayed/stored values to the existing numeric source audit."""
    if spec.get("kind") == "native_table":
        cells = list(spec.get("columns") or [])
        for row in spec.get("rows") or []:
            cells.extend(row)
        return " | ".join(str(v) for v in cells)
    parts = list(spec.get("categories") or [])
    for item in spec.get("series") or []:
        parts.append(str(item.get("name", "Series")))
        parts.extend(format(v, ".15g") for v in item.get("values") or [])
    for key in ("chart_title", "value_axis_title", "category_axis_title"):
        if spec.get(key):
            parts.append(str(spec[key]))
    return " | ".join(parts)


def _axis_title(chart: Any, axis_name: str, title: str) -> None:
    try:
        axis = getattr(chart, axis_name)
        axis.has_title = True
        axis.axis_title.text_frame.text = title
        for paragraph in axis.axis_title.text_frame.paragraphs:
            for run in paragraph.runs:
                run.font.size = Pt(12)
    except (AttributeError, ValueError):
        # Pie charts and some renderers do not expose both axes.
        return


def add_native_visual(slide: Any, spec: dict[str, Any], box: tuple[int, int, int, int]) -> dict[str, Any]:
    errors = validate_native_visual(spec)
    if errors:
        raise ValueError("; ".join(errors))
    left, top, width, height = (int(v) for v in box)
    if min(width, height) <= 0:
        raise ValueError("native visual box must have positive geometry")
    if spec["kind"] == "native_table":
        columns = spec["columns"]
        rows = spec["rows"]
        frame = slide.shapes.add_table(len(rows) + 1, len(columns), left, top, width, height)
        frame.name = "Evidence_Native_Table"
        table = frame.table
        font_size = min(20.0, max(12.0, float(spec.get("font_size", 14))))
        for col_index, value in enumerate(columns):
            table.cell(0, col_index).text = value
        for row_index, row in enumerate(rows, 1):
            for col_index, value in enumerate(row):
                table.cell(row_index, col_index).text = str(value)
        for row_index, row in enumerate(table.rows):
            for cell in row.cells:
                cell.margin_left = cell.margin_right = 50000
                cell.margin_top = cell.margin_bottom = 35000
                cell.text_frame.word_wrap = True
                for paragraph in cell.text_frame.paragraphs:
                    for run in paragraph.runs:
                        run.font.size = Pt(font_size)
                        if row_index == 0:
                            run.font.bold = True
        data = {"columns": columns, "rows": rows}
    else:
        categories = spec["categories"]
        series = spec["series"]
        data = CategoryChartData()
        data.categories = categories
        for item in series:
            data.add_series(str(item.get("name", "Series")), item["values"])
        chart_type = {
            "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
            "bar": XL_CHART_TYPE.BAR_CLUSTERED,
            "line": XL_CHART_TYPE.LINE_MARKERS,
            "area": XL_CHART_TYPE.AREA,
            "pie": XL_CHART_TYPE.PIE,
        }[spec.get("chart_type", "column")]
        frame = slide.shapes.add_chart(chart_type, left, top, width, height, data)
        frame.name = "Evidence_Native_Chart"
        chart = frame.chart
        chart.has_title = bool(spec.get("chart_title"))
        if chart.has_title:
            chart.chart_title.text_frame.text = str(spec["chart_title"])
        chart.has_legend = bool(spec.get("legend", len(series) > 1))
        if chart.has_legend:
            chart.legend.position = XL_LEGEND_POSITION.BOTTOM
            chart.legend.include_in_layout = False
            chart.legend.font.size = Pt(11)
        if spec.get("value_axis_title"):
            _axis_title(chart, "value_axis", str(spec["value_axis_title"]))
        if spec.get("category_axis_title"):
            _axis_title(chart, "category_axis", str(spec["category_axis_title"]))
        try:
            chart.value_axis.tick_labels.font.size = Pt(11)
            chart.category_axis.tick_labels.font.size = Pt(11)
        except (AttributeError, ValueError):
            pass
        data = {"categories": categories, "series": series, "chart_type": spec.get("chart_type", "column")}
    return {
        "kind": spec["kind"], "shape_name": frame.name, "native": True,
        "box": [left, top, width, height], "data": data,
        "role": spec.get("role"), "source_id": spec.get("source_id"),
        "caption": spec.get("caption", ""),
    }
