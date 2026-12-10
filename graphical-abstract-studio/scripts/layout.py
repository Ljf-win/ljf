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
MARGIN_X, TITLE_Y, PANEL_Y, PANEL_BOTTOM = 30.0, 46.0, 120.0, 90.0
PANEL_GAP, ENTITY_GAP, ENTITY_H, ENTITY_TOP, ENTITY_BOTTOM = 20.0, 22.0, 86.0, 56.0, 46.0
NARRATIVE_H = 78.0


class LayoutError(ValueError):
    pass


def num(v):
    return float(v)


def json_number(value):
    if isinstance(value, Decimal):
        return float(value)
    raise TypeError(f"not JSON serializable: {type(value).__name__}")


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
    panel_by_id = {p["id"]: p for p in panels}
    stage_weights = {"question": 0.85, "method": 1.10, "results": 1.35, "conclusion": 0.90}
    weights = [stage_weights.get(panel_by_id[pid].get("stage", "other"), 1.0) for pid in columns]
    usable_w = avail_w - PANEL_GAP * (len(columns) - 1)
    unit_w = usable_w / sum(weights)
    x = MARGIN_X
    for pid, weight in zip(columns, weights):
        col_w = unit_w * weight
        result[pid] = (x, PANEL_Y, col_w, h - PANEL_Y - PANEL_BOTTOM)
        x += col_w + PANEL_GAP
    return result


def chart_panel_id(chart, plan, panels_rect):
    explicit = chart.get("panel")
    if isinstance(explicit, str) and explicit in panels_rect:
        return explicit
    results_id = next((p.get("id") for p in plan.get("panels", []) if p.get("stage") == "results"), None)
    if results_id in panels_rect:
        return results_id
    if panels_rect:
        return max(panels_rect, key=lambda pid: panels_rect[pid][2] * panels_rect[pid][3])
    return None


def panel_has_narrative(plan, panel_id):
    panel = next((p for p in plan.get("panels", []) if p.get("id") == panel_id), None)
    if not panel:
        return False
    entry = plan.get("narrative", {}).get(panel.get("stage"), {})
    return isinstance(entry, dict) and bool(str(entry.get("text", "")).strip())


def narrative_texts(plan, panels_rect):
    """Materialize the four evidence-bound narrative statements on the figure."""
    existing_ids = {t.get("id") for t in plan.get("texts", [])}
    for panel in plan.get("panels", []):
        stage = panel.get("stage")
        entry = plan.get("narrative", {}).get(stage)
        text_id = f"narrative-{stage}"
        if stage not in PANEL_STAGES or not isinstance(entry, dict) or text_id in existing_ids:
            continue
        content = entry.get("text")
        if not isinstance(content, str) or not content.strip():
            continue
        px, py, pw, ph = panels_rect[panel["id"]]
        item = {
            "id": text_id,
            "xy": [round(px + 16, 2), round(py + ph - ENTITY_BOTTOM - NARRATIVE_H + 4, 2)],
            "content": content,
            "role": "takeaway" if stage == "conclusion" else "caption",
            "font_size": 16,
            "height": NARRATIVE_H - 12,
            "color": "#263238" if stage != "conclusion" else "#004D40",
            "align": "left",
            "width": round(pw - 32, 2),
            "source": dict(entry.get("source", {})),
            "generated_from": f"narrative.{stage}",
        }
        plan.setdefault("texts", []).append(item)
        existing_ids.add(text_id)


def entity_rects(plan, panels_rect):
    by_panel = {}
    for e in plan.get("entities", []):
        by_panel.setdefault(e.get("panel"), []).append(e)
    auto_chart_counts = {}
    for chart in plan.get("charts", []):
        if "rect" not in chart:
            panel_id = chart_panel_id(chart, plan, panels_rect)
            auto_chart_counts[panel_id] = auto_chart_counts.get(panel_id, 0) + 1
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
        area_bottom = py + ph - ENTITY_BOTTOM - (NARRATIVE_H if panel_has_narrative(plan, panel_id) else 0.0)
        if auto_chart_counts.get(panel_id):
            available_h = area_bottom - area_top
            reserve_h = min(400.0, max(190.0, available_h * 0.58))
            reserve_h = min(reserve_h, max(0.0, available_h - ENTITY_H - PANEL_GAP))
            area_bottom -= reserve_h + PANEL_GAP if reserve_h else 0.0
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


