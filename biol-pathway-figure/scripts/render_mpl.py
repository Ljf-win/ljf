#!/usr/bin/env python3
"""render_mpl.py — deterministic PNG/PDF export of the SAME figure model.

This is the guaranteed fallback export pipeline (depends only on matplotlib,
which the runtime provides via the scientific-python tool). It consumes
figure_model.json — the same single source of truth as build_svg.py — so the
exported PNG/PDF and the editable SVG can never diverge semantically.

Preferred pipeline when available: render the SVG itself in the browser tool
(exact fidelity). This script is the always-available fallback; the chosen
pipeline must be recorded in result.json export_artifact[].pipeline.

Usage:
  python3 render_mpl.py --model figure_model.json --outdir /app/output \
      [--name figure] [--dpi 200] [--type mechanism|chart]
Outputs: <outdir>/<name>.png, <outdir>/<name>.pdf
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_svg import auto_layout  # noqa: E402  (same layout as the SVG builder)

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import (Rectangle, FancyBboxPatch, Ellipse, Polygon,
                                Circle, FancyArrowPatch, PathPatch)
from matplotlib.path import Path
import numpy as np

CANVAS_W, CANVAS_H = 1600, 1000
FIG_W_IN, FIG_H_IN = 8.0, 5.0  # 1600x1000 px at 200 dpi
PT = 200 / 72.0  # px per point at the export dpi: SVG px sizes / PT = mpl points

ENTITY_FILL = {
    "gene": "#E69F00", "protein": "#56B4E9", "complex": "#CC79A7",
    "small_molecule": "#009E73", "cell_type": "#D55E00", "organelle": "#F0E442",
    "receptor": "#56B4E9", "other": "#D0D0D0",
}
REL_COLOR = {
    "activate": "#1B9E77", "inhibit": "#D95F02",
    "modify": "#7570B3", "phosphorylate": "#7570B3", "ubiquitinate": "#7570B3",
    "bind": "#666666", "transport": "#1F78B4", "convert": "#7F7F7F",
    "recruit": "#1B9E77", "unknown": "#555555",
}


def style_for(node):
    t = node.get("type", "other")
    return {
        "fill": node.get("fill") or ENTITY_FILL.get(t, "#D0D0D0"),
        "w": float(node.get("width") or 150),
        "h": float(node.get("height") or 56),
        "italic": bool(node.get("italic", t == "gene")),
    }


def draw_entity(ax, node, xy):
    t = node.get("type", "other")
    st = style_for(node)
    w, h = st["w"], st["h"]
    cx, cy = xy
    if t == "gene":
        p = Ellipse((cx, cy), w, h, facecolor=st["fill"], edgecolor="k", lw=1.4, zorder=3)
    elif t == "complex":
        angs = np.pi / 6 + np.arange(6) * np.pi / 3
        verts = np.stack([cx + (w / 2) * np.cos(angs), cy + (h / 2) * np.sin(angs)], axis=1)
        p = Polygon(verts, closed=True, facecolor=st["fill"], edgecolor="k", lw=1.4, zorder=3)
    elif t == "small_molecule":
        p = Circle((cx, cy), max(w, h) / 2, facecolor=st["fill"], edgecolor="k", lw=1.4, zorder=3)
    elif t == "organelle":
        p = FancyBboxPatch((cx - w / 2, cy - h / 2), w, h,
                           boxstyle=f"round,pad=0,rounding_size={h/2}",
                           facecolor=st["fill"], edgecolor="k", lw=1.4, zorder=3)
    elif t == "cell_type":
        p = Rectangle((cx - w / 2, cy - h / 2), w, h, facecolor="none",
                      edgecolor=st["fill"], lw=2.0, linestyle=(0, (6, 4)), zorder=3)
    elif t == "receptor":
        p = FancyBboxPatch((cx - w / 2, cy - h / 2), w, h,
                           boxstyle="round,pad=0,rounding_size=8",
                           facecolor=st["fill"], edgecolor="k", lw=1.4, zorder=3)
        ax.plot([cx, cx], [cy - h / 2 - 10, cy + h / 2 + 10], color="k", lw=2, zorder=3)
    else:
        p = FancyBboxPatch((cx - w / 2, cy - h / 2), w, h,
                           boxstyle="round,pad=0,rounding_size=8",
                           facecolor=st["fill"], edgecolor="k", lw=1.4, zorder=3)
    ax.add_patch(p)
    label = node.get("label", "")
    fs_px = max(12, min(16, float(st["w"]) / max(1, len(label)) * 1.9))
    ax.text(cx, cy, label, ha="center", va="center", fontsize=fs_px / PT,
            style="italic" if st["italic"] else "normal",
            family="DejaVu Sans", zorder=4)


def draw_relation(ax, edge, by_id, styles):
    src, tgt = by_id.get(edge.get("source")), by_id.get(edge.get("target"))
    if src is None or tgt is None:
        return
    sem = edge.get("semantics", "unknown")
    color = edge.get("stroke") or REL_COLOR.get(sem, "#555555")
    strength = edge.get("evidence_strength", "direct")
    ls = edge.get("line_style") or {"direct": "-", "inferred": "--", "uncertain": ":"}[strength]
    sx, sy = float(src["x"]), float(src["y"])
    tx, ty = float(tgt["x"]), float(tgt["y"])
    sw = styles[src["id"]]["w"] / 2
    tw = styles[tgt["id"]]["w"] / 2
    dx, dy = tx - sx, ty - sy
    L = max(1e-6, (dx * dx + dy * dy) ** 0.5)
    ux, uy = dx / L, dy / L
    x0, y0 = sx + ux * (sw + 6), sy + uy * (sw + 6)
    x1, y1 = tx - ux * (tw + 6), ty - uy * (tw + 6)
    # heads drawn as separate patches (matplotlib lacks a "modify" arrowstyle)
    if sem in ("modify", "phosphorylate", "ubiquitinate"):
        ax.plot([x0, x1], [y0, y1], color=color, lw=2.2, linestyle=ls, zorder=2)
        ax.add_patch(Circle((x1, y1), 5.5, facecolor=color, edgecolor="none", zorder=2))
    elif sem == "inhibit":
        ax.plot([x0, x1], [y0, y1], color=color, lw=2.2, linestyle=ls, zorder=2)
        bar = 7.0
        px, py = -uy, ux  # perpendicular
        ax.plot([x1 - px * bar, x1 + px * bar], [y1 - py * bar, y1 + py * bar],
                color=color, lw=3.0, zorder=2)
    elif sem == "bind":
        ax.plot([x0, x1], [y0, y1], color=color, lw=2.2, linestyle=ls, zorder=2)
    elif sem == "unknown":
        ax.add_patch(FancyArrowPatch((x0, y0), (x1, y1), arrowstyle="-[", mutation_scale=16,
                                     color=color, lw=2.2, linestyle=ls, zorder=2,
                                     shrinkA=0, shrinkB=0))
        ax.text((x0 + x1) / 2, (y0 + y1) / 2 + 12, "?", ha="center", fontsize=13 / PT,
                style="italic", color=color, zorder=5)
    else:
        head = "-[" if sem == "transport" else "-|>"
        ax.add_patch(FancyArrowPatch((x0, y0), (x1, y1), arrowstyle=head, mutation_scale=16,
                                     color=color, lw=2.2, linestyle=ls, zorder=2,
                                     shrinkA=0, shrinkB=0))
    label = edge.get("edge_label")
    if label:
        ax.text((x0 + x1) / 2, (y0 + y1) / 2 + 12, label, ha="center", fontsize=13 / PT,
                style="italic", color="#333333", zorder=5)


def render_mechanism(ax, model):
    by_id = {n["id"]: n for n in model.get("entities", [])}
    styles = {n["id"]: style_for(n) for n in model.get("entities", [])}
    meta = model.get("meta", {})
    # title block (mirrors the SVG layer-notes)
    if meta.get("title"):
        ax.text(CANVAS_W / 2, 26, str(meta["title"])[:140], fontsize=20 / PT,
                fontweight="bold", color="#111111", ha="center", va="center", zorder=10)
    if meta.get("note"):
        ax.text(CANVAS_W / 2, 46, str(meta["note"])[:160], fontsize=12 / PT,
                color="#555555", ha="center", va="center", zorder=10)
    for c in model.get("compartments", []):
        y0, y1 = float(c.get("band_y0", 0)), float(c.get("band_y1", 100))
        if y0 > y1:
            y0, y1 = y1, y0
        x0, x1 = float(c.get("band_x0", 0)), float(c.get("band_x1", CANVAS_W))
        ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, facecolor="#F2F2F2",
                               edgecolor="#B0B0B0", lw=1.0, zorder=1))
        ax.text(x0 + 10, y0 + 16, c.get("name", ""), fontsize=14 / PT, color="#444444",
                va="center", zorder=5)
    for e in model.get("relations", []):
        draw_relation(ax, e, by_id, styles)
    for n in model.get("entities", []):
        draw_entity(ax, n, (float(n["x"]), float(n["y"])))
    # legend: entity type swatches (same encoding as SVG legend)
    lx, ly = 20, CANVAS_H - 230
    ax.add_patch(Rectangle((lx - 10, ly - 30), 430, 180, facecolor="white",
                           edgecolor="#999999", lw=1, alpha=0.92, zorder=6))
    ax.text(lx, ly - 12, "Legend", fontsize=15 / PT, fontweight="bold", zorder=7)
    seen = set()
    yy = ly
    for n in model.get("entities", []):
        t = n.get("type", "other")
        key = (t, styles[n["id"]]["fill"])
        if key in seen:
            continue
        seen.add(key)
        draw_entity(ax, {"type": t, "label": "", "width": 34, "height": 18,
                         "fill": styles[n["id"]]["fill"]}, (lx + 16, yy))
        ax.text(lx + 40, yy, t.replace("_", " "), fontsize=13 / PT, va="center", zorder=7)
        yy += 26
    rx = lx + 210
    seenr = set()
    ry = ly  # relation legend starts at the top of its own column
    for e in model.get("relations", []):
        sem = e.get("semantics", "unknown")
        if sem in seenr:
            continue
        seenr.add(sem)
        color = REL_COLOR.get(sem, "#555555")
        if sem in ("modify", "phosphorylate", "ubiquitinate"):
            ax.plot([rx, rx + 30], [ry, ry], color=color, lw=2.2, zorder=7)
            ax.add_patch(Circle((rx + 30, ry), 4.5, facecolor=color, edgecolor="none", zorder=7))
        elif sem == "bind":
            ax.plot([rx, rx + 30], [ry, ry], color=color, lw=2.2, zorder=7)
        elif sem == "inhibit":
            ax.plot([rx, rx + 30], [ry, ry], color=color, lw=2.2, zorder=7)
            ax.plot([rx + 30 - 3, rx + 30 + 3], [ry - 5, ry + 5], color=color, lw=3.0, zorder=7)
        else:
            head = {"transport": "-[", "unknown": "-[",
                    "activate": "-|>", "recruit": "-|>", "convert": "-|>"}.get(sem, "-|>")
            ax.add_patch(FancyArrowPatch((rx, ry), (rx + 30, ry), arrowstyle=head,
                                         mutation_scale=12, color=color, lw=2.2, zorder=7))
        ax.text(rx + 38, ry, sem, fontsize=13 / PT, va="center", zorder=7)
        ry += 26
    # source footnote (mirrors the SVG layer-notes)
    cited = [str(s.get("path")) for s in (model.get("sources") or [])
             if s.get("path")]
    for e in model.get("entities", []) + model.get("relations", []):
        loc = (e.get("evidence") or {}).get("locator")
        if loc:
            p = loc.split("#", 1)[0].strip()
            if p and p not in cited:
                cited.append(p)
    if cited:
        ax.text(CANVAS_W - 10, CANVAS_H - 10, "sources: " + "; ".join(cited[:8]),
                fontsize=11 / PT, color="#777777", ha="right", va="center", zorder=10)
    ax.text(10, CANVAS_H - 10, "Editable source: change any label and re-export. "
            "Evidence: data-evid on every element; full content_map in result.json.",
            fontsize=11 / PT, color="#777777", va="center", zorder=10)


def render_chart(ax, model):
    """Bar / line / scatter chart from chart_model.json with real data values."""
    ctype = model.get("chart_type", "bar")
    categories = model.get("categories", [])
    series = model.get("series", [])
    if not categories or not series:
        ax.text(0.5, 0.5, "chart model has no categories/series", ha="center",
                va="center", transform=ax.transAxes)
        return
    ncat = len(categories)
    xpos = np.arange(ncat)
    width = 0.8 / max(1, len(series))
    palette = ["#56B4E9", "#E69F00", "#009E73", "#CC79A7", "#D55E00", "#F0E442"]
    for si, s in enumerate(series):
        values = s.get("values", [])
        if len(values) != ncat:
            ax.text(0.5, 0.5, f"series '{s.get('name')}' length {len(values)} != "
                    f"{ncat} categories", ha="center", va="center", transform=ax.transAxes)
            return
        color = s.get("color") or palette[si % len(palette)]
        if ctype == "line":
            ax.plot(xpos, values, "-o", color=color, label=s.get("name", f"series{si}"))
        elif ctype == "scatter":
            ax.scatter(xpos, values, color=color, label=s.get("name", f"series{si}"))
        else:
            ax.bar(xpos + (si - (len(series) - 1) / 2) * width, values, width=width * 0.9,
                   color=color, label=s.get("name", f"series{si}"))
        errs = s.get("errors")
        if errs and len(errs) == ncat:
            ax.errorbar(xpos + (si - (len(series) - 1) / 2) * width, values,
                        yerr=errs, fmt="none", ecolor="black", capsize=3)
    ax.set_xticks(xpos)
    ax.set_xticklabels(categories, rotation=0, ha="center", fontsize=13 / PT)
    ax.set_xlabel(model.get("x_axis_label", ""), fontsize=14 / PT)
    ax.set_ylabel(model.get("y_axis_label", ""), fontsize=14 / PT)
    if model.get("y_min") is not None and model.get("y_max") is not None:
        ax.set_ylim(model["y_min"], model["y_max"])
    ax.legend(fontsize=13 / PT, frameon=True)
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    ax.set_title(model.get("title", ""), fontsize=20 / PT)
    # footnote strip (mirrors the chart SVG layer-notes)
    fig = ax.figure
    foot = []
    if model.get("unit_note"):
        foot.append("Unit: " + str(model["unit_note"]))
    cited = []
    for s in series:
        for p in (s.get("point_evidence") or {}).values():
            loc = p.get("locator")
            if loc:
                fpart = loc.split("#", 1)[0].strip()
                if fpart and fpart not in cited:
                    cited.append(fpart)
    if cited:
        foot.append("sources: " + "; ".join(cited[:8]))
    if model.get("note"):
        foot.append(str(model["note"])[:160])
    if foot:
        fig.text(0.5, 0.005, " | ".join(foot), ha="center", fontsize=11 / PT, color="#777777")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--name", default="figure")
    ap.add_argument("--dpi", type=int, default=200)
    ap.add_argument("--type", default="auto", choices=["mechanism", "chart", "auto"])
    args = ap.parse_args()
    if not os.path.exists(args.model):
        print(f"ERROR: model not found: {args.model}", file=sys.stderr)
        return 2
    with open(args.model, "r", encoding="utf-8-sig") as f:
        model = json.load(f)
    if "chart_type" not in model:
        auto_layout(model)  # fill missing coordinates exactly like build_svg.py
    os.makedirs(args.outdir, exist_ok=True)
    figtype = args.type
    if figtype == "auto":
        figtype = "chart" if "chart_type" in model else "mechanism"
    fig, ax = plt.subplots(figsize=(FIG_W_IN, FIG_H_IN), dpi=args.dpi)
    fig.subplots_adjust(left=0, right=1, bottom=0, top=1)  # data coords == pixels
    if figtype == "mechanism":
        ax.set_xlim(0, CANVAS_W)
        ax.set_ylim(0, CANVAS_H)
        ax.invert_yaxis()  # SVG y grows downward; keep same visual orientation
        ax.set_aspect("equal")
        ax.axis("off")
        render_mechanism(ax, model)
    else:
        render_chart(ax, model)
    png_path = os.path.join(args.outdir, f"{args.name}.png")
    pdf_path = os.path.join(args.outdir, f"{args.name}.pdf")
    fig.savefig(png_path, dpi=args.dpi, facecolor="white")
    fig.savefig(pdf_path, facecolor="white")
    plt.close(fig)
    print(f"rendered {png_path} ({os.path.getsize(png_path)} bytes) "
          f"and {pdf_path} ({os.path.getsize(pdf_path)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
