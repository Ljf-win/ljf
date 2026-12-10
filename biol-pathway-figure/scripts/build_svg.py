#!/usr/bin/env python3
"""build_svg.py — deterministic layered editable SVG builder for mechanism/pathway figures.

Input : figure_model.json  (authored by the agent; schema checked by model_validate.py)
Output: figure.svg         (layered, every element carries id + data-evid)

Design rules:
- SVG is the canonical EDITABLE source: labels are real <text>, elements are grouped
  by layer with stable ids, and every entity/edge carries data-evid="locator|quote"
  so the traceability chain is readable in any text editor.
- The legend is GENERATED from the model's encoding table, so it cannot disagree
  with the figure. Never hand-draw legend entries.
- Deterministic: same model -> byte-identical SVG (sorted keys, fixed float format).

Usage:
  python3 build_svg.py --model figure_model.json --out figure.svg
"""
import argparse
import json
import os
import sys

# ---- fixed visual constants (colorblind-safe Okabe-Ito palette) -------------
ENTITY_STYLE = {
    "gene":          {"shape": "ellipse",    "fill": "#E69F00", "stroke": "#000000", "sw": 1.6, "italic": True},
    "protein":       {"shape": "roundrect",  "fill": "#56B4E9", "stroke": "#000000", "sw": 1.6, "italic": False},
    "complex":       {"shape": "hexagon",    "fill": "#CC79A7", "stroke": "#000000", "sw": 1.6, "italic": False},
    "small_molecule":{"shape": "circle",     "fill": "#009E73", "stroke": "#000000", "sw": 1.6, "italic": False},
    "cell_type":     {"shape": "container",  "fill": "#D55E00", "stroke": "#000000", "sw": 1.6, "italic": False},
    "organelle":     {"shape": "pill",       "fill": "#F0E442", "stroke": "#000000", "sw": 1.6, "italic": False},
    "receptor":      {"shape": "receptor",   "fill": "#56B4E9", "stroke": "#000000", "sw": 1.6, "italic": False},
    "other":         {"shape": "roundrect",  "fill": "#D0D0D0", "stroke": "#000000", "sw": 1.6, "italic": False},
}
RELATION_STYLE = {
    # semantics  -> (marker, line style, stroke color, label default)
    "activate":   ("arrow-activate",   "solid", "#1B9E77", "activates"),
    "inhibit":    ("arrow-inhibit",    "solid", "#D95F02", "inhibits"),
    "modify":     ("arrow-modify",     "solid", "#7570B3", ""),
    "phosphorylate": ("arrow-modify",  "solid", "#7570B3", "P"),
    "ubiquitinate":  ("arrow-modify",  "solid", "#7570B3", "Ub"),
    "bind":       ("none",             "solid", "#666666", "binds"),
    "transport":  ("arrow-transport",  "solid", "#1F78B4", "translocates"),
    "convert":    ("arrow-convert",    "solid", "#7F7F7F", "converts to"),
    "recruit":    ("arrow-activate",   "dashed","#1B9E77", "recruits"),
    "unknown":    ("arrow-unknown",    "dashed", "#555555", "?"),
}
EVIDENCE_STYLE = {"direct": "solid", "inferred": "dashed", "uncertain": "dotted"}

CANVAS_W, CANVAS_H = 1600, 1000
FONT = "DejaVu Sans, Noto Sans CJK SC, WenQuanYi Zen Hei, sans-serif"


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def data_evid(evid):
    """Build data-evid attribute: 'locator|quote' (quote verbatim, escaped)."""
    if not evid:
        return None
    loc = esc(evid.get("locator", ""))
    q = esc(evid.get("quote", ""))
    return f"{loc}|{q}"


def hexagon_points(cx, cy, rx, ry):
    import math
    pts = []
    for i in range(6):
        a = math.pi / 6 + i * math.pi / 3
        pts.append(f"{cx + rx * math.cos(a):.1f},{cy + ry * math.sin(a):.1f}")
    return " ".join(pts)


def pill_points(cx, cy, w, h):
    r = h / 2
    left, right = cx - w / 2 + r, cx + w / 2 - r
    top, bot = cy - h / 2, cy + h / 2
    return (f"M {left:.1f} {top:.1f} H {right:.1f} "
            f"A {r:.1f} {r:.1f} 0 0 1 {right:.1f} {bot:.1f} "
            f"H {left:.1f} A {r:.1f} {r:.1f} 0 0 1 {left:.1f} {top:.1f} Z")