def chart_rects(plan, panels_rect, entities_rect):
    charts = plan.get("charts", [])
    result = {c["id"]: [num(v) for v in c["rect"]] for c in charts if "rect" in c}
    groups = {}
    for chart in charts:
        if "rect" not in chart:
            panel_id = chart_panel_id(chart, plan, panels_rect)
            groups.setdefault(panel_id, []).append(chart)
    w, h = (num(v) for v in plan["meta"].get("canvas_px", [1600, 900]))
    entities_by_panel = {}
    for entity in plan.get("entities", []):
        if entity.get("id") in entities_rect:
            entities_by_panel.setdefault(entity.get("panel"), []).append(entities_rect[entity["id"]])
    for panel_id, members in groups.items():
        if panel_id is not None:
            px, py, pw, ph = panels_rect[panel_id]
            area_x, area_w = px + 10, pw - 20
            top = py + TITLE_Y
            bottom = py + ph - ENTITY_BOTTOM - (NARRATIVE_H if panel_has_narrative(plan, panel_id) else 0.0)
        else:
            area_x, area_w, top, bottom = MARGIN_X, w - 2 * MARGIN_X, PANEL_Y - 30, h - PANEL_BOTTOM
        occupied = entities_by_panel.get(panel_id, [])
        if occupied:
            top = max(top, max(rect[1] + rect[3] for rect in occupied) + PANEL_GAP)
        n = len(members)
        total_h = bottom - top
        chart_h = (total_h - (n - 1) * PANEL_GAP) / n
        if chart_h < 120:
            raise LayoutError(f"panel {panel_id!r}: only {chart_h:.1f}px remains for {n} chart(s); reserve explicit non-overlapping rect values")
        chart_h = min(400.0, chart_h)
        for i, chart in enumerate(members):
            y = top + i * (chart_h + PANEL_GAP)
            result[chart["id"]] = (area_x, y, area_w, chart_h)
    return result


def _ray_boundary(rect, target):
    x, y, w, h = rect
    cx, cy = x + w / 2, y + h / 2
    dx, dy = target[0] - cx, target[1] - cy
    if abs(dx) < 1e-9 and abs(dy) < 1e-9:
        raise LayoutError("cannot route a relation between coincident entity centers")
    scales = []
    if abs(dx) > 1e-9:
        scales.append((w / 2) / abs(dx))
    if abs(dy) > 1e-9:
        scales.append((h / 2) / abs(dy))
    scale = min(scales)
    return cx + dx * scale, cy + dy * scale


