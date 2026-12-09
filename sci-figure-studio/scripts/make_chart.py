#!/usr/bin/env python3
"""make_chart.py - render a data-driven chart (bar / grouped bar / stacked bar /
line / scatter) as an editable SVG, with every datum carrying its value and
evidence attributes.

The chart model (data.json) is the single source of truth. Bar heights, marker
positions and error-bar lengths are computed from the values, never hand-drawn,
so verify_svg.py can read the geometry back and prove the mapping.

Usage:
  python make_chart.py data.json -o chart.svg [--report chart_layout.json]
  [--skill-root /skills/weekly-skill]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fig_lib import (  # noqa: E402
    C_EDGE, C_SUB, C_TEXT, C_WHITE, Drawing, F_AXIS, F_LEGEND, F_TICK,
    F_TITLE, GENERATOR, MARGIN, est_text_width, fmt_float, load_palettes,
    sanitize_id, wrap_label,
)

CHART_TYPES = ("bar", "grouped_bar", "stacked_bar", "line", "scatter")


def _num(v):
    """coerce numeric strings (agent-written JSON often quotes numbers)."""
    if isinstance(v, bool):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def check_data(d: dict) -> dict:
    errors, warns = [], []
    if not isinstance(d, dict):
        return {"errors": ["not_a_json_object"], "warns": []}
    ct = d.get("chart_type")
    if ct not in CHART_TYPES:
        errors.append("unknown_chart_type:%s" % ct)
    x = d.get("x") or {}
    cats = x.get("categories") or []
    xvals = x.get("values") or []
    if ct in ("bar", "grouped_bar", "stacked_bar"):
        n_x = len(cats)
        if not n_x:
            errors.append("no_x_categories")
    else:
        if cats:
            n_x = len(cats)
        elif xvals:
            n_x = len(xvals)
        else:
            errors.append("no_x_categories")
            n_x = 0
    series = d.get("series") or []
    if not series:
        errors.append("no_series")
    names = set()
    for i, s in enumerate(series):
        if not (s.get("name") or "").strip():
            errors.append("series_missing_name:%d" % i)
        if s.get("name") in names:
            errors.append("duplicate_series_name:%s" % s["name"])
        names.add(s.get("name"))
        vals = s.get("values") or []
        if len(vals) != n_x:
            errors.append("series_value_count_mismatch:%s(%d!=%d)" % (s.get("name"), len(vals), n_x))
        for v in vals:
            if _num(v) is None or (isinstance(v, float) and math.isnan(v)):
                errors.append("non_numeric_value:%s" % s.get("name"))
                break
        errs = s.get("errors")
        if errs is not None:
            errs = [_num(e) if e is not None else None for e in errs]
        if errs is not None and len(errs) != n_x:
            errors.append("series_error_count_mismatch:%s" % s.get("name"))
        ev = s.get("evidence") or {}
        if not (ev.get("quote") or "").strip():
            warns.append("series_no_evidence:%s" % s.get("name"))
    y = d.get("y") or {}
    if not (y.get("label") or "").strip():
        warns.append("no_y_axis_label")
    if y.get("min") is not None and y.get("max") is not None and y["min"] > y["max"]:
        errors.append("y_range_inverted")
    return {"errors": errors, "warns": warns}


def _axis_extent(d: dict, stacked: bool):
    y = d.get("y") or {}
    vmin = y.get("min")
    vmax = y.get("max")
    if vmin is None or vmax is None:
        allvals = []
        for s in d.get("series") or []:
            if stacked:
                acc = 0.0
                for v in s.get("values") or []:
                    acc += float(v)
                    allvals.append(acc)
            else:
                allvals.extend(float(v) for v in s.get("values") or [])
        lo = min(allvals) if allvals else 0.0
        hi = max(allvals) if allvals else 1.0
        if vmin is None:
            vmin = min(0.0, lo) if lo < 0 else 0.0
        if vmax is None:
            vmax = hi * 1.08 if hi > 0 else 1.0
    if vmax <= vmin:
        vmax = vmin + 1.0
    return float(vmin), float(vmax)


def _ticks(vmin, vmax, target=6):
    span = vmax - vmin
    raw = span / max(1, target)
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1.0
    for m in (1.0, 2.0, 2.5, 5.0, 10.0):
        step = m * mag
        if span / step <= target + 1:
            break
    ticks = []
    t = math.ceil(vmin / step) * step
    while t <= vmax + 1e-9:
        ticks.append(round(t, 8))
        t += step
    return ticks, step


def render(d: dict, skill_root):
    palettes = load_palettes(skill_root)
    ct = d.get("chart_type")
    x = d.get("x") or {}
    cats = x.get("categories") or []
    xvals = x.get("values") or []
    numeric_x = False
    if not cats and xvals and ct in ("scatter", "line"):
        numeric_x = True
        cats = list(xvals)  # placeholder for length/count consistency
    series = d.get("series") or []
    stacked = ct == "stacked_bar"

    plot_w = float(d.get("plot_width") or 760.0)
    plot_h = float(d.get("plot_height") or 420.0)
    margin_l = 88.0
    margin_b = 70.0
    margin_r = 40.0
    legend_h = 58.0
    title_h = (F_TITLE + 22.0) if d.get("title") else 0.0
    _csrcs = set()
    for _s in (d.get("series") or []):
        _v = (_s.get("evidence") or {}).get("source")
        if _v:
            _csrcs.add(str(_v))
    for _a in ("x", "y"):
        _v = ((d.get(_a) or {}).get("evidence") or {}).get("source")
        if _v:
            _csrcs.add(str(_v))
    if d.get("source"):
        _csrcs.add(str(d["source"]))
    caption_text = "Source: " + "; ".join(sorted(_csrcs)[:3]) if _csrcs else ""
    caption_h = 20.0 if caption_text else 0.0
    W = margin_l + plot_w + margin_r
    H = MARGIN / 2 + title_h + plot_h + margin_b + legend_h + caption_h

    dw = Drawing(W, H, d.get("physical_width_mm"))
    y_top = MARGIN / 2 + title_h
    plot_x0 = margin_l
    plot_y0 = y_top
    plot_x1 = margin_l + plot_w
    plot_y1 = y_top + plot_h

    vmin, vmax = _axis_extent(d, stacked)
    ticks, step = _ticks(vmin, vmax)

    def ev_data(ev):
        ev = ev or {}
        return {
            "evidence-quote": ev.get("quote", ""),
            "evidence-locator": ev.get("locator", ""),
            "evidence-source": ev.get("source", ""),
        }

    def X(cat_idx, frac=0.5):
        n = len(cats)
        if numeric_x:
            x0, x1 = min(xvals), max(xvals)
            span = (x1 - x0) if x1 > x0 else 1.0
            return plot_x0 + (xvals[cat_idx] - x0) / span * plot_w
        slot = plot_w / n
        return plot_x0 + slot * (cat_idx + frac)

    def Y(v):
        return plot_y1 - (v - vmin) / (vmax - vmin) * plot_h

    # title
    yy = MARGIN / 2
    if d.get("figure_label"):
        dw.text(W / 2, yy + 10, d["figure_label"], size=12.5, fill=C_SUB,
                anchor="middle", weight="bold", cls="figure-label")
        yy += 16
    if d.get("title"):
        dw.text(W / 2, yy + F_TITLE - 4, d["title"], size=F_TITLE,
                fill=C_TEXT, anchor="middle", weight="bold", cls="title")

    # axes
    dw.group_open(eid="plot-area", cls="plot-area", data={"chart-type": ct})
    dw.line([(plot_x0, plot_y0), (plot_x0, plot_y1), (plot_x1, plot_y1)],
            stroke=C_EDGE, sw=1.2, cls="axis-line")
    for t in ticks:
        ty = Y(t)
        dw.line([(plot_x0 - 4, ty), (plot_x0, ty)], stroke=C_EDGE, sw=1.0, cls="tick")
        dw.text(plot_x0 - 9, ty + F_TICK * 0.34, fmt_float(t, 6).rstrip("0").rstrip("."),
                size=F_TICK, fill=C_TEXT, anchor="end", cls="tick-label")
    # y label (rotated)
    if (x.get("y_label") or {}).get("label") or d.get("y", {}).get("label"):
        ylab = d.get("y", {}).get("label", "")
        dw.text(plot_x0 - margin_l + 30, plot_y0 + plot_h / 2, ylab, size=F_AXIS,
                fill=C_TEXT, anchor="middle", rotate=90.0, cls="y-axis-label")
    # x categories
    for i, c in enumerate(cats):
        lab = fmt_float(c, 6).rstrip("0").rstrip(".") if numeric_x else str(c)
        dw.text(X(i), plot_y1 + 26, lab, size=F_TICK, fill=C_TEXT, anchor="middle",
                cls="category-label")
    if x.get("label"):
        dw.text((plot_x0 + plot_x1) / 2, plot_y1 + 52, x["label"], size=F_AXIS,
                fill=C_TEXT, anchor="middle", cls="x-axis-label")

    # series
    palette = palettes.get("series", ["#0072B2", "#E69F00", "#009E73", "#CC79A7",
                                      "#56B4E9", "#D55E00", "#F0E442"])
    slot = plot_w / max(1, len(cats))
    for si, s in enumerate(series):
        color = s.get("color") or palette[si % len(palette)]
        vals = [_num(v) for v in s.get("values") or []]
        if any(v is None for v in vals):
            raise ValueError("non-numeric value in series %s" % s.get("name"))
        errs = s.get("errors")
        if errs is not None:
            errs = [_num(e) if e is not None else None for e in errs]
        if ct in ("bar", "grouped_bar"):
            n_s = len(series)
            bw = slot * 0.7 / n_s
            for i, v in enumerate(vals):
                x0 = X(i, 0.15) + si * bw
                y_top, y_base = (Y(v), plot_y1) if v >= 0 else (plot_y1, Y(v))
                h = y_base - y_top
                if h < 1.5 and abs(v) > 1e-9:
                    h = 1.5
                    y_top = y_base - 1.5
                data = {"series": s.get("name", ""), "category": cats[i],
                        "value": fmt_float(v), "chart-type": ct,
                        **ev_data(s.get("evidence") or {})}
                dw.group_open(eid="bar-%s-%d" % (sanitize_id(s.get("name", "s")), i),
                              cls="bar", data=data)
                dw.rect(x0, y_top, bw, h, rx=0, fill=color, stroke="none", sw=0,
                        cls="bar-rect")
                if len(cats) <= 8:
                    dw.text(x0 + bw / 2, y_top - 3.5, fmt_float(v, 6).rstrip("0").rstrip("."),
                            size=F_TICK - 0.5, fill=C_TEXT, anchor="middle",
                            cls="value-label")
                if errs and errs[i] is not None:
                    ey = errs[i]
                    top, bot = Y(v + ey), Y(v - ey)
                    dw.line([(x0 + bw / 2, top), (x0 + bw / 2, bot)], stroke=C_EDGE,
                            sw=1.1, cls="error-bar")
                    dw.line([(x0 + bw / 2 - 4, top), (x0 + bw / 2 + 4, top)], stroke=C_EDGE,
                            sw=1.1, cls="error-cap")
                    dw.line([(x0 + bw / 2 - 4, bot), (x0 + bw / 2 + 4, bot)], stroke=C_EDGE,
                            sw=1.1, cls="error-cap")
                dw.group_close()
        elif ct == "stacked_bar":
            bw = slot * 0.62
            for i in range(len(cats)):
                acc = 0.0
                for s2 in series:
                    v = _num((s2.get("values") or [])[i])
                    if v >= 0:
                        y0, y1 = Y(acc + v), Y(acc)
                        acc += v
                    else:
                        y0, y1 = Y(acc), Y(acc + v)
                        acc += v
                    col = s2.get("color") or palette[series.index(s2) % len(palette)]
                    data = {"series": s2.get("name", ""), "category": cats[i],
                            "value": fmt_float(v), "chart-type": ct,
                            **ev_data(s2.get("evidence") or {})}
                    dw.rect(X(i, 0.19), min(y0, y1), bw, max(abs(y1 - y0), 1.5),
                            fill=col, stroke="none", cls="bar-rect",
                            eid="bar-%s-%d" % (sanitize_id(s2.get("name", "s")), i),
                            data=data)
        else:  # line / scatter
            pts = [(X(i), Y(v)) for i, v in enumerate(vals)]
            if ct == "line" or s.get("line"):
                dw.line(pts, stroke=color, sw=1.8, cls="line-path")
            for i, (px, py) in enumerate(pts):
                cat_val = fmt_float(cats[i], 6) if numeric_x else str(cats[i])
                data = {"series": s.get("name", ""), "category": cat_val,
                        "value": fmt_float(vals[i]), "chart-type": ct,
                        **ev_data(s.get("evidence") or {})}
                dw.group_open(eid="point-%s-%d" % (sanitize_id(s.get("name", "s")), i),
                              cls="point", data=data)
                dw.rect(px - 3.2, py - 3.2, 6.4, 6.4, rx=3.2, fill=color,
                        stroke=C_WHITE, sw=1.0, cls="point-marker")
                if errs and errs[i] is not None:
                    ey = float(errs[i])
                    top, bot = Y(vals[i] + ey), Y(vals[i] - ey)
                    dw.line([(px, top), (px, bot)], stroke=color, sw=1.2, cls="error-bar")
                    dw.line([(px - 4, top), (px + 4, top)], stroke=color, sw=1.2, cls="error-cap")
                    dw.line([(px - 4, bot), (px + 4, bot)], stroke=color, sw=1.2, cls="error-cap")
                dw.group_close()
    dw.group_close()

    # legend
    dw.group_open(eid="legend", cls="legend", data={"generated-by": GENERATOR})
    lx = plot_x0 + 10
    ly = plot_y1 + margin_b - 6
    used = sorted({s.get("name", "") for s in series})
    for i, name in enumerate(used):
        col = series[used.index(name)].get("color") or palette[i % len(palette)]
        xx = lx + (i % 4) * 170
        yyy = ly + (i // 4) * 20
        dw.rect(xx, yyy - F_LEGEND * 0.6, 14, 14, rx=2, fill=col, stroke="none", cls="legend-swatch")
        dw.text(xx + 20, yyy + F_LEGEND * 0.32, name, size=F_LEGEND, fill=C_TEXT,
                anchor="start", cls="legend-text")
    if d.get("error_kind") or any((s.get("errors") is not None) for s in series):
        ek = d.get("error_kind") or "sd"
        dw.text(lx + 520, ly + F_LEGEND * 0.32,
                "error bars: %s (per source)" % ek, size=F_LEGEND,
                fill=C_SUB, anchor="start", cls="legend-text")
    for extra in d.get("legend_extra") or []:
        dw.text(lx + 520 + 200, ly + F_LEGEND * 0.32,
                "%s: %s" % (extra.get("key", "?"), extra.get("meaning", "")),
                size=F_LEGEND, fill=C_SUB, anchor="start", cls="legend-text")
    dw.group_close()

    # source attribution
    if caption_text:
        dw.text(MARGIN, H - caption_h + 14.0, caption_text, size=9.5,
                fill=C_SUB, anchor="start", cls="source-caption")

    report = {
        "chart_type": ct,
        "n_series": len(series),
        "n_categories": len(cats),
        "y_range": [vmin, vmax],
        "ticks": ticks,
        "canvas": [W, H],
    }
    return dw, report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--report", default=None)
    ap.add_argument("--skill-root", default=None)
    args = ap.parse_args()
    skill_root = args.skill_root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    with open(args.model, "r", encoding="utf-8-sig") as fh:
        d = json.load(fh)
    findings = check_data(d)
    if findings["errors"]:
        print(json.dumps(findings))
        return 1
    dw, report = render(d, skill_root)
    report["warnings"] = findings["warns"]
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(dw.to_svg())
    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=1)
    print(json.dumps({"written": args.out, "warnings": findings["warns"],
                      "canvas": [round(dw.width, 1), round(dw.height, 1)]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