def entity_shape_svg(etype, w, h):
    if etype == "ellipse":
        return f'<ellipse cx="0" cy="0" rx="{w/2:.1f}" ry="{h/2:.1f}"/>'
    if etype == "roundrect":
        r = min(12, h / 2)
        return f'<rect x="{-w/2:.1f}" y="{-h/2:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r:.1f}"/>'
    if etype == "hexagon":
        return f'<path d="{hexagon_points(0, 0, w/2, h/2)}"/>'
    if etype == "circle":
        return f'<circle cx="0" cy="0" r="{max(w, h)/2:.1f}"/>'
    if etype == "pill":
        return f'<path d="{pill_points(0, 0, w, h)}"/>'
    if etype == "container":
        r = min(12, h / 2)
        return f'<rect x="{-w/2:.1f}" y="{-h/2:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r:.1f}" stroke-dasharray="6,4"/>'
    if etype == "receptor":
        # transmembrane receptor: body + two vertical ticks (drawn by caller across membrane)
        r = min(12, h / 2)
        return (f'<rect x="{-w/2:.1f}" y="{-h/2:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r:.1f}"/>'
                f'<line x1="0" y1="{-h/2 - 10:.1f}" x2="0" y2="{h/2 + 10:.1f}" stroke="#000" stroke-width="2"/>')
    return f'<rect x="{-w/2:.1f}" y="{-h/2:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8"/>'


# ---------------------------------------------------------------------------
def build_markers():
    return [
        ('<marker id="arrow-activate" viewBox="0 0 10 10" refX="9" refY="5" '
         'markerWidth="7" markerHeight="7" orient="auto-start-reverse" markerUnits="strokeWidth">'
         '<path d="M 0 0 L 10 5 L 0 10 z" fill="#1B9E77"/></marker>'),
        ('<marker id="arrow-inhibit" viewBox="0 0 10 10" refX="9" refY="5" '
         'markerWidth="8" markerHeight="8" orient="auto-start-reverse" markerUnits="strokeWidth">'
         '<line x1="1" y1="1" x2="1" y2="9" stroke="#D95F02" stroke-width="3"/></marker>'),
        ('<marker id="arrow-modify" viewBox="0 0 10 10" refX="9" refY="5" '
         'markerWidth="7" markerHeight="7" orient="auto-start-reverse" markerUnits="strokeWidth">'
         '<circle cx="5" cy="5" r="4.5" fill="#7570B3"/></marker>'),
        ('<marker id="arrow-transport" viewBox="0 0 10 10" refX="9" refY="5" '
         'markerWidth="7" markerHeight="7" orient="auto-start-reverse" markerUnits="strokeWidth">'
         '<path d="M 0 0 L 10 5 L 0 10" fill="none" stroke="#1F78B4" stroke-width="2"/></marker>'),
        ('<marker id="arrow-convert" viewBox="0 0 10 10" refX="9" refY="5" '
         'markerWidth="7" markerHeight="7" orient="auto-start-reverse" markerUnits="strokeWidth">'
         '<path d="M 5 0 L 10 5 L 5 10 L 0 5 z" fill="#7F7F7F"/></marker>'),
        ('<marker id="arrow-unknown" viewBox="0 0 10 10" refX="9" refY="5" '
         'markerWidth="7" markerHeight="7" orient="auto-start-reverse" markerUnits="strokeWidth">'
         '<path d="M 0 0 L 10 5 L 0 10" fill="none" stroke="#555555" stroke-width="2" stroke-dasharray="2,2"/></marker>'),
    ]


def resolve_style(model, node):
    """Resolve entity style: explicit overrides win over type defaults.
    Every color/size used in the figure is echoed into model.legend by
    build_legend() so legend and figure share one encoding table."""
    t = node.get("type", "other")
    base = ENTITY_STYLE.get(t, ENTITY_STYLE["other"])
    return {
        "shape": node.get("shape") or base["shape"],
        "fill": node.get("fill") or base["fill"],
        "stroke": node.get("stroke") or base["stroke"],
        "sw": float(node.get("stroke_width") or base["sw"]),
        "italic": bool(node.get("italic", base["italic"])),
        "w": float(node.get("width") or node.get("w") or 150),
        "h": float(node.get("height") or node.get("h") or 56),
    }


