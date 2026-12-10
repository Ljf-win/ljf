#!/usr/bin/env python3
"""Deterministic geometry for a graphical abstract plan.

Fills missing panel/entity/chart/text geometry and relation waypoints, and
reads chart values directly from real CSV files when a series names a column.
Explicit coordinates in the input plan are preserved unchanged.

Usage: python3 layout.py PLAN --out FILLED.json
Exit codes: 0 ok; 2 input/layout error.
"""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
import sys
from decimal import Decimal
from pathlib import Path

PANEL_STAGES = ("question", "method", "results", "conclusion")
MARGIN_X, TITLE_Y, PANEL_Y, PANEL_BOTTOM = 30.0, 46.0, 120.0, 60.0
PANEL_GAP, ENTITY_GAP, ENTITY_H, ENTITY_TOP, ENTITY_BOTTOM = 20.0, 22.0, 86.0, 56.0, 46.0


class LayoutError(ValueError):
    pass


def num(v):
    return float(v)


def load_plan(path):
    try:
        raw = Path(path).read_bytes()
        plan = json.loads(raw.decode("utf-8-sig"), parse_float=Decimal)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise LayoutError(f"cannot read plan: {exc}")
    if not isinstance(plan, dict) or not isinstance(plan.get("meta"), dict):
        raise LayoutError("plan must contain a meta object")
    return plan, raw


def fill_csv_values(chart, bases):
    """Fill series values (and x when missing) from the real CSV file."""
    if not all(chart.get(k) for k in ("csv", "x_column")) or not chart.get("series"):
        return False
    csv_path = Path(chart["csv"])
    candidates = [csv_path] if csv_path.is_absolute() else [Path(base) / csv_path for base in bases]
    actual = next((p for p in candidates if p.is_file()), None)
    if actual is None:
        raise LayoutError(f"chart {chart.get('id')}: csv not found: {chart['csv']}")
    rows = list(csv.DictReader(actual.read_text(encoding="utf-8-sig").splitlines()))
    if not rows:
        raise LayoutError(f"chart {chart.get('id')}: csv is empty")
    x_column = chart["x_column"]
    if x_column not in rows[0]:
        raise LayoutError(f"chart {chart.get('id')}: x_column {x_column!r} not in CSV columns {sorted(rows[0])}")
    x_actual = [row[x_column] for row in rows]
    x_declared = chart.get("x")
    if x_declared:
        if [str(v) for v in x_declared] != x_actual:
            raise LayoutError(f"chart {chart.get('id')}: declared x does not match CSV order")
    else:
        chart["x"] = x_actual
    for series in chart.get("series", []):
        column = series.get("column")
        if not column:
            continue
        if column not in rows[0]:
            raise LayoutError(f"chart {chart.get('id')}: series column {column!r} not in CSV columns {sorted(rows[0])}")
        raw_values = [row[column] for row in rows]
        parsed = []
        for value in raw_values:
            try:
                parsed.append(Decimal(value))
            except Exception as exc:
                raise LayoutError(f"chart {chart.get('id')}: non-numeric CSV cell {column}={value!r}") from exc
        declared = series.get("values")
        if declared is not None and [Decimal(str(v)) for v in declared] != parsed:
            raise LayoutError(f"chart {chart.get('id')}: declared values for column {column!r} differ from CSV; fix or remove values to auto-fill")
        series["values"] = [float(v) for v in parsed]
    chart["data_sha256"] = hashlib.sha256(actual.read_bytes()).hexdigest()
    chart.setdefault("source", {})
    chart["source"].setdefault("file", chart["csv"])
    chart["source"].setdefault("record", f"column {chart['x_column']} and series columns")
    return True


