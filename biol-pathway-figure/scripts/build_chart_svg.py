#!/usr/bin/env python3
"""build_chart_svg.py — deterministic layered SVG builder for data charts.

Consumes chart_model.json (series + categories + real values + units + per-point
source locators). Values must come from actual data files, never read off a
rendered image; every bar/point carries data-evid="locator|value".

Usage: python3 build_chart_svg.py --model chart_model.json --out chart.svg
"""
import argparse
import json
import os
import sys

W, H = 1600, 1000
FONT = "DejaVu Sans, Noto Sans CJK SC, WenQuanYi Zen Hei, sans-serif"
PALETTE = ["#56B4E9", "#E69F00", "#009E73", "#CC79A7", "#D55E00", "#F0E442"]
MARGIN_L, MARGIN_R, MARGIN_T, MARGIN_B = 110, 40, 90, 120
PLOT_W, PLOT_H = W - MARGIN_L - MARGIN_R, H - MARGIN_T - MARGIN_B


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def nice_ticks(vmin, vmax, n=6):
    if vmin == vmax:
        return [vmin]
    import math
    step = (vmax - vmin) / n
    mag = 10 ** math.floor(math.log10(step))
    for m in (1, 2, 5, 10):
        if step / mag <= m:
            step = m * mag
            break
    start = math.ceil(vmin / step) * step
    ticks = []
    v = start
    while v <= vmax + 1e-9:
        ticks.append(v)
        v += step
    return ticks


def fmt(v):
    if abs(v) >= 1000 or (abs(v) < 0.01 and v != 0):
        return f"{v:.2e}"
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return f"{v:.3g}"