def _avoid_straight_blockers(points, relation, plan, entity_rects, panel_rects):
    if len(points) != 2:
        return points
    start, end = points
    vertical = abs(start[0] - end[0]) < 1e-6
    horizontal = abs(start[1] - end[1]) < 1e-6
    if not vertical and not horizontal:
        return points
    ignored = {relation["from"], relation["to"]}
    blockers = []
    for entity_id, rect in entity_rects.items():
        if entity_id in ignored:
            continue
        x, y, w, h = rect
        if vertical:
            lo, hi = sorted((start[1], end[1]))
            hit = x < start[0] < x + w and y < hi and y + h > lo
        else:
            lo, hi = sorted((start[0], end[0]))
            hit = y < start[1] < y + h and x < hi and x + w > lo
        if hit:
            blockers.append(rect)
    if not blockers:
        return points
    entity_panel = {e.get("id"): e.get("panel") for e in plan.get("entities", [])}
    panel_id = entity_panel.get(relation["from"])
    if panel_id == entity_panel.get(relation["to"]) and panel_id in panel_rects:
        bx, by, bw, bh = panel_rects[panel_id]
        bounds = (bx + 4, by + 4, bx + bw - 4, by + bh - 4)
    else:
        w, h = (num(v) for v in plan["meta"].get("canvas_px", [1600, 900]))
        bounds = (4.0, 4.0, w - 4.0, h - 4.0)
    endpoints = [entity_rects[relation["from"]], entity_rects[relation["to"]]]
    if vertical:
        right = max(rect[0] + rect[2] for rect in endpoints + blockers) + 8.0
        left = min(rect[0] for rect in endpoints + blockers) - 8.0
        if right <= bounds[2]:
            detour = right
        elif left >= bounds[0]:
            detour = left
        else:
            return points
        return [start, (detour, start[1]), (detour, end[1]), end]
    bottom = max(rect[1] + rect[3] for rect in endpoints + blockers) + 8.0
    top = min(rect[1] for rect in endpoints + blockers) - 8.0
    if bottom <= bounds[3]:
        detour = bottom
    elif top >= bounds[1]:
        detour = top
    else:
        return points
    return [start, (start[0], detour), (end[0], detour), end]


def route_relation(plan, entity_rects, panel_rects):
    """Route between actual shape borders; vertical stacks use direct vertical links."""
    result = {}
    for relation in plan.get("relations", []):
        if relation.get("waypoints"):
            continue
        a = entity_rects[relation["from"]]
        b = entity_rects[relation["to"]]
        ax, ay, aw, ah = a
        bx, by, bw, bh = b
        a_center = (ax + aw / 2, ay + ah / 2)
        b_center = (bx + bw / 2, by + bh / 2)
        horizontal_gap = max(bx - (ax + aw), ax - (bx + bw), 0.0)
        vertical_gap = max(by - (ay + ah), ay - (by + bh), 0.0)
        if vertical_gap > 0 and horizontal_gap == 0:
            if b_center[1] >= a_center[1]:
                points = [(a_center[0], ay + ah), (b_center[0], by)]
            else:
                points = [(a_center[0], ay), (b_center[0], by + bh)]
        elif horizontal_gap > 0:
            if b_center[0] >= a_center[0]:
                start, end = (ax + aw, a_center[1]), (bx, b_center[1])
            else:
                start, end = (ax, a_center[1]), (bx + bw, b_center[1])
            if vertical_gap > 0 and abs(start[1] - end[1]) > 4:
                mid_x = (start[0] + end[0]) / 2
                points = [start, (mid_x, start[1]), (mid_x, end[1]), end]
            else:
                points = [start, end]
        else:
            start = _ray_boundary(a, b_center)
            end = _ray_boundary(b, a_center)
            points = [start, end]
        points = _avoid_straight_blockers(points, relation, plan, entity_rects, panel_rects)
        result[relation["id"]] = [[round(x, 2), round(y, 2)] for x, y in points]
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
    narrative_texts(plan, panels_rect)
    entities_rect = entity_rects(plan, panels_rect)
    for e in plan.get("entities", []):
        if "rect" not in e and e["id"] in entities_rect:
            e["rect"] = [round(v, 2) for v in entities_rect[e["id"]]]
    charts_rect = chart_rects(plan, panels_rect, entities_rect)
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
    parser.add_argument("--paths-only", action="store_true",
                        help="only absolutize source/CSV paths; preserve geometry, texts and all scientific content")
    args = parser.parse_args(argv)
    try:
        plan, raw = load_plan(args.plan)
        bases = [Path(args.plan).resolve().parent, Path.cwd()]
        if args.paths_only:
            absolutize_sources(plan, bases)
            filled = plan
        else:
            filled = fill_geometry(plan, bases)
        payload = json.dumps(filled, ensure_ascii=False, indent=2, default=json_number) + "\n"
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