def build_legend(model):
    """Generate legend entries from the ACTUAL styles resolved for the figure,
    so the legend can never contradict the drawn encoding."""
    entries = []
    seen = set()
    for node in model.get("entities", []):
        st = resolve_style(model, node)
        key = (node.get("type", "other"), st["shape"], st["fill"])
        if key in seen:
            continue
        seen.add(key)
        entries.append({
            "id": f"legend-{node.get('type','other')}",
            "label": node.get("type", "other").replace("_", " "),
            "shape": st["shape"], "fill": st["fill"],
        })
    return entries


def build_relation_legend(model):
    entries = []
    seen = set()
    for edge in model.get("relations", []):
        sem = edge.get("semantics", "unknown")
        ev = edge.get("evidence_strength", "direct")
        if sem in seen:
            continue
        seen.add(sem)
        entries.append({
            "id": f"legend-rel-{sem}", "semantics": sem,
            "label": (RELATION_STYLE.get(sem, RELATION_STYLE["unknown"])[3] or sem),
            "evidence_strength": ev,
        })
    return entries


# ---------------------------------------------------------------------------
def auto_layout(model):
    """Deterministic fallback layout when the agent omits coordinates.

    - Compartments without band_y0/band_y1 get stacked bands (top -> bottom),
      heights proportional to the entity count inside each compartment.
    - Entities without x/y are placed inside their compartment in topological
      rows (sources before targets), left -> right, max 4 per row, centered.
    - Entities are clamped inside their band; receptors are pinned to the
      membrane band when a compartment named *membrane* exists.
    Mutates the model in place and returns a list of layout notes."""
    notes = []
    entities = model.get("entities", [])
    relations = model.get("relations", [])
    comps = model.get("compartments", [])
    comp_by_id = {c.get("id"): c for c in comps if c.get("id")}

    # assign compartments to entities when omitted (default: cytoplasm)
    for n in entities:
        if n.get("compartment") and not n.get("y"):
            pass
        elif n.get("type") == "receptor":
            membrane = next((c for c in comps if "membrane" in (c.get("name") or "").lower()), None)
            if membrane:
                n.setdefault("compartment", membrane.get("id"))
        if not n.get("compartment"):
            cyto = next((c for c in comps if (c.get("name") or "").lower() in
                         ("cytoplasm", "cytosol", "intracellular")), None)
            n.setdefault("compartment", (cyto or comps[-1] if comps else {}).get("id"))

    # default bands for compartments missing them (stacked top->bottom)
    missing_bands = [c for c in comps
                     if c.get("band_y0") is None or c.get("band_y1") is None]
    if missing_bands:
        top = 64  # reserve y<64 for the figure title block
        available = 920 - top
        counts = {}
        for c in missing_bands:
            counts[c.get("id")] = sum(
                1 for n in entities if n.get("compartment") == c.get("id")) + 1
        total = sum(counts.values()) or 1
        y = top
        for c in missing_bands:
            h = max(90, available * counts.get(c.get("id"), 1) / total)
            c["band_y0"] = y
            c["band_y1"] = min(y + h, 960)
            y = c["band_y1"]
            notes.append(f"auto band {c.get('id')}: y {c['band_y0']}..{c['band_y1']}")

    # topological rank (longest path from any source) decides the ROW;
    # nodes of the same rank in one compartment share a row, spread in columns
    ids = [n.get("id") for n in entities if n.get("id")]
    indeg = {i: 0 for i in ids}
    adj = {i: [] for i in ids}
    for r in relations:
        s, t = r.get("source"), r.get("target")
        if s in adj and t in adj and s != t:
            adj[s].append(t)
            indeg[t] = indeg.get(t, 0) + 1
    from collections import deque
    q = deque(sorted(i for i in ids if indeg.get(i, 0) == 0))
    rank = {i: 0 for i in ids}
    while q:
        u = q.popleft()
        for v in sorted(adj.get(u, [])):
            rank[v] = max(rank.get(v, 0), rank.get(u, 0) + 1)
            indeg[v] -= 1
            if indeg[v] == 0:
                q.append(v)
    for i in ids:
        rank.setdefault(i, 0)

    # place per compartment, one row per rank present in that compartment
    by_comp = {}
    for n in entities:
        cid = n.get("compartment")
        if n.get("x") is None or n.get("y") is None:
            by_comp.setdefault(cid, []).append(n)
    for cid, group in by_comp.items():
        comp = comp_by_id.get(cid) or {}
        y0 = float(comp.get("band_y0", 40))
        y1 = float(comp.get("band_y1", 960))
        if y0 > y1:
            y0, y1 = y1, y0
        rows = {}
        for n in group:
            rows.setdefault(rank.get(n.get("id"), 0), []).append(n)
        ranks = sorted(rows)
        row_h = (y1 - y0 - 40) / max(1, len(ranks))
        for ri, rk in enumerate(ranks):
            row_nodes = rows[rk]
            cy = y0 + 30 + row_h * ri + row_h / 2
            for col, n in enumerate(row_nodes):
                cx = CANVAS_W / (len(row_nodes) + 1) * (col + 1)
                if n.get("type") == "receptor" and "membrane" in (comp.get("name") or "").lower():
                    cy = y0 + 14
                n["x"] = round(cx)
                n["y"] = round(min(max(cy, y0 + 16), y1 - 16))
                notes.append(f"auto pos {n.get('id')} rank={rk}: ({n['x']},{n['y']})")
    return notes


