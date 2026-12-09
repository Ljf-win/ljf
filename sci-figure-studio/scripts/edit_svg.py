#!/usr/bin/env python3
"""edit_svg.py - source-preserving, addressed edits on a rendered figure SVG.

Every operation carries a reason. Untouched elements are proven unchanged
(byte-level, canonicalised) and the proof lands in the report, so a reviewer
can see exactly what changed and what did not.

Supported ops:
  set_text    change the text content of a <text> (and its group data-label)
  set_attr    set an attribute on the addressed element
  set_fill    set fill of the addressed rect (e.g. node-box)
  add_data    add data-evidence-* attributes to the addressed group
  delete      remove the addressed element (and its children)
  retag_edge  change an edge's data-type/direction AND recompute the arrow
              geometry to point at the new semantic target. Refuses a flip
              that keeps stale geometry.

Targets: element id ("node-APC"), or {"text": "exact"} / {"contains_text": ".."}
for foreign SVGs without ids.

Usage:
  python edit_svg.py figure.svg edits.json -o figure_edited.svg
  [--report edits_report.json]

Exit: 0 = all ops applied and preserved-proof computed; 1 = any op failed
(no output written).
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import sys
import xml.etree.ElementTree as ET

from fig_lib import fmt_float, sanitize_id, unit  # noqa: E402


def tag(el):
    t = el.tag
    return t.split("}")[-1] if isinstance(t, str) else ""


def text_of(el):
    return "".join(el.itertext()).strip()


def iter_el(root):
    for el in root.iter():
        if isinstance(el.tag, str):
            yield el


def find_targets(root, spec):
    out = []
    if isinstance(spec, str):
        for el in iter_el(root):
            if el.get("id") == spec:
                out.append(el)
    elif isinstance(spec, dict):
        if "text" in spec:
            for el in iter_el(root):
                if tag(el) == "text" and text_of(el) == spec["text"]:
                    out.append(el)
        elif "contains_text" in spec:
            for el in iter_el(root):
                if tag(el) == "text" and spec["contains_text"] in text_of(el):
                    out.append(el)
    return out


def canon(el):
    """Canonical form of an element subtree for preservation hashing."""
    parts = [tag(el)]
    for k in sorted(el.attrib):
        parts.append("%s=%s" % (k, el.attrib[k]))
    if tag(el) == "text":
        parts.append(el.text or "")
    for child in el:
        parts.append(canon(child))
    return "|".join(parts)


def group_of(el, root):
    # ElementTree has no parent pointers; find the containing group by search
    for g in iter_el(root):
        if tag(g) == "g" and el in list(g.iter()):
            return g
    return None


def recompute_edge(el, data_type, data_direction, root):
    """Rebuild marker geometry inside an edge group for the new semantics."""
    data = {k[5:]: v for k, v in el.attrib.items() if k.startswith("data-")}
    data["type"] = data_type
    data["direction"] = data_direction
    # find boxes of the endpoint entities
    boxes = {}
    for g in iter_el(root):
        if tag(g) == "g" and g.get("id", "").startswith("node-"):
            eid = g.get("data-entity-id")
            if eid:
                for c in g:
                    if tag(c) == "rect" and (c.get("class") or "") == "node-box":
                        boxes[eid] = (float(c.get("x")), float(c.get("y")),
                                      float(c.get("width")), float(c.get("height")))
                        break
    src_id = data.get("from")
    tgt_id = data.get("to")
    if data_direction == "B_to_A":
        src_id, tgt_id = tgt_id, src_id
    polys = [c for c in el if tag(c) == "polyline" and (c.get("class") or "") == "edge-line"]
    if not polys:
        return False, "edge polyline missing"
    poly = polys[0]
    pts = [tuple(float(v) for v in p.split(",")) for p in poly.get("points").split()]
    if len(pts) < 2:
        return False, "degenerate polyline"
    if tgt_id not in boxes:
        return False, "target box %s not found" % tgt_id
    tx, ty, tw, th = boxes[tgt_id]
    end = pts[-1]
    # nearest point on the target box to the old tip; the arrow direction is
    # from the tip INTO the box (approach direction preserved from the line)
    ex = min(max(end[0], tx), tx + tw)
    ey = min(max(end[1], ty), ty + th)
    ux, uy = unit((ex - end[0], ey - end[1]))
    if abs(ux) + abs(uy) == 0:
        # tip already on the box border: derive direction from the previous
        # polyline point
        prev = pts[-2]
        ux, uy = unit((ex - prev[0], ey - prev[1]))
    tip = (ex - ux * 2.0, ey - uy * 2.0)
    pts[-1] = tip
    poly.set("points", " ".join("%s,%s" % (fmt_float(x), fmt_float(y)) for x, y in pts))
    if data_type == "indirect" or data_direction == "unknown":
        poly.set("stroke-dasharray", "6,5")
    else:
        poly.attrib.pop("stroke-dasharray", None)
    # remove old markers, then add the marker for the new semantics
    for c in list(el):
        if (c.get("class") or "") in ("edge-arrow", "edge-bar", "edge-unknown"):
            el.remove(c)
    if data_type == "inhibits":
        px, py = -uy, ux
        half = 8.0
        bar = ET.SubElement(el, "polyline")
        bar.set("class", "edge-bar")
        bar.set("fill", "none")
        bar.set("stroke", "#1F2933")
        bar.set("stroke-width", "2.6")
        p1 = (tip[0] - ux * 3 + px * half, tip[1] - uy * 3 + py * half)
        p2 = (tip[0] - ux * 3 - px * half, tip[1] - uy * 3 - py * half)
        bar.set("points", "%s,%s %s,%s" % (fmt_float(p1[0]), fmt_float(p1[1]),
                                           fmt_float(p2[0]), fmt_float(p2[1])))
    elif data_type != "binds":
        size = 9.0
        px, py = -uy, ux
        base = (tip[0] - ux * size * 1.15, tip[1] - uy * size * 1.15)
        ah = [(tip[0], tip[1]),
              (base[0] + px * size * 0.55, base[1] + py * size * 0.55),
              (base[0] - px * size * 0.55, base[1] - py * size * 0.55)]
        poly_el = ET.SubElement(el, "polygon")
        poly_el.set("class", "edge-arrow")
        poly_el.set("fill", "#1F2933")
        poly_el.set("points", " ".join("%s,%s" % (fmt_float(x), fmt_float(y)) for x, y in ah))
    # update data attrs
    el.set("data-type", data_type)
    el.set("data-direction", data_direction)
    el.set("data-arrow-tip-x", fmt_float(tip[0]))
    el.set("data-arrow-tip-y", fmt_float(tip[1]))
    el.set("data-arrow-vec-x", fmt_float(ux))
    el.set("data-arrow-vec-y", fmt_float(uy))
    return True, ""


def apply_op(root, op):
    """Returns (ok, note)."""
    otype = op.get("op")
    target = op.get("target")
    reason = op.get("reason") or ""
    els = find_targets(root, target)
    if not els:
        return False, "target not found: %s" % target
    el = els[0]
    if otype == "set_text":
        if tag(el) != "text":
            return False, "set_text target is not <text>"
        el.text = str(op.get("value", ""))
        g = group_of(el, root)
        if g is not None and g.get("data-label"):
            g.set("data-label", str(op.get("value", "")))
        return True, "text updated"
    if otype == "set_attr":
        el.set(str(op["attr"]), str(op.get("value", "")))
        return True, "attr set"
    if otype == "set_fill":
        rect = el
        if tag(el) == "g":
            rect = next((c for c in el.iter() if tag(c) == "rect"), None)
        if rect is None or tag(rect) != "rect":
            return False, "set_fill target has no <rect>"
        rect.set("fill", str(op.get("value", "")))
        return True, "fill set"
    if otype == "add_data":
        for k, v in (op.get("data") or {}).items():
            el.set("data-%s" % k, str(v))
        return True, "data added"
    if otype == "delete":
        parent = None
        for g in iter_el(root):
            if tag(g) == "g" and el in list(g.iter()) and g is not el:
                parent = g
                break
        if parent is None:
            return False, "refusing to delete root-level element"
        parent.remove(el)
        return True, "element removed"
    if otype == "add_text":
        parent = el if tag(el) == "g" else (group_of(el, root) or root)
        txt = ET.SubElement(parent, "text")
        txt.set("x", str(op.get("x", 0)))
        txt.set("y", str(op.get("y", 0)))
        txt.set("font-size", str(op.get("size", 12)))
        txt.set("fill", str(op.get("fill", "#1F2933")))
        txt.set("text-anchor", str(op.get("anchor", "start")))
        if op.get("weight"):
            txt.set("font-weight", "bold")
        if op.get("class"):
            txt.set("class", str(op["class"]))
        if op.get("data"):
            for k, v in (op["data"] or {}).items():
                txt.set("data-%s" % k, str(v))
        txt.text = str(op.get("value", ""))
        return True, "text added"
    if otype == "move":
        dx = float(op.get("dx", 0))
        dy = float(op.get("dy", 0))
        tx = "translate(%s,%s)" % (fmt_float(dx), fmt_float(dy))
        prev = el.get("transform")
        el.set("transform", (prev + " " + tx) if prev else tx)
        return True, "moved"
    if otype == "set_stroke":
        target = el
        if tag(el) == "g":
            target = next((c for c in el.iter() if tag(c) in ("rect", "line", "polyline")), el)
        target.set("stroke", str(op.get("value", "#1F2933")))
        if op.get("width") is not None:
            target.set("stroke-width", str(op.get("width")))
        return True, "stroke set"
    if otype == "retag_edge":
        if not (el.get("id") or "").startswith("edge-"):
            return False, "retag_edge target is not an edge group"
        ok, note = recompute_edge(el, op.get("data_type"), op.get("data_direction"), root)
        return ok, note or "edge retagged"
    return False, "unknown op %s" % otype


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("svg")
    ap.add_argument("edits")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--report", default=None)
    args = ap.parse_args()

    tree = ET.parse(args.svg)
    root = tree.getroot()

    before = {i: canon(el) for i, el in enumerate(iter_el(root))}
    ops = json.load(open(args.edits, "r", encoding="utf-8-sig")).get("ops", [])
    results = []
    all_ok = True
    for i, op in enumerate(ops):
        ok, note = apply_op(root, op)
        results.append({"index": i, "op": op.get("op"), "target": op.get("target"),
                        "ok": ok, "note": note, "reason": op.get("reason", "")})
        if not ok:
            all_ok = False
    if not all_ok:
        print(json.dumps({"ok": False, "results": results}))
        return 1

    after = {i: canon(el) for i, el in enumerate(iter_el(root))}
    changed, preserved = 0, 0
    for i in before:
        if i in after:
            if before[i] == after[i]:
                preserved += 1
            else:
                changed += 1
    report = {
        "ok": True,
        "results": results,
        "preserved": {"unchanged_elements": preserved, "changed_elements": changed,
                      "note": "canonical-subtree comparison of every element before/after"},
    }
    tree.write(args.out, encoding="utf-8", xml_declaration=True)
    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=1)
    print(json.dumps({"ok": True, "n_ops": len(ops),
                      "preserved_unchanged": preserved, "changed": changed}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