def panel_rects(plan):
    w, h = (num(v) for v in plan["meta"].get("canvas_px", [1600, 900]))
    panels = plan.get("panels", [])
    if not panels:
        # Chart-only or single-panel workorders: one full results panel.
        return {None: (MARGIN_X, PANEL_Y - 30, w - 2 * MARGIN_X, h - PANEL_Y - 30 + 30 - PANEL_BOTTOM + 30)}
    explicit = {p["id"]: [num(v) for v in p["rect"]] for p in panels if "rect" in p}
    missing = [p for p in panels if "rect" not in p]
    if not missing:
        return explicit
    slot_stage = {}
    for p in panels:
        stage = p.get("stage", "other")
        slot_stage.setdefault(stage, []).append(p["id"])
    result = dict(explicit)
    placed = set(explicit)
    # Order stages: the four canonical stages first, then others.
    order = [s for s in PANEL_STAGES if s in slot_stage] + [s for s in slot_stage if s not in PANEL_STAGES]
    columns = []
    for stage in order:
        for pid in slot_stage[stage]:
            if pid not in placed:
                columns.append(pid)
    if not columns:
        return result
    avail_w = w - 2 * MARGIN_X
    col_w = (avail_w - PANEL_GAP * (len(columns) - 1)) / len(columns)
    for i, pid in enumerate(columns):
        result[pid] = (MARGIN_X + i * (col_w + PANEL_GAP), PANEL_Y, col_w, h - PANEL_Y - PANEL_BOTTOM)
    return result


def entity_rects(plan, panels_rect):
    by_panel = {}
    for e in plan.get("entities", []):
        by_panel.setdefault(e.get("panel"), []).append(e)
    result = {}
    for panel_id, members in by_panel.items():
        rect = panels_rect.get(panel_id)
        if rect is None:
            continue
        px, py, pw, ph = rect
        explicit = [e for e in members if "rect" in e]
        for e in explicit:
            result[e["id"]] = [num(v) for v in e["rect"]]
        auto = [e for e in members if "rect" not in e]
        if not auto:
            continue
        inner_x, inner_w = px + 12, pw - 24
        area_top = py + TITLE_Y
        area_bottom = py + ph - ENTITY_BOTTOM
        n = len(auto)
        block_h = area_bottom - area_top
        step = ENTITY_H + ENTITY_GAP
        used = step * n - ENTITY_GAP
        if used > block_h:
            # Compact columns of two when vertical space is tight.
            columns = 2 if n > 1 else 1
            rows = (n + columns - 1) // columns
            step = min(ENTITY_H + ENTITY_GAP, (block_h - ENTITY_GAP * (rows - 1)) / max(rows, 1))
            ew = (inner_w - PANEL_GAP * (columns - 1)) / columns
            for i, e in enumerate(auto):
                col, row = i % columns, i // columns
                x = inner_x + col * (ew + PANEL_GAP)
                y = area_top + row * (step + ENTITY_GAP)
                eh = min(ENTITY_H, step)
                result[e["id"]] = (x, y, ew, eh)
        else:
            for i, e in enumerate(auto):
                y = area_top + i * (ENTITY_H + ENTITY_GAP)
                result[e["id"]] = (inner_x, y, inner_w, min(ENTITY_H, block_h))
    return result


def chart_rects(plan, panels_rect):
    charts = plan.get("charts", [])
    result = {}
    auto = [c for c in charts if "rect" not in c]
    explicit = {c["id"]: [num(v) for v in c["rect"]] for c in charts if "rect" in c}
    result.update(explicit)
    if not auto:
        return result
    # Prefer the results panel; otherwise largest panel; else full canvas.
    w, h = (num(v) for v in plan["meta"].get("canvas_px", [1600, 900]))
    panel_id = next((p.get("id") for p in plan.get("panels", []) if p.get("stage") == "results"), None)
    if panel_id is None and panels_rect:
        panel_id = max(panels_rect, key=lambda pid: panels_rect[pid][2] * panels_rect[pid][3])
    if panel_id is not None:
        px, py, pw, ph = panels_rect[panel_id]
        area_x, area_w = px + 10, pw - 20
        top = py + TITLE_Y
        bottom = py + ph - ENTITY_BOTTOM
    else:
        area_x, area_w, top, bottom = MARGIN_X, w - 2 * MARGIN_X, PANEL_Y - 30, h - PANEL_BOTTOM
    n = len(auto)
    total_h = bottom - top
    chart_h = min(300.0, (total_h - (n - 1) * PANEL_GAP) / n)
    for i, c in enumerate(auto):
        y = top + i * (chart_h + PANEL_GAP)
        result[c["id"]] = (area_x, y, area_w, chart_h)
    return result