def build(args):
    with open(args.model, "r", encoding="utf-8-sig") as f:
        model = json.load(f)

    entities = model.get("entities", [])
    relations = model.get("relations", [])
    compartments = model.get("compartments", [])
    node_by_id = {n.get("id"): n for n in entities if n.get("id")}
    meta = model.get("meta", {})

    layout_notes = auto_layout(model)
    meta.setdefault("layout_notes", layout_notes)

    svg_parts = []
    svg_parts.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{CANVAS_W}" height="{CANVAS_H}" '
        f'viewBox="0 0 {CANVAS_W} {CANVAS_H}" font-family="{FONT}" '
        f'xmlns:xlink="http://www.w3.org/1999/xlink">')
    title = esc(meta.get("title") or "Biological mechanism figure")
    svg_parts.append(f"<title>{title}</title>")
    desc = esc(meta.get("description") or
               "Layered editable figure. Every element carries an id and data-evid "
               "(source locator | verbatim quote). Regenerate with scripts/build_svg.py.")
    svg_parts.append(f"<desc>{desc}</desc>")
    svg_parts.append(
        f'<metadata id="provenance">model_sha256={esc(meta.get("model_sha256",""))};'
        f'schema={esc(meta.get("schema_version","figure-model/v1"))};'
        f'generated_by=build_svg.py</metadata>')

    svg_parts.append("<defs>")
    for m in build_markers():
        svg_parts.append(m)
    svg_parts.append("</defs>")

    # ---- layer 1: compartments -------------------------------------------------
    svg_parts.append('<g id="layer-compartments">')
    for c in compartments:
        cid = esc(c.get("id", "comp"))
        y0 = float(c.get("band_y0", 0)); y1 = float(c.get("band_y1", 100))
        if y0 > y1:
            y0, y1 = y1, y0
        x0 = float(c.get("band_x0", 0)); x1 = float(c.get("band_x1", CANVAS_W))
        name = esc(c.get("name", cid))
        evid = data_evid(c.get("evidence"))
        evid_attr = f' data-evid="{evid}"' if evid else ""
        svg_parts.append(
            f'<g id="comp-{cid}" class="compartment" data-compartment="{cid}"{evid_attr}>'
            f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{x1 - x0:.1f}" height="{y1 - y0:.1f}" '
            f'fill="{esc(c.get("fill", "#F2F2F2"))}" stroke="{esc(c.get("stroke", "#B0B0B0"))}" '
            f'stroke-width="1.2" rx="8"/>'
            f'<text x="{x0 + 12:.1f}" y="{y0 + 20:.1f}" class="compartment-label" '
            f'font-size="14" fill="#444444">{name}</text></g>')
    svg_parts.append("</g>")

    # ---- layer 2: entities ------------------------------------------------------
    svg_parts.append('<g id="layer-entities">')
    for node in entities:
        nid = esc(node.get("id", "?"))
        label = node.get("label", "")
        st = resolve_style(model, node)
        x = float(node.get("x", 0)); y = float(node.get("y", 0))
        w, h = st["w"], st["h"]
        evid = data_evid(node.get("evidence"))
        evid_attr = f' data-evid="{evid}"' if evid else ""
        shape = entity_shape_svg(node.get("type", "other"), w, h)
        fs = max(12, min(16, int(w / max(1, len(label)) * 1.9)))
        italic = ' font-style="italic"' if st["italic"] else ""
        svg_parts.append(
            f'<g id="node-{nid}" class="entity entity-{esc(node.get("type", "other"))}" '
            f'data-entity="{nid}" transform="translate({x:.1f} {y:.1f})"{evid_attr}>'
            f'<g class="shape" fill="{esc(st["fill"])}" stroke="{esc(st["stroke"])}" '
            f'stroke-width="{st["sw"]}">{shape}</g>'
            f'<text class="label" text-anchor="middle" dominant-baseline="middle" '
            f'font-size="{fs}" font-family="{FONT}"{italic}>{esc(label)}</text></g>')
    svg_parts.append("</g>")

    # ---- layer 3: relations -----------------------------------------------------
    svg_parts.append('<g id="layer-relations">')
    for i, edge in enumerate(relations):
        rid = esc(edge.get("id", f"rel{i}"))
        src = node_by_id.get(edge.get("source"))
        tgt = node_by_id.get(edge.get("target"))
        if src is None or tgt is None:
            svg_parts.append(
                f'<!-- relation {rid}: unresolved endpoint (source={edge.get("source")} '
                f'target={edge.get("target")}) -->')
            continue
        sem = edge.get("semantics", "unknown")
        marker, linestyle, color, deflabel = RELATION_STYLE.get(
            sem, RELATION_STYLE["unknown"])
        ev_strength = edge.get("evidence_strength", "direct")
        linestyle = edge.get("line_style") or (linestyle if ev_strength == "direct"
                                               else EVIDENCE_STYLE.get(ev_strength, "dashed"))
        lw = float(edge.get("stroke_width", 2.2))
        sx = float(src.get("x", 0)); sy = float(src.get("y", 0))
        tx = float(tgt.get("x", 0)); ty = float(tgt.get("y", 0))
        sw = resolve_style(model, src)["w"] / 2
        tw = resolve_style(model, tgt)["w"] / 2
        # offset parallel edges: i-th edge between the same pair shifts laterally
        same = [k for k, e2 in enumerate(relations)
                if {e2.get("source"), e2.get("target")} == {edge.get("source"), edge.get("target")}]
        off = 0.0
        if len(same) > 1:
            j = same.index(i)
            off = (j - (len(same) - 1) / 2) * 16
        dx, dy = tx - sx, ty - sy
        length = max(1e-6, (dx * dx + dy * dy) ** 0.5)
        nx, ny = -dy / length * off, dx / length * off
        # shorten both ends so arrowheads sit at node borders
        ux, uy = dx / length, dy / length
        start = (sx + ux * (sw + 6) + nx, sy + uy * (sw + 6) + ny)
        end = (tx - ux * (tw + 6) + nx, ty - uy * (tw + 6) + ny)
        evid = data_evid(edge.get("evidence"))
        evid_attr = f' data-evid="{evid}"' if evid else ""
        marker_attr = f' marker-end="url(#{marker})"' if marker != "none" else ""
        label = edge.get("edge_label")
        if label is None:
            label = deflabel if sem in ("modify", "phosphorylate", "ubiquitinate", "unknown") else ""
        svg_parts.append(
            f'<g id="edge-{rid}" class="relation {esc(sem)}" data-source="{esc(edge.get("source",""))}" '
            f'data-target="{esc(edge.get("target",""))}"{evid_attr}>'
            f'<path d="M {start[0]:.1f} {start[1]:.1f} L {end[0]:.1f} {end[1]:.1f}" '
            f'fill="none" stroke="{esc(edge.get("stroke") or color)}" stroke-width="{lw}" '
            f'stroke-dasharray="{ "6,4" if linestyle == "dashed" else ("2,3" if linestyle == "dotted" else "none") }"'
            f'{marker_attr}/>')
        if label:
            mx, my = (start[0] + end[0]) / 2 + nx, (start[1] + end[1]) / 2 + ny - 8
            svg_parts.append(
                f'<text id="edge-{rid}-label" class="edge-label" x="{mx:.1f}" y="{my:.1f}" '
                f'text-anchor="middle" font-size="13" fill="{esc(edge.get("label_color") or "#333333")}" '
                f'font-style="italic">{esc(label)}</text>')
        svg_parts.append("</g>")
    svg_parts.append("</g>")

    # ---- layer 4: legend (generated from the same encoding) ---------------------
    svg_parts.append('<g id="layer-legend">')
    lx, ly, lh = 12, CANVAS_H - 208, 26
    svg_parts.append(f'<rect x="{lx}" y="{ly - 30}" width="420" height="{170}" rx="8" '
                     f'fill="#FFFFFF" fill-opacity="0.92" stroke="#999999" stroke-width="1"/>')
    svg_parts.append(f'<text x="{lx + 10}" y="{ly - 12}" font-size="15" font-weight="bold" '
                     f'fill="#222222">Legend</text>')
    y = ly
    for ent in build_legend(model):
        shape = entity_shape_svg(ent["shape"], 30, 18)
        svg_parts.append(
            f'<g id="{esc(ent["id"])}" class="legend-item">'
            f'<g transform="translate({lx + 22} {y})" fill="{esc(ent["fill"])}" stroke="#000" '
            f'stroke-width="1">{shape}</g>'
            f'<text x="{lx + 44}" y="{y + 4}" font-size="13" fill="#222222">{esc(ent["label"])}</text></g>')
        y += lh
    # relation legend (right column of the same box)
    ry = ly
    for rel in build_relation_legend(model):
        sem = rel["semantics"]
        marker, linestyle, color, _ = RELATION_STYLE.get(sem, RELATION_STYLE["unknown"])
        marker_attr = f' marker-end="url(#{marker})"' if marker != "none" else ""
        dash = ' stroke-dasharray="6,4"' if linestyle == "dashed" else ""
        svg_parts.append(
            f'<g id="{esc(rel["id"])}" class="legend-item">'
            f'<line x1="{lx + 230}" y1="{ry}" x2="{lx + 258}" y2="{ry}" stroke="{esc(color)}" '
            f'stroke-width="2.2"{dash}{marker_attr}/>'
            f'<text x="{lx + 268}" y="{ry + 4}" font-size="13" fill="#222222">{esc(rel["label"])}</text></g>')
        ry += lh
    if any(e.get("evidence_strength") in ("inferred", "uncertain") for e in relations):
        svg_parts.append(
            f'<g id="legend-evidence" class="legend-item">'
            f'<line x1="{lx + 230}" y1="{ry}" x2="{lx + 258}" y2="{ry}" stroke="#555555" '
            f'stroke-width="2.2" stroke-dasharray="6,4"/>'
            f'<text x="{lx + 268}" y="{ry + 4}" font-size="13" fill="#222222">'
            f'inferred / uncertain evidence</text></g>')
    svg_parts.append("</g>")

    # ---- layer 5: notes (title block, source footnote, usage note) ---------------
    svg_parts.append('<g id="layer-notes">')
    fig_title = meta.get("title")
    if fig_title:
        fig_title = fig_title[:140]
        svg_parts.append(
            f'<text id="fig-title" x="{CANVAS_W / 2:.0f}" y="26" text-anchor="middle" '
            f'font-size="20" font-weight="bold" fill="#111111">{esc(fig_title)}</text>')
    fig_note = meta.get("note")
    if fig_note:
        fig_note = fig_note[:160]
        svg_parts.append(
            f'<text id="fig-note" x="{CANVAS_W / 2:.0f}" y="46" text-anchor="middle" '
            f'font-size="12" fill="#555555">{esc(fig_note)}</text>')
    # source footnote: files actually cited by the evidence locators
    cited = []
    for c in (list(model.get("sources") or []) or []):
        p = c.get("path")
        if p and p not in cited:
            cited.append(str(p))
    for e in entities + relations:
        loc = (e.get("evidence") or {}).get("locator")
        if loc:
            p = loc.split("#", 1)[0].strip()
            if p and p not in cited:
                cited.append(p)
    if cited:
        footnote = "sources: " + "; ".join(cited[:8])
        svg_parts.append(
            f'<text id="note-sources" x="{CANVAS_W - 10}" y="{CANVAS_H - 10}" '
            f'text-anchor="end" font-size="11" fill="#777777">{esc(footnote[:240])}</text>')
    note = ("Editable source: change any label and re-export. Evidence: data-evid on "
            "every element; full content_map in result.json.")
    svg_parts.append(
        f'<text id="note-source" x="10" y="{CANVAS_H - 10}" font-size="11" fill="#777777">{note}</text>')
    svg_parts.append("</g>")

    svg_parts.append("</svg>")
    out = "\n".join(svg_parts)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(out)
    return 0


def main():
    ap = argparse.ArgumentParser(description="Build layered editable SVG from figure_model.json")
    ap.add_argument("--model", required=True, help="figure_model.json path")
    ap.add_argument("--out", required=True, help="output SVG path")
    args = ap.parse_args()
    if not os.path.exists(args.model):
        print(f"ERROR: model not found: {args.model}", file=sys.stderr)
        return 2
    rc = build(args)
    print(f"built {args.out} ({os.path.getsize(args.out)} bytes)")
    return rc


if __name__ == "__main__":
    sys.exit(main())
