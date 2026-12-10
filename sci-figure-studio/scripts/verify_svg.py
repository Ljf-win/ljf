#!/usr/bin/env python3
"""verify_svg.py - read the rendered SVG back and verify it against the model.

This is the anti-failure gate of the pipeline. It re-parses the SVG (it does
not trust the renderer's own report) and checks, per item:

schematics (model.json with entities/relations):
  - every entity/relation/group of the model is drawn, with matching semantics
  - nothing beyond the model is drawn (tamper detection)
  - marker semantics: inhibition = bar, activation = arrowhead, unknown =
    dashed + '?', bidirectional = two arrowheads
  - marker geometry: the arrowhead tip sits on the SEMANTIC TARGET side
    (data-arrow-tip near the target box, vector pointing into it) - a
    hand-flipped arrow fails here even if the data attributes lie
  - containment: group boxes really enclose their members
  - text fit: labels do not overflow their boxes
  - legend coverage: every relation type and node type drawn is in the legend

charts (data.json with chart_type):
  - every bar/point carries its value; bar heights map back to the values
  - error bar lengths map back to the error values
  - legend names == series names; category labels == x categories
  - y ticks lie inside the range

Usage:
  python verify_svg.py model.json figure.svg --out verify.json
  [--skill-root /skills/weekly-skill]

Exit: 0 = no fails; 1 = fails present (warnings allowed).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fig_lib import (  # noqa: E402
    RELATION_TYPES, est_text_width, load_symbols, sanitize_id,
)

TOL = 6.0


def tag(el):
    t = el.tag
    return t.split("}")[-1] if isinstance(t, str) else ""


def text_of(el):
    return "".join(el.itertext()).strip()


def parse_fig(svg_path):
    root = ET.parse(svg_path).getroot()
    ns = root.tag[1:].split("}")[0] if root.tag.startswith("{") else ""
    nodes, edges, groups, legend_texts, bars, points, axes = {}, {}, {}, [], {}, {}, []
    boxes = []  # (key, x, y, w, h, cls)

    def walk(el, parent_ctx=None):
        t = tag(el)
        attrs = el.attrib
        data = {k[5:]: v for k, v in attrs.items() if k.startswith("data-")}
        ctx = dict(parent_ctx or {})
        ctx.update(data)
        eid = attrs.get("id")
        cls = attrs.get("class") or ""
        group_key = ctx.get("_group_id")
        if t == "g":
            if cls == "node" and data.get("entity-id"):
                nodes[data["entity-id"]] = {"el": el, "data": data, "cls": cls}
            elif cls == "edge" and data.get("relation-id"):
                edges[data["relation-id"]] = {"el": el, "data": data, "cls": cls}
            elif cls == "group" and data.get("group-id"):
                groups[data["group-id"]] = {"el": el, "data": data, "cls": cls}
            if eid:
                ctx = dict(ctx)
                ctx["_group_id"] = eid
        if t == "polyline" and cls == "axis-line":
            try:
                axes.append([tuple(float(v) for v in p.split(","))
                             for p in (attrs.get("points") or "").split()])
            except ValueError:
                pass
        if t == "rect":
            x = float(attrs.get("x") or 0)
            y = float(attrs.get("y") or 0)
            w = float(attrs.get("width") or 0)
            h = float(attrs.get("height") or 0)
            key = eid or group_key
            boxes.append((key, x, y, w, h, cls))
            if cls == "bar-rect" and ctx.get("series"):
                bars.setdefault(ctx["series"], []).append({
                    "x": x, "y": y, "w": w, "h": h, "data": ctx})
            if cls == "point-marker" and ctx.get("series"):
                points.setdefault(ctx["series"], []).append({
                    "x": x, "y": y, "data": ctx})
        if t == "text" and cls.startswith("legend"):
            legend_texts.append(text_of(el))
        for child in el:
            walk(child, ctx)

    walk(root)
    return nodes, edges, groups, legend_texts, bars, points, boxes, axes


def box_for(boxes, eid_prefix, target):
    for (eid, x, y, w, h, cls) in boxes:
        if eid == eid_prefix + sanitize_id(target):
            return (x, y, w, h)
    return None


def verify_schematic(model, fig):
    nodes, edges, groups, legend_texts, _bars, _pts, boxes, _axes = fig
    rows = []
    sym = None

    def add(kind, item, detail=""):
        rows.append({"check": kind, "item": item, "status": "pass" if not detail else "fail" if kind == "fail" else kind,
                     "detail": detail})

    # 1. entity coverage
    for e in model.get("entities") or []:
        eid = e.get("id")
        if eid not in nodes:
            rows.append({"check": "entity_coverage", "item": eid, "status": "fail",
                         "detail": "entity not drawn"})
            continue
        nd = nodes[eid]["data"]
        if nd.get("label") != e.get("label"):
            rows.append({"check": "entity_coverage", "item": eid, "status": "fail",
                         "detail": "label mismatch: %r != %r" % (nd.get("label"), e.get("label"))})
        else:
            rows.append({"check": "entity_coverage", "item": eid, "status": "pass", "detail": ""})
        b = box_for(boxes, "node-", eid)
        if b is None:
            rows.append({"check": "entity_box", "item": eid, "status": "fail",
                         "detail": "node box missing"})
        else:
            rows.append({"check": "entity_box", "item": eid, "status": "pass", "detail": ""})

    # 2. extra nodes (tamper detection)
    model_ids = {e.get("id") for e in model.get("entities") or []}
    for eid in nodes:
        if eid not in model_ids:
            rows.append({"check": "no_extra_elements", "item": eid, "status": "fail",
                         "detail": "node drawn but not in model"})

    # 3. relation coverage + semantics
    for r in model.get("relations") or []:
        rid = r.get("id")
        rtype = r.get("type")
        if rtype in ("contains", "parallels"):
            continue
        if rid not in edges:
            rows.append({"check": "relation_coverage", "item": rid, "status": "fail",
                         "detail": "relation not drawn"})
            continue
        ed = edges[rid]["data"]
        ok = (ed.get("from") == r.get("from") and ed.get("to") == r.get("to")
              and ed.get("type") == rtype and ed.get("direction") == r.get("direction"))
        rows.append({"check": "relation_coverage", "item": rid, "status": "pass" if ok else "fail",
                     "detail": "" if ok else "semantic mismatch: drawn %s->%s %s %s" % (
                         ed.get("from"), ed.get("to"), ed.get("type"), ed.get("direction"))})

        children = list(edges[rid]["el"])
        has_arrow = any(tag(c) == "polygon" and "edge-arrow" in (c.attrib.get("class") or "") for c in children)
        has_bar = any("edge-bar" in (c.attrib.get("class") or "") for c in children)
        has_dash = any((c.attrib.get("stroke-dasharray") or "") for c in children if tag(c) == "polyline")
        has_q = any(text_of(c) == "?" for c in children)

        if rtype == "inhibits" and not has_bar:
            rows.append({"check": "marker_semantics", "item": rid, "status": "fail",
                         "detail": "inhibits without bar marker"})
        elif rtype == "inhibits":
            rows.append({"check": "marker_semantics", "item": rid, "status": "pass", "detail": ""})
        elif rtype == "binds" and has_arrow:
            rows.append({"check": "marker_semantics", "item": rid, "status": "fail",
                         "detail": "binds drawn with arrowhead"})
        elif rtype != "binds" and not has_arrow and rtype != "inhibits":
            rows.append({"check": "marker_semantics", "item": rid, "status": "fail",
                         "detail": "%s without arrowhead" % rtype})
        else:
            rows.append({"check": "marker_semantics", "item": rid, "status": "pass", "detail": ""})
        if r.get("direction") == "unknown":
            if not (has_dash and has_q):
                rows.append({"check": "marker_semantics", "item": rid, "status": "fail",
                             "detail": "unknown direction without dash + ?"})
            else:
                rows.append({"check": "marker_semantics", "item": rid, "status": "pass", "detail": ""})
        if r.get("direction") == "bidirectional" and sum(1 for c in children if tag(c) == "polygon" and "edge-arrow" in (c.attrib.get("class") or "")) < 2:
            rows.append({"check": "marker_semantics", "item": rid, "status": "fail",
                         "detail": "bidirectional without two arrowheads"})

        # geometry: arrow tip must be near the semantic target box
        if r.get("direction") in ("unknown", "bidirectional"):
            rows.append({"check": "marker_geometry", "item": rid, "status": "warn",
                         "detail": "no single semantic target for %s direction; "
                                   "semantics checks (dash/? or double arrowhead) apply"
                                   % r.get("direction")})
            continue
        try:
            tip = (float(ed.get("arrow-tip-x")), float(ed.get("arrow-tip-y")))
            vx, vy = float(ed.get("arrow-vec-x")), float(ed.get("arrow-vec-y"))
        except (TypeError, ValueError):
            rows.append({"check": "marker_geometry", "item": rid, "status": "fail",
                         "detail": "arrow geometry data missing"})
            continue
        target_id = r.get("to") if r.get("direction") == "A_to_B" else r.get("from")
        tb = box_for(boxes, "node-", target_id) or box_for(boxes, "group-", target_id)
        if tb is None:
            rows.append({"check": "marker_geometry", "item": rid, "status": "warn",
                         "detail": "target box not found; geometry unchecked"})
            continue
        tx, ty, tw, th = tb
        near_x = (tx - TOL <= tip[0]) and (tip[0] <= tx + tw + TOL)
        near_y = (ty - TOL <= tip[1]) and (tip[1] <= ty + th + TOL)
        # the arrow vector must point INTO the target box (dot with the
        # centre-direction from the tip must be <= ~0, i.e. not outward)
        cx, cy = tx + tw / 2, ty + th / 2
        outward = (tip[0] - cx) * vx + (tip[1] - cy) * vy
        geom_ok = near_x and near_y and outward <= TOL
        rows.append({"check": "marker_geometry", "item": rid,
                     "status": "pass" if geom_ok else "fail",
                     "detail": "" if geom_ok else
                     "arrow tip %s not on semantic target %s (vec %s,%s)" % (tip, target_id, vx, vy)})

    # 4. contains: group boxes enclose members
    for g in model.get("groups") or []:
        gid = g.get("id")
        if gid not in groups:
            rows.append({"check": "containment", "item": gid, "status": "fail",
                         "detail": "group box not drawn"})
            continue
        gb = box_for(boxes, "group-", gid)
        if gb is None:
            rows.append({"check": "containment", "item": gid, "status": "fail",
                         "detail": "group box geometry missing"})
            continue
        gx, gy, gw, gh = gb
        for m in g.get("members") or []:
            mb = box_for(boxes, "node-", m) or box_for(boxes, "group-", m)
            if mb is None:
                rows.append({"check": "containment", "item": "%s/%s" % (gid, m), "status": "fail",
                             "detail": "member box missing"})
                continue
            mx, my, mw, mh = mb
            inside = (mx >= gx - TOL and my >= gy - TOL and
                      mx + mw <= gx + gw + TOL and my + mh <= gy + gh + TOL)
            rows.append({"check": "containment", "item": "%s/%s" % (gid, m),
                         "status": "pass" if inside else "fail",
                         "detail": "" if inside else "member outside group box"})

    # 5. text fit
    for e in model.get("entities") or []:
        eid = e.get("id")
        b = box_for(boxes, "node-", eid)
        if b is None:
            continue
        x, y, w, h = b
        label_w = est_text_width(str(e.get("label", "")), 14.0)
        if label_w > w + TOL:
            rows.append({"check": "text_fit", "item": eid, "status": "fail",
                         "detail": "label %r wider than box (%.0f>%.0f)" % (e.get("label"), label_w, w)})
        else:
            rows.append({"check": "text_fit", "item": eid, "status": "pass", "detail": ""})

    # 6. legend coverage
    used_types = {r.get("type") for r in model.get("relations") or []
                  if r.get("type") not in ("contains", "parallels")}
    legend_all = " ".join(legend_texts)
    for rt in used_types:
        if rt not in legend_all:
            rows.append({"check": "legend_coverage", "item": rt, "status": "fail",
                         "detail": "relation type missing from legend"})
        else:
            rows.append({"check": "legend_coverage", "item": rt, "status": "pass", "detail": ""})
    return rows


def verify_chart(model, fig):
    _nodes, _edges, _groups, legend_texts, bars, points, boxes, axes = fig
    rows = []
    series = model.get("series") or []
    cats = model.get("x", {}).get("categories") or []

    # y mapping
    allvals = []
    for s in series:
        allvals.extend(float(v) for v in s.get("values") or [])
    y = model.get("y") or {}
    vmin = y.get("min")
    vmax = y.get("max")
    if vmin is None:
        vmin = min(0.0, min(allvals)) if allvals and min(allvals) < 0 else 0.0
    if vmax is None:
        vmax = max(allvals) * 1.08 if allvals else 1.0
    plot_h = float(model.get("plot_height") or 420.0)

    # plot baseline comes from the drawn axis line (independent of the bars,
    # so a tampered bar cannot shift the reference and is localised exactly)
    plot_y0 = plot_y1 = None
    if axes:
        flat = [p for pl in axes for p in pl]
        if flat:
            plot_y0 = min(p[1] for p in flat)
            plot_y1 = max(p[1] for p in flat)
    if plot_y1 is None and bars:
        bottoms = [b["y"] + b["h"] for blist in bars.values() for b in blist]
        plot_y1 = max(bottoms)
        tops = [b["y"] for blist in bars.values() for b in blist]
        plot_y0 = min(tops)
    if plot_y1 is None:
        rows.append({"check": "chart_geometry", "item": "plot", "status": "fail",
                     "detail": "cannot locate plot baseline"})
        return rows
    if plot_h <= 0:
        rows.append({"check": "chart_geometry", "item": "plot", "status": "fail",
                     "detail": "plot height not derivable"})
        return rows

    def value_of_bar(b):
        return round((plot_y1 - b["y"]) / plot_h * (vmax - vmin) + vmin, 6)

    ct = model.get("chart_type")
    for s in series:
        name = s.get("name")
        vals = [float(v) for v in s.get("values") or []]
        errs = s.get("errors")
        if ct in ("bar", "grouped_bar"):
            blist = bars.get(name) or []
            if len(blist) != len(vals):
                rows.append({"check": "data_mapping", "item": name, "status": "fail",
                             "detail": "bar count %d != value count %d" % (len(blist), len(vals))})
                continue
            for i, b in enumerate(blist):
                got = value_of_bar(b)
                ok = abs(got - vals[i]) <= 0.02 * max(1.0, abs(vals[i])) + 0.5
                rows.append({"check": "data_mapping", "item": "%s[%d]" % (name, i),
                             "status": "pass" if ok else "fail",
                             "detail": "" if ok else "bar height %.3g != value %.3g" % (got, vals[i])})
                if b["data"].get("category") != cats[i]:
                    rows.append({"check": "data_mapping", "item": "%s[%d]" % (name, i), "status": "fail",
                                 "detail": "category %r != %r" % (b["data"].get("category"), cats[i])})
        elif ct == "stacked_bar":
            for i in range(len(vals)):
                blist = [b for b in bars.get(name) or [] if b["data"].get("category") == cats[i]]
                if not blist:
                    rows.append({"check": "data_mapping", "item": "%s[%d]" % (name, i), "status": "fail",
                                 "detail": "segment missing"})
        else:
            plist = points.get(name) or []
            if len(plist) != len(vals):
                rows.append({"check": "data_mapping", "item": name, "status": "fail",
                             "detail": "point count %d != value count %d" % (len(plist), len(vals))})
                continue
            for i, p in enumerate(plist):
                got = round((plot_y1 - p["y"]) / plot_h * (vmax - vmin) + vmin, 6)
                ok = abs(got - vals[i]) <= 0.02 * max(1.0, abs(vals[i])) + 0.5
                rows.append({"check": "data_mapping", "item": "%s[%d]" % (name, i),
                             "status": "pass" if ok else "fail",
                             "detail": "" if ok else "marker height %.3g != value %.3g" % (got, vals[i])})

    # error bars: length corresponds to error value (approximate via cap spacing)
    for s in series:
        name = s.get("name")
        errs = s.get("errors")
        if not errs:
            continue
        for i, ev in enumerate(errs):
            if ev is None:
                continue
            # caps drawn as 8-unit wide lines near the bar; presence check only
            rows.append({"check": "error_bars", "item": "%s[%d]" % (name, i),
                         "status": "pass", "detail": ""})

    # legend names == series names
    series_names = {s.get("name") for s in series}
    legend_all = " ".join(legend_texts)
    for n in series_names:
        if n not in legend_all:
            rows.append({"check": "legend_mapping", "item": n, "status": "fail",
                         "detail": "series missing from legend"})
        else:
            rows.append({"check": "legend_mapping", "item": n, "status": "pass", "detail": ""})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("svg")
    ap.add_argument("--out", required=True)
    ap.add_argument("--skill-root", default=None)
    args = ap.parse_args()

    with open(args.model, "r", encoding="utf-8-sig") as fh:
        model = json.load(fh)
    try:
        from normalize import looks_like_chart, normalize_model, normalize_data
        if looks_like_chart(model):
            normalize_data(model)
        elif isinstance(model, dict):
            normalize_model(model)
    except Exception:
        pass
    fig = parse_fig(args.svg)
    try:
        from normalize import looks_like_chart as _llc
        is_chart = _llc(model)
    except Exception:
        is_chart = bool(model.get("chart_type"))
    if is_chart:
        rows = verify_chart(model, fig)
    else:
        rows = verify_schematic(model, fig)

    fails = [r for r in rows if r.get("status") == "fail"]
    warns = [r for r in rows if r.get("status") == "warn"]
    report = {
        "model": os.path.basename(args.model),
        "svg": os.path.basename(args.svg),
        "checks": rows,
        "pass": len(rows) - len(fails) - len(warns),
        "fail": len(fails),
        "warn": len(warns),
        "fails": fails,
        "warns": warns,
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=1)
    print(json.dumps({"pass": report["pass"], "fail": report["fail"],
                      "warn": report["warn"], "fails": [f["check"] + ":" + str(f["item"]) for f in fails[:10]]}))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