def route_relation(plan, entity_rects, panel_rects):
    relations = plan.get("relations", [])
    result = {}
    for r in relations:
        if r.get("waypoints"):
            continue
        a = entity_rects[r["from"]]
        b = entity_rects[r["to"]]
        ax, ay, aw, ah = a
        bx, by, bw, bh = b
        a_cx, a_cy = ax + aw / 2, ay + ah / 2
        b_cx, b_cy = bx + bw / 2, by + bh / 2
        if a_cx < b_cx and (bx - (ax + aw)) >= 0:
            y1 = a_cy
            y2 = b_cy
            pts = [(ax + aw, y1), (bx, y2)]
        elif b_cx < a_cx and (ax - (bx + bw)) >= 0:
            pts = [(ax, a_cy), (bx + bw, b_cy)]
        else:
            # Same or overlapping columns: elbow through the right/left margin.
            if a_cy <= b_cy:
                mid = (a_cy + b_cy) / 2
                if bx >= ax + aw:
                    pts = [(ax + aw, a_cy), (ax + aw, mid), (bx, mid), (bx, b_cy)]
                else:
                    pts = [(ax + aw, a_cy), (ax + aw, a_cy + 16), (ax + aw, b_cy), (bx, b_cy)]
            else:
                pts = [(ax + aw, a_cy), (ax + aw, b_cy), (bx, b_cy)]
        result[r["id"]] = [[round(x, 2), round(y, 2)] for x, y in pts]
    return result


def resolve_path(raw, bases):
    path = Path(raw)
    if path.is_absolute():
        return str(path.resolve()) if path.is_file() else None
    for base in bases:
        candidate = base / path
        if candidate.is_file():
            return str(candidate.resolve())
    return None


def absolutize_sources(plan, bases):
    """Rewrite every source.file and chart csv path to an absolute path so the
    plan stays valid after being copied to another directory."""
    def fix_source(obj):
        if not isinstance(obj, dict):
            return
        source = obj.get("source")
        if isinstance(source, dict):
            raw = source.get("file")
            if isinstance(raw, str) and raw.strip():
                found = resolve_path(raw, bases)
                if found is not None:
                    source["file"] = found
        for key, value in list(obj.items()):
            if key == "source":
                continue
            if isinstance(value, dict):
                fix_source(value)
            elif isinstance(value, list):
                for item in value:
                    fix_source(item)
    for collection in ("panels", "entities", "relations", "texts", "charts", "legend"):
        for item in plan.get(collection, []) or []:
            fix_source(item)
    narrative = plan.get("narrative")
    if isinstance(narrative, dict):
        for component in narrative.values():
            fix_source(component)
    for chart in plan.get("charts", []) or []:
        if not isinstance(chart, dict):
            continue
        raw = chart.get("csv")
        if isinstance(raw, str) and raw.strip():
            found = resolve_path(raw, bases)
            if found is not None:
                chart["csv"] = found


def fill_geometry(plan, bases):
    meta = plan["meta"]
    meta.setdefault("canvas_px", [1600, 900])
    meta.setdefault("canvas_mm", [240, 135])
    for chart in plan.get("charts", []):
        if chart.get("csv") and chart.get("x_column"):
            fill_csv_values(chart, bases)
    panels_rect = panel_rects(plan)
    for p in plan.get("panels", []):
        if "rect" not in p:
            p["rect"] = [round(v, 2) for v in panels_rect[p["id"]]]
    entities_rect = entity_rects(plan, panels_rect)
    for e in plan.get("entities", []):
        if "rect" not in e and e["id"] in entities_rect:
            e["rect"] = [round(v, 2) for v in entities_rect[e["id"]]]
    charts_rect = chart_rects(plan, panels_rect)
    for c in plan.get("charts", []):
        if "rect" not in c and c["id"] in charts_rect:
            c["rect"] = [round(v, 2) for v in charts_rect[c["id"]]]
    routes = route_relation(plan, entities_rect, panels_rect)
    for r in plan.get("relations", []):
        if "waypoints" not in r and r["id"] in routes:
            r["waypoints"] = routes[r["id"]]
    absolutize_sources(plan, bases)
    return plan


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    try:
        plan, raw = load_plan(args.plan)
        bases = [Path(args.plan).resolve().parent, Path.cwd()]
        filled = fill_geometry(plan, bases)
        payload = json.dumps(filled, ensure_ascii=False, indent=2) + "\n"
        Path(args.out).write_text(payload, encoding="utf-8")
        print(json.dumps({"plan": args.out, "bytes": len(payload),
                          "sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
                          "filled_from": args.plan}, ensure_ascii=False))
        return 0
    except (OSError, LayoutError, ValueError) as exc:
        print(f"layout.py: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
