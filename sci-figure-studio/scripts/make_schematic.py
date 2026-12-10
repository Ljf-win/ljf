#!/usr/bin/env python3
"""make_schematic.py - render an entity-relation model as a layered, editable SVG.

The model (model.json) is the single source of truth. Every element carries:
  - a stable id (node-<id>, edge-<id>, group-<id>, legend)
  - data-* attributes: entity/relation semantics + verbatim evidence quote,
    locator and source
  - for edges, the geometry of the arrowhead (tip + direction vector) so the
    read-back verifier can prove the arrow really points at its semantic target

Layout: longest-path ranking along semantic direction; same-rank nodes spread
by barycentre ordering; containment groups become nested boxes laid out in
vertical bands; the canvas only ever grows (never clips).

Usage:
  python make_schematic.py model.json -o figure.svg [--report layout.json]
  [--skill-root /skills/weekly-skill]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import xml.sax.saxutils as sax

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fig_lib import (  # noqa: E402
    ARROW_SHORTEN, C_EDGE, C_GROUP_LABEL, C_GROUP_STROKE, C_SUB, C_TEXT,
    C_WHITE, Drawing, EDGE_LABEL_GAP, F_ELABEL, F_GLABEL, F_LABEL, F_LEGEND,
    F_SUB, F_TITLE, GENERATOR, MARGIN, NODE_HGAP, NODE_MAX_W, PAD_X, PAD_Y,
    RANK_VGAP, check_model, esc, fmt_float, load_palettes, load_symbols,
    sanitize_id, unit, wrap_label,
)


# --------------------------------------------------------------------------
# node measurement

class Node:
    def __init__(self, eid, label, etype, evidence, color):
        self.eid = eid
        self.label = label
        self.etype = etype
        self.evidence = evidence or {}
        self.color = color
        self.rank = 0
        self.x = self.y = 0.0
        self.w = self.h = 0.0
        self.lines = [label]
        self.sub = [etype] if etype else []

    def measure(self):
        self.lines = wrap_label(self.label, NODE_MAX_W - 2 * PAD_X, F_LABEL) or [""]
        w_text = max((est_w(ln, F_LABEL) for ln in self.lines), default=0)
        self.sub = wrap_label(self.etype, NODE_MAX_W - 2 * PAD_X, F_SUB) if self.etype else []
        w_sub = max((est_w(s, F_SUB) for s in self.sub), default=0)
        self.w = min(max(w_text, w_sub) + 2 * PAD_X, NODE_MAX_W)
        self.h = len(self.lines) * (F_LABEL + 4.0) + 2 * PAD_Y
        if self.sub:
            self.h += len(self.sub) * (F_SUB + 2.0) + 3.0


def est_w(s, size):
    # local import avoids circularity at module import time
    from fig_lib import est_text_width
    return est_text_width(s, size)


def node_color(etype, palettes):
    node_pal = palettes.get("node_types", ["#E8EEF9", "#E9F2EC", "#FDF3E7",
                                            "#F3EAF7", "#FDF2F2", "#EAF6F6"])
    if not etype:
        return node_pal[0]
    idx = sum(ord(c) for c in etype) % len(node_pal)
    return node_pal[idx]


# --------------------------------------------------------------------------
# ranking

def build_rank_constraints(model):
    """Semantic edges oriented by direction; returns (constraints, siblings, back_edges)."""
    constraints = []   # (u, v): v must rank strictly below u
    siblings = []      # same-rank preference pairs
    back = []
    for r in model.get("relations") or []:
        if r.get("type") in ("contains", "parallels"):
            continue
        f, t = r.get("from"), r.get("to")
        d = r.get("direction")
        if d == "A_to_B":
            constraints.append((f, t))
        elif d == "B_to_A":
            constraints.append((t, f))
        elif d == "bidirectional":
            siblings.append((f, t))
        elif d == "unknown":
            siblings.append((f, t))
    return constraints, siblings, back


def rank_nodes(nodes, model):
    ids = [n.eid for n in nodes]
    constraints, siblings, back = build_rank_constraints(model)
    adj = {i: [] for i in ids}
    indeg = {i: 0 for i in ids}
    for u, v in constraints:
        if u in adj and v in adj:
            adj[u].append(v)
            indeg[v] += 1
    # deterministic topo with cycle breaking (string hash randomisation would
    # otherwise make set iteration order - and thus ranks - vary per process)
    rank = {i: 0 for i in ids}
    order = []
    remaining = set(ids)
    while remaining:
        ready = sorted(i for i in remaining if indeg[i] == 0)
        if not ready:
            # break a cycle: remove one deterministic back-edge
            broken = False
            for u in sorted(remaining):
                if broken:
                    break
                for v in sorted(adj[u]):
                    if v in remaining:
                        adj[u].remove(v)
                        indeg[v] -= 1
                        back.append((u, v, "cycle_broken_for_layout"))
                        broken = True
                        break
            continue
        for i in ready:
            remaining.discard(i)
            order.append(i)
            for v in adj[i]:
                indeg[v] -= 1
    for i in order:
        for v in adj[i]:
            rank[v] = max(rank[v], rank[i] + 1)
    # agent layout hints: explicit rank per entity id (biological flow order,
    # e.g. receptor -> cytoplasm -> nucleus). Hints override computed ranks;
    # auto-layout still covers entities without a hint.
    hints = {e.get("id"): e.get("rank") for e in model.get("entities") or []
             if isinstance(e, dict) and isinstance(e.get("rank"), (int, float))}
    if hints:
        for hid, rv in hints.items():
            if hid in rank:
                rank[hid] = float(rv)
        uniq = sorted(set(rank.values()))
        remap = {v: i for i, v in enumerate(uniq)}
        rank = {k: remap[v] for k, v in rank.items()}
    return rank, siblings, back


def barycenter_order(nodes_by_rank, siblings, rank, nid):
    # order nodes within each rank by neighbour barycentres (2 passes)
    for _ in range(2):
        pos = {}
        for r, group in nodes_by_rank.items():
            for i, n in enumerate(group):
                pos[n.eid] = i
        for r, group in nodes_by_rank.items():
            key = {}
            for n in group:
                neigh = [pos[v] for u, v in siblings if u == n.eid and v in pos] + \
                        [pos[u] for u, v in siblings if v == n.eid and u in pos]
                key[n.eid] = sum(neigh) / len(neigh) if neigh else pos[n.eid]
            group.sort(key=lambda n: key[n.eid])


# --------------------------------------------------------------------------
# layout

def layout(model):
    nodes = [Node(e.get("id"), e.get("label", ""), e.get("type", ""),
                  e.get("evidence"), e.get("color"))
             for e in model.get("entities") or []]
    for n in nodes:
        n.measure()
    rank, siblings, back = rank_nodes(nodes, model)

    # group hierarchy
    groups = model.get("groups") or []
    gmap = {g["id"]: g for g in groups}
    top_groups = [g for g in groups if not any(g["id"] in (m.get("members") or []) for m in groups if m["id"] != g["id"])]
    # sanity: top-level = groups that are not members of any other group
    memberships = {}
    for g in groups:
        for m in g.get("members") or []:
            memberships.setdefault(m, []).append(g["id"])

    nid = {n.eid: n for n in nodes}

    # vertical bands: one per top-level group + one for ungrouped nodes
    band_units = []  # list of (kind, obj) in stacking order
    grouped_ids = set()
    for g in top_groups:
        band_units.append(("group", g))
        for m in g.get("members") or []:
            if m in nid:
                grouped_ids.add(m)
    ungrouped = [n for n in nodes if n.eid not in grouped_ids]
    if ungrouped:
        band_units.append(("nodes", ungrouped))

    # global layout mode: rank hints or compartment groups place ALL nodes in
    # one global rank grid; group boxes wrap members afterwards, so
    # compartments and ungrouped nodes interleave freely (banded mode cannot).
    has_rank_hints = any(isinstance(e.get("rank"), (int, float))
                         for e in model.get("entities") or [])
    has_compartments = any(g.get("kind") == "compartment" for g in groups)
    global_mode = has_rank_hints or has_compartments

    # nested groups inside a band: lay out members, then wrap
    y_cursor = 0.0
    group_boxes = {}
    canvas_w = 800.0

    def layout_global_grid():
        nonlocal y_cursor
        by_rank = {}
        for n in nodes:
            by_rank.setdefault(rank[n.eid], []).append(n)
        barycenter_order(by_rank, siblings, rank, nid)
        lanes = {e.get("id"): e.get("lane") for e in model.get("entities") or []
                 if isinstance(e, dict) and isinstance(e.get("lane"), (int, float))}
        if lanes:
            for r in by_rank:
                by_rank[r].sort(key=lambda n: lanes.get(n.eid, 1e9))
        y = 0.0
        for r in sorted(by_rank.keys()):
            row = by_rank[r]
            total_w = sum(n.w for n in row) + NODE_HGAP * (len(row) - 1)
            x = -total_w / 2.0
            for n in row:
                n.x = x
                n.y = y
                x += n.w + NODE_HGAP
            y += max(n.h for n in row) + RANK_VGAP
        y_cursor = max(0.0, y - RANK_VGAP)
        members_of = {g["id"]: list(g.get("members") or []) for g in groups}

        def gdepth(gid, seen=()):
            if gid in seen:
                return 0
            kids = [m for m in members_of.get(gid, []) if m in members_of]
            return 1 + max([gdepth(k, seen + (gid,)) for k in kids]) if kids else 0

        for g in sorted(groups, key=lambda g: (gdepth(g["id"]), g["id"])):
            member_boxes = []
            for m in g.get("members") or []:
                if m in group_boxes:
                    member_boxes.append(group_boxes[m])
                elif m in nid:
                    n = nid[m]
                    member_boxes.append({"x": n.x - n.w / 2, "y": n.y,
                                         "w": n.w, "h": n.h})
            if not member_boxes:
                continue
            x0 = min(b["x"] for b in member_boxes) - PAD_X * 2
            x1 = max(b["x"] + b["w"] for b in member_boxes) + PAD_X * 2
            y0 = min(b["y"] for b in member_boxes) - 30.0
            y1 = max(b["y"] + b["h"] for b in member_boxes) + PAD_Y * 2
            group_boxes[g["id"]] = {
                "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0,
                "label": g.get("label", ""), "evidence": g.get("evidence") or {},
                "members": list(g.get("members") or []),
                "kind": g.get("kind") or "", "depth": gdepth(g["id"]),
            }

    def layout_rank_band(nlist):
        """Lay out a set of nodes by rank; return total width and height used."""
        by_rank = {}
        for n in nlist:
            by_rank.setdefault(rank[n.eid], []).append(n)
        barycenter_order(by_rank, siblings, rank, nid)
        # agent layout hints: explicit column order within a rank
        lanes = {e.get("id"): e.get("lane") for e in model.get("entities") or []
                 if isinstance(e, dict) and isinstance(e.get("lane"), (int, float))}
        if lanes:
            for r in by_rank:
                by_rank[r].sort(key=lambda n: lanes.get(n.eid, 1e9))
        rows = sorted(by_rank.keys())
        if not rows:
            return 0.0, 0.0
        max_h = max((n.h for n in nlist), default=0)
        # horizontal placement
        row_widths = {}
        for r in rows:
            row = by_rank[r]
            total_w = sum(n.w for n in row) + NODE_HGAP * (len(row) - 1)
            row_widths[r] = total_w
            x = -total_w / 2.0
            for n in row:
                n.x = x
                x += n.w + NODE_HGAP
        width = max(row_widths.values())
        # vertical placement
        y = 0.0
        for r in rows:
            row = by_rank[r]
            for n in row:
                n.y = y
            y += max(n.h for n in row) + RANK_VGAP
        return width, max(0.0, y - RANK_VGAP)

    if global_mode:
        layout_global_grid()

    for kind, obj in (band_units if not global_mode else []):
        if kind == "nodes":
            w, h = layout_rank_band(obj)
            # centre the band horizontally: shift by -min_x... already centred at 0
            for n in obj:
                n.y += y_cursor
            if w > canvas_w:
                canvas_w = w
            y_cursor += h + RANK_VGAP
        else:
            members = []
            for m in obj.get("members") or []:
                if m in nid:
                    members.append(nid[m])
            w, h = layout_rank_band(members)
            # wrap box around members
            if members:
                x0 = min(n.x - n.w / 2 for n in members) - PAD_X * 2
                x1 = max(n.x + n.w / 2 for n in members) + PAD_X * 2
                y0 = min(n.y for n in members) - 30.0
                y1 = max(n.y + n.h for n in members) + PAD_Y * 2
            else:
                x0, y0, x1, y1 = -60.0, 0.0, 60.0, 60.0
            for n in members:
                n.y += y_cursor
            y0 += y_cursor
            y1 += y_cursor
            group_boxes[obj["id"]] = {
                "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0,
                "label": obj.get("label", ""), "evidence": obj.get("evidence") or {},
                "members": list(obj.get("members") or []),
                "kind": obj.get("kind") or "",
                "depth": 0,
            }
            if x1 - x0 > canvas_w:
                canvas_w = x1 - x0
            y_cursor = y1 + RANK_VGAP

    # nested group boxes (wrap members inside their parent's box)
    for g in sorted(groups, key=lambda g: -len(g.get("members") or [])):
        if g["id"] in group_boxes:
            continue
        member_boxes = []
        for m in g.get("members") or []:
            if m in group_boxes:
                member_boxes.append(group_boxes[m])
            elif m in nid:
                n = nid[m]
                member_boxes.append({"x": n.x - n.w / 2, "y": n.y, "w": n.w, "h": n.h})
        if member_boxes:
            x0 = min(b["x"] for b in member_boxes) - PAD_X * 1.5
            y0 = min(b["y"] for b in member_boxes) - 26.0
            x1 = max(b["x"] + b["w"] for b in member_boxes) + PAD_X * 1.5
            y1 = max(b["y"] + b["h"] for b in member_boxes) + PAD_Y * 1.2
        else:
            x0, y0, x1, y1 = -60.0, y_cursor, 60.0, y_cursor + 60.0
        group_boxes[g["id"]] = {
            "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0,
            "label": g.get("label", ""), "evidence": g.get("evidence") or {},
            "members": list(g.get("members") or []),
            "kind": g.get("kind") or "", "depth": 1,
        }
        if x1 - x0 > canvas_w:
            canvas_w = x1 - x0

    # shift everything into positive canvas with margin
    min_x = min([n.x - n.w / 2 for n in nodes] + [b["x"] for b in group_boxes.values()] + [0.0])
    shift_x = MARGIN - min_x
    for n in nodes:
        n.x += shift_x
    for b in group_boxes.values():
        b["x"] += shift_x

    canvas_h = y_cursor + MARGIN
    span = (max([n.x + n.w / 2 for n in nodes] +
                [b["x"] + b["w"] for b in group_boxes.values()] + [0.0])
            - min([n.x - n.w / 2 for n in nodes] +
                  [b["x"] for b in group_boxes.values()] + [0.0]))
    canvas_w = max(span + 2 * MARGIN, 480.0)
    if model.get("canvas_width"):
        canvas_w = max(canvas_w, float(model["canvas_width"]))
    return nodes, groups, group_boxes, rank, back, canvas_w, canvas_h


# --------------------------------------------------------------------------
# geometry helpers

def box_of(target, nodes, group_boxes):
    for n in nodes:
        if n.eid == target:
            return {"x": n.x - n.w / 2, "y": n.y, "w": n.w, "h": n.h, "kind": "node"}
    if target in group_boxes:
        b = group_boxes[target]
        return {"x": b["x"], "y": b["y"], "w": b["w"], "h": b["h"], "kind": "group"}
    return None


def anchor_points(src_box, tgt_box):
    """Pick exit/entry anchors so arrows run top-down (or side-to-side)."""
    sx, sy, sw, sh = src_box["x"], src_box["y"], src_box["w"], src_box["h"]
    tx, ty, tw, th = tgt_box["x"], tgt_box["y"], tgt_box["w"], tgt_box["h"]
    src_c = (sx + sw / 2, sy + sh / 2)
    tgt_c = (tx + tw / 2, ty + th / 2)
    if tgt_c[1] >= sy + sh:  # target below
        s = (sx + sw / 2, sy + sh)
        t = (tx + tw / 2, ty)
        dirs = (0, 1), (0, -1)
    elif src_c[1] >= ty + th:  # target above
        s = (sx + sw / 2, sy)
        t = (tx + tw / 2, ty + th)
        dirs = (0, -1), (0, 1)
    elif tgt_c[0] >= src_c[0]:  # side by side, target right
        s = (sx + sw, sy + sh / 2)
        t = (tx, ty + th / 2)
        dirs = (1, 0), (-1, 0)
    else:
        s = (sx, sy + sh / 2)
        t = (tx + tw, ty + th / 2)
        dirs = (-1, 0), (1, 0)
    return s, t, dirs


def route_path(s, t, dirs):
    (sdx, sdy), (tdx, tdy) = dirs
    if sdx == 0 and tdx == 0:  # vertical flow
        if sdy == 1 and tdy == -1:
            mid = (s[1] + t[1]) / 2
            return [s, (s[0], mid), (t[0], mid), t]
        return [s, (s[0], (s[1] + t[1]) / 2), (t[0], (s[1] + t[1]) / 2), t]
    if sdy == 0 and tdy == 0:  # horizontal flow
        mid = (s[0] + t[0]) / 2
        if sdx == 1 and tdx == -1:
            return [s, (mid, s[1]), (mid, t[1]), t]
        return [s, (mid, s[1]), (mid, t[1]), t]
    # mixed: L-route
    if tdx == 0 and tdy == -1:
        return [s, (t[0], s[1]), t]
    if tdx == 0 and tdy == 1:
        return [s, (t[0], s[1]), t]
    if tdy == 0:
        return [s, (s[0], t[1]), t]
    return [s, t]


def reroute_around_boxes(pts, boxes, excluded):
    """Detour straight segments around intermediate boxes (edges must not run
    through unrelated nodes). boxes: (x0, y0, x1, y1, key)."""
    def _dedupe(ps):
        ded = []
        for p in ps:
            if not ded or abs(p[0] - ded[-1][0]) > 1e-6 or abs(p[1] - ded[-1][1]) > 1e-6:
                ded.append(p)
        return ded

    def _detour_seg(a, b, vertical):
        # box layout: (x0, y0, x1, y1, key)
        out = [a]
        if vertical:
            x = a[0]
            ylo, yhi = sorted((a[1], b[1]))
            hits = [bx for bx in boxes if bx[4] not in excluded
                    and (bx[0] - 4 <= x) and (x <= bx[2] + 4)
                    and (bx[1] < yhi - 4) and (bx[3] > ylo + 4)]
            if not hits:
                return [a, b]
            hits.sort(key=lambda bx: bx[1])
            cur_x, cur_y = x, ylo
            for bx in hits:
                if bx[3] <= cur_y + 4:
                    continue
                lane = bx[0] - 14 if abs(x - (bx[0] - 14)) <= abs(x - (bx[2] + 14)) else bx[2] + 14
                out.append((cur_x, bx[1] - 14))
                out.append((lane, bx[1] - 14))
                out.append((lane, bx[3] + 14))
                cur_x = lane
                cur_y = bx[3] + 14
            out.append((x, cur_y))
            out.append((x, yhi))
            return _dedupe(out)
        else:
            y = a[1]
            xlo, xhi = sorted((a[0], b[0]))
            hits = [bx for bx in boxes if bx[4] not in excluded
                    and (bx[1] - 4 <= y) and (y <= bx[3] + 4)
                    and (bx[0] < xhi - 4) and (bx[2] > xlo + 4)]
            if not hits:
                return [a, b]
            hits.sort(key=lambda bx: bx[0])
            cur_x, cur_y = xlo, y
            for bx in hits:
                if bx[2] <= cur_x + 4:
                    continue
                lane = bx[1] - 14 if abs(y - (bx[1] - 14)) <= abs(y - (bx[3] + 14)) else bx[3] + 14
                out.append((bx[0] - 14, cur_y))
                out.append((bx[0] - 14, lane))
                out.append((bx[2] + 14, lane))
                cur_y = lane
                cur_x = bx[2] + 14
            out.append((cur_x, y))
            out.append((xhi, y))
            return _dedupe(out)

    out = []
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        seg = _detour_seg(a, b, vertical=(a[0] == b[0]))
        if not out:
            out.extend(seg)
        else:
            same = abs(seg[0][0] - out[-1][0]) < 1e-6 and abs(seg[0][1] - out[-1][1]) < 1e-6
            out.extend(seg[1:] if same else seg)
    return _dedupe(out)


def arrowhead_points(tip, vec, size=9.0):
    ux, uy = unit(vec)
    px, py = -uy, ux
    base = (tip[0] - ux * size * 1.15, tip[1] - uy * size * 1.15)
    return [
        tip,
        (base[0] + px * size * 0.55, base[1] + py * size * 0.55),
        (base[0] - px * size * 0.55, base[1] - py * size * 0.55),
    ]


def bar_points(anchor, vec, half=8.0):
    ux, uy = unit(vec)
    px, py = -uy, ux
    return [
        (anchor[0] - ux * 3 + px * half, anchor[1] - uy * 3 + py * half),
        (anchor[0] - ux * 3 - px * half, anchor[1] - uy * 3 - py * half),
    ]


# --------------------------------------------------------------------------
# rendering

def render(model, skill_root, report_path=None):
    palettes = load_palettes(skill_root)
    symbols = load_symbols(skill_root)
    nodes, groups, group_boxes, rank, back, canvas_w, canvas_h = layout(model)
    _min_x = min([n.x - n.w / 2 for n in nodes] +
                 [b["x"] for b in group_boxes.values()] + [0.0])
    _max_x = max([n.x + n.w / 2 for n in nodes] +
                 [b["x"] + b["w"] for b in group_boxes.values()] + [0.0])
    content_cx = MARGIN + (_min_x + _max_x) / 2.0

    # legend estimation: one shared layout used for canvas sizing AND drawing,
    # so the legend can never be clipped or overlap its own columns
    used_types = sorted({r.get("type") for r in model.get("relations") or []
                         if r.get("type") not in ("contains", "parallels")})
    node_types = sorted({n.etype for n in nodes if n.etype})
    legend_items = ([("rel", rt) for rt in used_types]
                    + [("node", nt) for nt in node_types]
                    + [("extra", ex) for ex in (model.get("legend_extra") or [])])
    legend_lines = len(legend_items)
    avail_w = canvas_w - 2 * MARGIN
    if legend_lines >= 8 and canvas_w < 2 * MARGIN + 150 + 2 * 330:
        canvas_w = 2 * MARGIN + 150 + 2 * 330
    avail_w = canvas_w - 2 * MARGIN
    # centre the figure horizontally in the final canvas (legend is full-width)
    extra_x = canvas_w - (_max_x - _min_x) - 2 * MARGIN
    if extra_x > 2:
        shift2 = extra_x / 2.0
        for n in nodes:
            n.x += shift2
        for b in group_boxes.values():
            b["x"] += shift2
        content_cx += shift2
    legend_col_w = 330.0
    legend_cols = max(1, min(3, int((avail_w - 150) // legend_col_w)))
    if legend_cols == 1 and legend_lines >= 8 and (avail_w - 150) >= 2 * 250:
        legend_cols = 2
        legend_col_w = (avail_w - 150) / 2.0
    while legend_cols > 1 and 150 + legend_cols * legend_col_w > avail_w:
        legend_cols -= 1
    legend_rows = max(1, math.ceil(legend_lines / legend_cols))
    legend_max_lines = 1
    if legend_lines:
        for _kind, it in legend_items:
            # measure the exact string the draw loop renders (relation rows
            # include the meaning text)
            txt = (("%s  %s" % (it, symbols.get("relations", {}).get(it, {}).get("meaning", "")))
                   if _kind == "rel" else
                   ("node type: %s" % it) if _kind == "node" else
                   ("%s: %s" % (it.get("key", "?"), it.get("meaning", ""))))
            legend_max_lines = max(legend_max_lines,
                                   len(wrap_label(txt, legend_col_w - 46, F_LEGEND)))
    legend_row_h = (F_LEGEND + 9.0) * legend_max_lines + 2.0
    legend_h = (30.0 + legend_rows * legend_row_h + 12.0) if legend_lines else 0.0
    if legend_h:
        canvas_h += legend_h

    title = model.get("title")
    figure_label = model.get("figure_label")
    top_extra = 0.0
    if title:
        top_extra += F_TITLE + 16.0
    if figure_label:
        top_extra += 14.0
    canvas_h += top_extra
    canvas_h += 52.0  # clearance between title band and content

    dw = Drawing(canvas_w, canvas_h, model.get("physical_width_mm"))

    # title
    y0 = MARGIN / 2 + 4
    if figure_label:
        dw.text(content_cx, y0 + 10, figure_label, size=12.5, fill=C_SUB,
                anchor="middle", weight="bold", cls="figure-label")
        y0 += 16.0
    if title:
        dw.text(content_cx, y0 + F_TITLE - 4, title, size=F_TITLE,
                fill=C_TEXT, anchor="middle", weight="bold", cls="title")
        y0 += F_TITLE + 10.0

    # content starts below the title band with clearance (title overlap is a
    # reviewer-visible defect, so reserve explicit room)
    shift_y = top_extra + 52.0
    for n in nodes:
        n.y += shift_y
    for b in group_boxes.values():
        b["y"] += shift_y

    def evidence_data(ev):
        return {
            "evidence-quote": (ev or {}).get("quote", ""),
            "evidence-locator": (ev or {}).get("locator", ""),
            "evidence-source": (ev or {}).get("source", ""),
        }

    # group boxes (deepest first so parents wrap children)
    for gid in sorted(group_boxes, key=lambda g: -group_boxes[g]["depth"]):
        b = group_boxes[gid]
        dw.group_open(eid="group-" + sanitize_id(gid), cls="group",
                      data={**{"group-id": gid, "members": ",".join(b["members"])},
                            **evidence_data(b["evidence"])})
        if b.get("kind") == "compartment":
            dw.rect(b["x"], b["y"], b["w"], b["h"], rx=10.0, fill="#F4F7FA",
                    stroke=C_GROUP_STROKE, sw=1.4, dash="8,5", cls="group-box",
                    data={"group-kind": "compartment"})
        else:
            dw.rect(b["x"], b["y"], b["w"], b["h"], rx=10.0, fill="none",
                    stroke=C_GROUP_STROKE, sw=1.4, dash=None, cls="group-box")
        if b["label"]:
            dw.text(b["x"] + 10.0, b["y"] + 16.0, b["label"], size=F_GLABEL,
                    fill=C_GROUP_LABEL, anchor="start", weight="bold", cls="group-label")
        dw.group_close()

    # nodes
    for n in nodes:
        color = n.color or node_color(n.etype, palettes)
        dw.group_open(eid="node-" + sanitize_id(n.eid), cls="node",
                      data={"entity-id": n.eid, "label": n.label, "type": n.etype,
                            **evidence_data(n.evidence)})
        dw.rect(n.x - n.w / 2, n.y, n.w, n.h, rx=6.0, fill=color,
                stroke="#3E4C59", sw=1.1, cls="node-box")
        ty = n.y + PAD_Y + F_LABEL * 0.9
        for ln in n.lines:
            dw.text(n.x, ty, ln, size=F_LABEL, fill=C_TEXT, anchor="middle",
                    weight="bold", cls="node-label")
            ty += F_LABEL + 4.0
        for s in n.sub:
            dw.text(n.x, ty, s, size=F_SUB, fill=C_SUB, anchor="middle",
                    cls="node-subtitle")
            ty += F_SUB + 2.0
        dw.group_close()

    # edges
    for r in model.get("relations") or []:
        rtype = r.get("type")
        if rtype in ("contains", "parallels"):
            continue
        rf, rt = r.get("from"), r.get("to")
        sb = box_of(rf, nodes, group_boxes)
        tb = box_of(rt, nodes, group_boxes)
        if sb is None or tb is None:
            continue
        direction = r.get("direction")
        if direction == "B_to_A":
            sb, tb = tb, sb
        s, t, dirs = anchor_points(sb, tb)
        path = route_path(s, t, dirs)
        # reroute around unrelated node/group boxes (edges may not run through
        # nodes they do not touch; the endpoint boxes and their group stay)
        excluded = {rf, rt}
        for gid2, b2 in group_boxes.items():
            if rf in (b2.get("members") or []) or rt in (b2.get("members") or []):
                excluded.add(gid2)
        obstacle_boxes = []
        for n2 in nodes:
            if n2.eid in excluded:
                continue
            obstacle_boxes.append((n2.x - n2.w / 2 - 2, n2.y - 2,
                                   n2.x + n2.w / 2 + 2, n2.y + n2.h + 2, n2.eid))
        for gid2, b2 in group_boxes.items():
            if gid2 in excluded:
                continue
            obstacle_boxes.append((b2["x"] - 2, b2["y"] - 2,
                                   b2["x"] + b2["w"] + 2, b2["y"] + b2["h"] + 2, gid2))
        path = reroute_around_boxes(path, obstacle_boxes, excluded)
        # shorten final segment to leave room for arrowhead
        vec = (t[0] - path[-2][0], t[1] - path[-2][1])
        ux, uy = unit(vec)
        tip = (t[0] - ux * 2.0, t[1] - uy * 2.0)
        path[-1] = tip
        is_bidir = direction == "bidirectional"
        is_unknown = direction == "unknown"
        dash = "6,5" if (is_unknown or rtype == "indirect" or not r.get("direct", True)) else None

        sym = symbols.get("relations", {}).get(rtype, {})
        dw.group_open(eid="edge-" + sanitize_id(r.get("id", "%s-%s" % (rf, rt))), cls="edge",
                      data={"relation-id": r.get("id", ""), "from": rf, "to": rt,
                            "type": rtype, "direction": direction,
                            "arrow-tip-x": fmt_float(tip[0]), "arrow-tip-y": fmt_float(tip[1]),
                            "arrow-vec-x": fmt_float(ux), "arrow-vec-y": fmt_float(uy),
                            **evidence_data(r.get("evidence") or {})})
        dw.line(path, stroke=r.get("color") or C_EDGE, sw=1.5, dash=dash, cls="edge-line")

        if rtype == "inhibits":
            bp = bar_points(tip, vec)
            dw.line(bp, stroke=C_EDGE, sw=2.6, cls="edge-bar")
        elif rtype == "binds":
            for end in (path[0], tip):
                uxe, uye = unit((end[0] - (path[1][0] if end == path[0] else path[-2][0]),
                                 end[1] - (path[1][1] if end == path[0] else path[-2][1])))
                c = (end[0] - uxe * 4.0, end[1] - uye * 4.0)
                dw.line([c, c], stroke=C_EDGE, sw=1.0, cls="edge-circle")
                dw.rect(c[0] - 2.4, c[1] - 2.4, 4.8, 4.8, rx=2.4, fill="none",
                        stroke=C_EDGE, sw=1.0, cls="edge-circle")
        else:
            # arrowhead on the semantic target side
            ah = arrowhead_points(tip, vec)
            dw.polygon(ah, fill=C_EDGE, cls="edge-arrow")
            if rtype == "precedes":
                step = r.get("label") or sym.get("step", "")
                dw.text(path[0][0] + ux * 14, path[0][1] + uy * 14, str(step),
                        size=F_ELABEL, fill=C_EDGE, anchor="middle", weight="bold",
                        cls="edge-step")
        if is_bidir:
            v2 = (-ux, -uy)
            tip2 = (s[0] - v2[0] * 2.0, s[1] - v2[1] * 2.0)
            ah2 = arrowhead_points(tip2, v2)
            dw.polygon(ah2, fill=C_EDGE, cls="edge-arrow")
        if is_unknown:
            mid = path[len(path) // 2]
            dw.text(mid[0] + 8, mid[1] - 6, "?", size=F_ELABEL + 1, fill=C_EDGE,
                    anchor="middle", weight="bold", cls="edge-unknown")
        label = r.get("label")
        if label and not is_unknown:
            mid = path[len(path) // 2]
            lw = est_w(label, F_ELABEL)
            dw.rect(mid[0] - lw / 2 - 3, mid[1] - F_ELABEL / 2 - 2, lw + 6,
                    F_ELABEL + 4, rx=2, fill=C_WHITE, stroke="none", sw=0, cls="edge-label-bg")
            dw.text(mid[0], mid[1] + F_ELABEL * 0.35, label, size=F_ELABEL,
                    fill=C_EDGE, anchor="middle", cls="edge-label")
        dw.group_close()

    # legend
    if legend_h:
        lx = MARGIN
        ly = canvas_h - legend_h + 8
        dw.group_open(eid="legend", cls="legend", data={"generated-by": GENERATOR})
        dw.text(lx, ly + F_LEGEND, "Legend", size=F_LEGEND + 1, fill=C_TEXT,
                anchor="start", weight="bold", cls="legend-title")
        iy = ly + F_LEGEND + 14
        col_w = legend_col_w
        row_h = legend_row_h

        def legend_glyph(rt, gx, yy):
            sym = symbols.get("relations", {}).get(rt, {})
            dw.line([(gx, yy), (gx + 26, yy)], stroke=C_EDGE, sw=1.5,
                    dash="6,5" if rt == "indirect" else None, cls="legend-glyph")
            if rt == "inhibits":
                dw.line(bar_points((gx + 13, yy), (1, 0), 6), stroke=C_EDGE, sw=2.4, cls="legend-glyph")
            elif rt == "binds":
                dw.line([(gx + 11, yy), (gx + 15, yy)], stroke=C_EDGE, sw=1.0, cls="legend-glyph")
            else:
                dw.polygon(arrowhead_points((gx + 28, yy), (1, 0), 7), fill=C_EDGE, cls="legend-glyph")

        for idx, (kind, it) in enumerate(legend_items):
            col = idx // legend_rows
            row = idx % legend_rows
            gx = lx + 150 + col * col_w
            yy = iy + row * row_h + F_LEGEND * 0.35
            if kind == "rel":
                legend_glyph(it, gx, yy)
                lines = wrap_label("%s  %s" % (it, symbols.get("relations", {}).get(it, {}).get("meaning", "")),
                                   col_w - 46, F_LEGEND)
                for ln in lines:
                    dw.text(gx + 36, yy, ln, size=F_LEGEND, fill=C_TEXT,
                            anchor="start", cls="legend-text")
                    yy += F_LEGEND + 5
            elif kind == "node":
                dw.rect(gx, yy - F_LEGEND * 0.55, 26, F_LEGEND + 2, rx=4,
                        fill=node_color(it, palettes), stroke="#3E4C59", sw=0.8, cls="legend-glyph")
                lines = wrap_label("node type: %s" % it, col_w - 46, F_LEGEND)
                for ln in lines:
                    dw.text(gx + 36, yy, ln, size=F_LEGEND, fill=C_TEXT,
                            anchor="start", cls="legend-text")
                    yy += F_LEGEND + 5
            else:
                lines = wrap_label("%s: %s" % (it.get("key", "?"), it.get("meaning", "")),
                                   col_w - 20, F_LEGEND)
                for ln in lines:
                    dw.text(gx + 4, yy, ln, size=F_LEGEND, fill=C_TEXT,
                            anchor="start", cls="legend-text")
                    yy += F_LEGEND + 5
        dw.group_close()

    # layout report
    report = {
        "canvas": [canvas_w, canvas_h],
        "n_nodes": len(nodes),
        "n_relations": len(model.get("relations") or []),
        "n_groups": len(groups),
        "rank": {n.eid: rank[n.eid] for n in nodes},
        "back_edges": back,
        "group_boxes": {k: {kk: vv for kk, vv in v.items() if kk != "evidence"}
                        for k, v in group_boxes.items()},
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
        model = json.load(fh)
    from normalize import normalize_model
    normalize_model(model)
    findings = check_model(model)
    if findings["errors"]:
        print(json.dumps({"errors": findings["errors"], "warns": findings["warns"]}))
        return 1

    dw, report = render(model, skill_root, args.report)
    report["warnings"] = findings["warns"]
    report["canvas_expanded"] = bool(model.get("canvas_width") and
                                     dw.width > float(model["canvas_width"]))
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