def build(args):
    with open(args.model, "r", encoding="utf-8-sig") as f:
        m = json.load(f)
    ctype = m.get("chart_type", "bar")
    cats = m.get("categories", [])
    series = m.get("series", [])
    ymin = m.get("y_min")
    ymax = m.get("y_max")
    if ymin is None or ymax is None:
        vals = [v for s in series for v in s.get("values", [])]
        ymin = min(vals + [0]) if vals else 0
        ymax = max(vals + [1]) if vals else 1
    pad = (ymax - ymin) * 0.08 if ymax > ymin else 1
    ymin_d, ymax_d = ymin - pad, ymax + pad
    if ymin_d > 0 and m.get("zero_anchor", True):
        ymin_d = min(ymin_d, 0)
    ticks = nice_ticks(ymin_d, ymax_d)

    def ypx(v):
        return MARGIN_T + PLOT_H * (1 - (v - ymin_d) / (ymax_d - ymin_d))

    ncat = len(cats)
    slot = PLOT_W / max(1, ncat)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
             f'viewBox="0 0 {W} {H}" font-family="{FONT}">',
             f"<title>{esc(m.get('title', 'Data chart'))}</title>",
             "<desc>Layered editable chart; per-point data-evid carries "
             "source locator | value. Regenerate with build_chart_svg.py.</desc>"]

    # axes
    parts.append('<g id="layer-axes">')
    parts.append(f'<line x1="{MARGIN_L}" y1="{MARGIN_T}" x2="{MARGIN_L}" '
                 f'y2="{MARGIN_T + PLOT_H}" stroke="#333" stroke-width="1.5"/>')
    parts.append(f'<line x1="{MARGIN_L}" y1="{MARGIN_T + PLOT_H}" '
                 f'x2="{MARGIN_L + PLOT_W}" y2="{MARGIN_T + PLOT_H}" '
                 f'stroke="#333" stroke-width="1.5"/>')
    for t in ticks:
        y = ypx(t)
        parts.append(f'<line x1="{MARGIN_L - 6}" y1="{y:.1f}" x2="{MARGIN_L}" '
                     f'y2="{y:.1f}" stroke="#333" stroke-width="1"/>')
        parts.append(f'<text x="{MARGIN_L - 10}" y="{y + 4:.1f}" text-anchor="end" '
                     f'font-size="13" fill="#222">{fmt(t)}</text>')
        parts.append(f'<line x1="{MARGIN_L}" y1="{y:.1f}" x2="{MARGIN_L + PLOT_W}" '
                     f'y2="{y:.1f}" stroke="#DDD" stroke-width="1"/>')
    parts.append(f'<text x="{W/2}" y="{H - 40}" text-anchor="middle" font-size="15" '
                 f'fill="#222">{esc(m.get("x_axis_label", ""))}</text>')
    parts.append(f'<g transform="rotate(-90 {MARGIN_L - 62} {H/2})">'
                 f'<text x="{MARGIN_L - 62}" y="{H/2}" text-anchor="middle" font-size="15" '
                 f'fill="#222">{esc(m.get("y_axis_label", ""))}</text></g>')
    parts.append("</g>")

    # series
    parts.append('<g id="layer-data">')
    nser = len(series)
    bw = (slot * 0.72) / max(1, nser)
    for si, s in enumerate(series):
        color = s.get("color") or PALETTE[si % len(PALETTE)]
        name = esc(s.get("name", f"series{si}"))
        vals = s.get("values", [])
        errs = s.get("errors") or [None] * len(vals)
        if ctype in ("line", "scatter"):
            pts = []
            for ci, v in enumerate(vals):
                x = MARGIN_L + slot * (ci + 0.5)
                y = ypx(v)
                pts.append(f"{x:.1f},{y:.1f}")
                evid = (s.get("point_evidence") or {}).get(str(ci)) or {}
                evid_attr = f' data-evid="{esc(evid.get("locator",""))}|{esc(str(evid.get("value", v)))}"' if evid.get("locator") else ""
                if ctype == "line":
                    if ci:
                        parts.append(f'<line x1="{px:.1f}" y1="{py:.1f}" x2="{x:.1f}" '
                                     f'y2="{y:.1f}" stroke="{esc(color)}" stroke-width="2.5"'
                                     f'{evid_attr}/>')
                    parts.append(f'<circle id="pt-{esc(s.get("id", name))}-{ci}" cx="{x:.1f}" '
                                 f'cy="{y:.1f}" r="5" fill="{esc(color)}"{evid_attr}/>')
                else:
                    parts.append(f'<circle id="pt-{esc(s.get("id", name))}-{ci}" cx="{x:.1f}" '
                                 f'cy="{y:.1f}" r="6" fill="{esc(color)}"{evid_attr}/>')
                if errs[ci] is not None:
                    e = float(errs[ci])
                    parts.append(f'<line x1="{x:.1f}" y1="{ypx(v - e):.1f}" x2="{x:.1f}" '
                                 f'y2="{ypx(v + e):.1f}" stroke="#222" stroke-width="1.4"/>')
                px, py = x, y
        else:  # bar
            for ci, v in enumerate(vals):
                x = MARGIN_L + slot * ci + slot * 0.14 + si * bw
                y = ypx(v)
                hgt = MARGIN_T + PLOT_H - y
                evid = (s.get("point_evidence") or {}).get(str(ci)) or {}
                evid_attr = f' data-evid="{esc(evid.get("locator",""))}|{esc(str(evid.get("value", v)))}"' if evid.get("locator") else ""
                parts.append(f'<rect id="bar-{esc(s.get("id", name))}-{ci}" x="{x:.1f}" '
                             f'y="{y:.1f}" width="{bw * 0.85:.1f}" height="{hgt:.1f}" '
                             f'fill="{esc(color)}" stroke="#000" stroke-width="0.8"{evid_attr}/>')
                parts.append(f'<text x="{x + bw * 0.42:.1f}" y="{y - 6:.1f}" '
                             f'text-anchor="middle" font-size="12" fill="#222">{fmt(v)}</text>')
                if errs[ci] is not None:
                    e = float(errs[ci])
                    parts.append(f'<line x1="{x + bw * 0.42:.1f}" y1="{ypx(v - e):.1f}" '
                                 f'x2="{x + bw * 0.42:.1f}" y2="{ypx(v + e):.1f}" '
                                 f'stroke="#222" stroke-width="1.4"/>')
    for ci, c in enumerate(cats):
        x = MARGIN_L + slot * (ci + 0.5)
        parts.append(f'<text x="{x:.1f}" y="{MARGIN_T + PLOT_H + 26}" text-anchor="middle" '
                     f'font-size="14" fill="#222">{esc(c)}</text>')
    parts.append("</g>")

    # legend
    parts.append('<g id="layer-legend">')
    lx, ly = MARGIN_L, 52
    for si, s in enumerate(series):
        color = s.get("color") or PALETTE[si % len(PALETTE)]
        parts.append(f'<rect x="{lx}" y="{ly}" width="18" height="14" fill="{esc(color)}" '
                     f'stroke="#000" stroke-width="0.8"/>')
        parts.append(f'<text x="{lx + 26}" y="{ly + 12}" font-size="14" fill="#222">'
                     f'{esc(s.get("name", f"series{si}"))}</text>')
        lx += 40 + len(s.get("name", "")) * 9 + 26
    if m.get("unit_note"):
        parts.append(f'<text x="{MARGIN_L}" y="{H - 76}" font-size="13" fill="#555">'
                     f'Unit: {esc(m["unit_note"])}</text>')
    parts.append("</g>")
    parts.append('<g id="layer-notes">')
    title = m.get("title")
    if title:
        parts.append(f'<text id="fig-title" x="{W / 2:.0f}" y="30" text-anchor="middle" '
                     f'font-size="20" font-weight="bold" fill="#111">{esc(title[:140])}</text>')
    cited = []
    for s in series:
        for p in (s.get("point_evidence") or {}).values():
            loc = p.get("locator")
            if loc:
                fpart = loc.split("#", 1)[0].strip()
                if fpart and fpart not in cited:
                    cited.append(fpart)
    if cited:
        parts.append(f'<text id="note-sources" x="{W - 10}" y="{H - 14}" text-anchor="end" '
                     f'font-size="11" fill="#777">sources: {esc("; ".join(cited[:8]))}</text>')
    parts.append(f'<text id="note-source" x="10" y="{H - 14}" font-size="11" fill="#777">'
                 f'{esc(m.get("note", "Editable source; per-point data-evid in layer-data."))}</text>')
    parts.append("</g>")
    parts.append("</svg>")
    out = "\n".join(parts)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(out)
    print(f"built {args.out} ({os.path.getsize(args.out)} bytes)")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    if not os.path.exists(args.model):
        print(f"ERROR: model not found: {args.model}", file=sys.stderr)
        return 2
    return build(args)


if __name__ == "__main__":
    sys.exit(main())
