#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从带来源定位的 plan.json 生成同一画布的 SVG、PNG、PDF。

依赖：Python 3.8+、matplotlib。SVG 文本保持可编辑；非 chart 图在后处理阶段按
实体、关系、图例和阶段重建命名图层，并保留 data-plan-id 与来源属性。

用法：
  python3 svgdiagram.py PLAN.json --out-dir DIR [--only svg,png,pdf] [--dpi 200] [--font FAMILY]

退出码：0=请求的格式全部生成；1=至少一种失败。render_report.json 记录本次
plan 哈希、实际生成文件、文件哈希、字体和错误，不用旧文件冒充新结果。
"""
import argparse
import csv
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

MM_TO_PT = 72.0 / 25.4
KINDS = ("apparatus", "process", "route", "chart")
RELKINDS = ("pipe", "arrow", "bidir", "dashed", "recycle", "signal")
COLORS = {"material": "#1f77b4", "energy": "#d62728", "signal": "#2ca02c",
          "waste": "#7f7f7f", "entity_fill": "#eef3fb", "phase_fill": "#f5f7fa"}
SVG_NS = "http://www.w3.org/2000/svg"
INK_NS = "http://www.inkscape.org/namespaces/inkscape"
os.environ["SOURCE_DATE_EPOCH"] = "0"  # 固定 PDF/PS 的 CreationDate，支持确定性复跑


def mm(value):
    return float(value) * MM_TO_PT


def safe_id(value):
    result = re.sub(r"[^0-9A-Za-z_.-]+", "_", str(value)).strip("_")
    return result or "item"


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def is_cjk(char):
    return ("\u3400" <= char <= "\u9fff" or "\uf900" <= char <= "\ufaff"
            or "\u3000" <= char <= "\u303f" or "\uff00" <= char <= "\uffef")


def text_width_estimate(text, size_mm):
    units = sum(1.0 if is_cjk(c) else 0.56 for c in str(text))
    return units * float(size_mm)


def wrap_label(text, width_mm, size_mm=3.0, max_lines=3):
    """保守换行，保持原文，不自行缩写科学术语。"""
    text = str(text)
    if "\n" in text:
        return text
    if text_width_estimate(text, size_mm) <= width_mm:
        return text
    max_units = max(2.0, width_mm / size_mm)
    lines, current, units = [], "", 0.0
    for char in text:
        cost = 1.0 if is_cjk(char) else 0.56
        if current and units + cost > max_units:
            lines.append(current)
            current, units = "", 0.0
        current += char
        units += cost
        if len(lines) == max_lines - 1:
            break
    consumed = sum(len(x) for x in lines)
    if consumed < len(text):
        lines.append(text[consumed:])
    return "\n".join(lines)


def discover_cjk_fonts():
    candidates = ("Noto Sans CJK SC", "Source Han Sans SC", "WenQuanYi Zen Hei",
                  "WenQuanYi Micro Hei", "Noto Sans SC", "SimHei",
                  "Microsoft YaHei", "AR PL UMing CN", "PingFang SC")
    found = []
    try:
        import matplotlib.font_manager as fm
        installed = {f.name for f in fm.fontManager.ttflist}
        found.extend(x for x in candidates if x in installed)
    except Exception:
        pass
    if not found:
        try:
            out = subprocess.run(["fc-list", ":lang=zh", "family"],
                                 capture_output=True, text=True, timeout=10)
            for line in out.stdout.splitlines():
                name = line.strip().split(",")[0].strip()
                if name:
                    found.append(name)
        except Exception:
            pass
    return list(dict.fromkeys(x for x in found if x))


class Layout:
    """统一毫米坐标。显式坐标/网格优先，缺省布局不重叠。"""
    def __init__(self, plan):
        self.plan = plan
        meta = plan.get("meta", {})
        self.kind = meta.get("kind", "apparatus")
        self.canvas = [float(v) for v in meta.get("canvas_mm", [180, 130])]
        grid = plan.get("grid", {})
        self.cell = [float(v) for v in grid.get("cell_mm", [20, 16])]
        self.margin = [float(v) for v in grid.get("margin_mm", [10, 10])]
        self.entities = plan.get("entities", [])
        self.steps = plan.get("steps", [])
        self.phases = plan.get("phases", [])
        self.boxes = {}
        self._assign_explicit()
        if self.kind == "process":
            self._assign_process()
        elif self.kind == "route":
            self._assign_route()
        self._assign_grid_fallback()

    def _assign_explicit(self):
        for e in self.entities:
            eid = e["id"]
            if "xy_mm" in e and "wh_mm" in e:
                self.boxes[eid] = tuple(float(v) for v in e["xy_mm"] + e["wh_mm"])
            elif "cell" in e:
                c = e.get("cell", [0, 0])
                s = e.get("size_cells", [1, 1])
                self.boxes[eid] = (
                    self.margin[0] + c[0] * self.cell[0],
                    self.margin[1] + c[1] * self.cell[1],
                    max(4.0, s[0] * self.cell[0] * 0.76),
                    max(4.0, s[1] * self.cell[1] * 0.68))

    def _assign_process(self):
        order = [s.get("entity") for s in self.steps if s.get("entity")]
        order += [e["id"] for e in self.entities if e["id"] not in order]
        todo = [eid for eid in order if eid in {e["id"] for e in self.entities}
                and eid not in self.boxes]
        if not todo:
            return
        w, h = self.canvas
        top, bottom = 22.0, 14.0
        row = max(10.0, (h - top - bottom) / len(todo))
        box_h = min(13.0, row * 0.60)
        box_w = min(70.0, w * 0.46)
        for i, eid in enumerate(todo):
            self.boxes[eid] = ((w - box_w) / 2.0, top + i * row,
                               box_w, box_h)

    def _assign_route(self):
        used = set()
        for ph in self.phases:
            px, py, pw, phh = phase_box(self.plan, ph)
            members = list(ph.get("entities", []))
            for e in self.entities:
                if e.get("phase") == ph.get("id") and e["id"] not in members:
                    members.append(e["id"])
            members = [eid for eid in members if eid in {e["id"] for e in self.entities}
                       and eid not in self.boxes]
            top = py + 7 + (12 if ph.get("milestones") else 1)
            available = max(8.0, py + phh - top - 3)
            row = available / max(1, len(members))
            for j, eid in enumerate(members):
                bh = min(12.0, max(5.0, row * 0.62))
                self.boxes[eid] = (px + 3, top + j * row, max(8.0, pw - 6), bh)
                used.add(eid)

    def _assign_grid_fallback(self):
        todo = [e["id"] for e in self.entities if e["id"] not in self.boxes]
        if not todo:
            return
        w, h = self.canvas
        n = len(todo)
        cols = 1 if n <= 2 else (2 if n <= 6 else 3)
        rows = int(math.ceil(n / float(cols)))
        left, right = self.margin[0], max(self.margin[0], w - 45)
        top, bottom = 20.0, 14.0
        cw = max(18.0, (right - left) / cols)
        rh = max(18.0, (h - top - bottom) / rows)
        for i, eid in enumerate(todo):
            col, row = i % cols, i // cols
            bw, bh = cw * 0.76, min(16.0, rh * 0.55)
            self.boxes[eid] = (left + col * cw + (cw - bw) / 2,
                               top + row * rh, bw, bh)

    def box(self, eid):
        return self.boxes.get(eid, (10.0, 10.0, 24.0, 12.0))

    def port(self, eid, side, t=0.5):
        x, y, w, h = self.box(eid)
        if side == "n":
            return x + w * t, y
        if side == "s":
            return x + w * t, y + h
        if side == "w":
            return x, y + h * t
        return x + w, y + h * t


def nearest_side(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    dx = (bx + bw / 2) - (ax + aw / 2)
    dy = (by + bh / 2) - (ay + ah / 2)
    return ("e" if dx > 0 else "w") if abs(dx) > abs(dy) else ("s" if dy > 0 else "n")


def orthogonal(points):
    if not points:
        return []
    result = [points[0]]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x0 == x1 or y0 == y1:
            result.append((x1, y1))
        else:
            result.extend(((x1, y0), (x1, y1)))
    clean = []
    for p in result:
        if not clean or p != clean[-1]:
            clean.append(p)
    return clean


def relation_points(plan, layout, relation):
    """waypoints 仅是中间点；自动连接真实起止端口，避免断头线。"""
    a, b = layout.box(relation["from"]), layout.box(relation["to"])
    side_a = relation.get("port_from", "auto")
    side_b = relation.get("port_to", "auto")
    if side_a == "auto":
        side_a = nearest_side(a, b)
    if side_b == "auto":
        side_b = nearest_side(b, a)
    start = layout.port(relation["from"], side_a)
    end = layout.port(relation["to"], side_b)
    middle = [tuple(float(v) for v in p) for p in relation.get("waypoints", [])]
    if relation.get("kind") == "recycle" and relation["from"] == relation["to"]:
        x, y, w, h = a
        return [start, (x + w + 10, start[1]), (x + w + 10, y + h + 10),
                (end[0], y + h + 10), end]
    if relation.get("kind") == "recycle" and not middle:
        x1, y1, w1, h1 = b
        middle = [(max(start[0], end[0]) + 8, start[1]),
                  (max(start[0], end[0]) + 8, end[1])]
    elif not middle:
        if side_a in ("n", "s") and side_b in ("n", "s") and start[1] != end[1]:
            mid = (start[0] + end[0]) / 2
            middle = [(mid, start[1]), (mid, end[1])]
        elif side_a in ("e", "w") and side_b in ("e", "w") and start[0] != end[0]:
            mid = (start[1] + end[1]) / 2
            middle = [(start[0], mid), (end[0], mid)]
    points = orthogonal([start] + middle + [end])
    return points if len(points) >= 2 else [start, end]


def polyline_midpoint(points):
    lengths = [math.hypot(b[0] - a[0], b[1] - a[1])
               for a, b in zip(points, points[1:])]
    total = sum(lengths)
    if total <= 0:
        return points[len(points) // 2]
    target, traversed = total / 2.0, 0.0
    for (a, b), length in zip(zip(points, points[1:]), lengths):
        if traversed + length >= target and length > 0:
            ratio = (target - traversed) / length
            return a[0] + ratio * (b[0] - a[0]), a[1] + ratio * (b[1] - a[1])
        traversed += length
    return points[-1]


def phase_box(plan, phase):
    if "xy_mm" in phase and "wh_mm" in phase:
        return tuple(float(v) for v in phase["xy_mm"] + phase["wh_mm"])
    grid = plan.get("grid", {})
    cell = grid.get("cell_mm", [20, 16])
    margin = grid.get("margin_mm", [10, 10])
    c = phase.get("cell", [0, 0])
    s = phase.get("size_cells", [3, 4])
    return (margin[0] + c[0] * cell[0], margin[1] + c[1] * cell[1],
            max(12.0, s[0] * cell[0] - 3), max(16.0, s[1] * cell[1] - 3))


class Scene:
    def __init__(self, plan, font=None):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        self.plt = plt
        fonts = ([font] if font else []) + (discover_cjk_fonts() or ["sans-serif"])
        plt.rcParams.update({"font.sans-serif": fonts, "axes.unicode_minus": False,
                             "svg.fonttype": "none",
                             "svg.hashsalt": "apparatus-route-diagram-v4",
                             "pdf.fonttype": 42})
        self.plan = plan
        self.layout = Layout(plan)
        self.canvas = self.layout.canvas
        self.fig = plt.figure(figsize=(self.canvas[0] / 25.4, self.canvas[1] / 25.4))
        self.ax = self.fig.add_axes([0, 0, 1, 1])
        self.ax.set_xlim(0, self.canvas[0])
        self.ax.set_ylim(0, self.canvas[1])
        self.ax.invert_yaxis()
        self.ax.axis("off")
        self.registry = {}
        self.counts = {}

    def register(self, artist, layer, group=None, source=None):
        base = group or layer
        n = self.counts.get(base, 0) + 1
        self.counts[base] = n
        gid = "%s-%d" % (base, n)
        try:
            artist.set_gid(gid)
        except Exception:
            pass
        self.registry[gid] = {"layer": layer, "group": group,
                              "source": source or {}}
        return artist

    def text(self, x, y, text, layer, size=3.0, color="#111111", ha="center",
             va="center", weight=None, group=None, source=None, zorder=5):
        if text is None or text == "":
            return
        artist = self.ax.text(x, y, str(text), fontsize=mm(size), color=color,
                              ha=ha, va=va, fontweight=weight, zorder=zorder,
                              linespacing=1.15)
        self.register(artist, layer, group, source)

    def patch(self, artist, layer, group=None, source=None):
        self.ax.add_patch(artist)
        self.register(artist, layer, group, source)

    def line(self, points, color, kind, layer="connections", group=None,
             source=None, bidirectional=False):
        if len(points) < 2:
            return
        from matplotlib.patches import FancyArrowPatch
        ls = {"dashed": "--", "signal": ":"}.get(kind, "-")
        line = self.ax.plot([p[0] for p in points], [p[1] for p in points],
                            color=color, lw=mm(0.48), ls=ls, zorder=3)[0]
        self.register(line, layer, group, source)
        arrow = FancyArrowPatch(points[-2], points[-1], arrowstyle="-|>",
                                mutation_scale=11, color=color, lw=mm(0.48),
                                linestyle=ls, shrinkA=0, shrinkB=0, zorder=4)
        self.patch(arrow, layer, group, source)
        if bidirectional:
            arrow2 = FancyArrowPatch(points[1], points[0], arrowstyle="-|>",
                                     mutation_scale=11, color=color, lw=mm(0.48),
                                     linestyle=ls, shrinkA=0, shrinkB=0, zorder=4)
            self.patch(arrow2, layer, group, source)

    def draw(self):
        self._draw_phases()
        self._draw_entities()
        self._draw_relations()
        self._draw_legend()
        self._draw_title()

    def _draw_phases(self):
        from matplotlib.patches import FancyBboxPatch, Polygon
        for ph in self.plan.get("phases", []):
            x, y, w, h = phase_box(self.plan, ph)
            gid = "phase-" + safe_id(ph.get("id", "phase"))
            patch = FancyBboxPatch((x, y), w, h,
                                   boxstyle="round,pad=0,rounding_size=1",
                                   facecolor=ph.get("fill", COLORS["phase_fill"]),
                                   edgecolor="#999999", lw=mm(0.25), zorder=0)
            self.patch(patch, "phases", gid, ph.get("source"))
            self.text(x + w / 2, y + 4, ph.get("title", ""), "phases", size=3.2,
                      weight="bold", group=gid, source=ph.get("source"))
            milestones = ph.get("milestones", [])
            for i, ms in enumerate(milestones):
                mx = x + w / (len(milestones) + 1) * (i + 1)
                mid = "milestone-" + safe_id(ms.get("id", i + 1))
                poly = Polygon([(mx, y + 7), (mx + 3, y + 10), (mx, y + 13),
                                (mx - 3, y + 10)], facecolor="#fff7e6",
                               edgecolor="#d4a017", lw=mm(0.35), zorder=1)
                self.patch(poly, "phases", mid, ms.get("source") or ph.get("source"))
                self.text(mx, y + 16, ms.get("label", ""), "phases", size=2.2,
                          color="#7a5c00", group=mid,
                          source=ms.get("source") or ph.get("source"))

    def _draw_entities(self):
        from matplotlib.patches import Circle, Ellipse, FancyBboxPatch, Polygon, Rectangle
        step_map = {s.get("entity"): s for s in self.plan.get("steps", [])}
        for e in self.plan.get("entities", []):
            eid = e["id"]
            x, y, w, h = self.layout.box(eid)
            shape = e.get("shape", "box")
            fill = e.get("fill", COLORS["entity_fill"])
            stroke = e.get("stroke", "#333333")
            gid = "entity-" + safe_id(eid)
            src = e.get("source")
            label = wrap_label(e.get("label", eid), max(8.0, w - 4), 2.8)
            if shape == "step":
                artist = Circle((x + w / 2, y + h / 2), min(w, h) / 2,
                                facecolor=fill, edgecolor=stroke, lw=mm(0.4), zorder=2)
                self.patch(artist, "entities", gid, src)
            elif shape == "diamond":
                artist = Polygon([(x + w / 2, y), (x + w, y + h / 2),
                                  (x + w / 2, y + h), (x, y + h / 2)],
                                 facecolor=fill, edgecolor=stroke, lw=mm(0.4), zorder=2)
                self.patch(artist, "entities", gid, src)
            elif shape == "cylinder":
                ry = min(w / 5, h / 5)
                body = Rectangle((x, y + ry), w, h - 2 * ry, facecolor=fill,
                                 edgecolor=stroke, lw=mm(0.4), zorder=2)
                self.patch(body, "entities", gid, src)
                for yy in (y + ry, y + h - ry):
                    ell = Ellipse((x + w / 2, yy), w, 2 * ry, facecolor=fill,
                                  edgecolor=stroke, lw=mm(0.4), zorder=2)
                    self.patch(ell, "entities", gid, src)
            elif shape == "ellipse":
                artist = Ellipse((x + w / 2, y + h / 2), w, h, facecolor=fill,
                                 edgecolor=stroke, lw=mm(0.4), zorder=2)
                self.patch(artist, "entities", gid, src)
            elif shape in ("pump", "sensor"):
                artist = Ellipse((x + w / 2, y + h / 2), w, h, facecolor=fill,
                                 edgecolor=stroke, lw=mm(0.4), zorder=2)
                self.patch(artist, "entities", gid, src)
            else:
                artist = FancyBboxPatch((x, y), w, h,
                                        boxstyle="round,pad=0,rounding_size=1.2",
                                        facecolor=fill, edgecolor=stroke,
                                        lw=mm(0.4), linestyle="--" if shape == "note" else "-",
                                        zorder=2)
                self.patch(artist, "entities", gid, src)
            self.text(x + w / 2, y + h / 2, label, "entities", size=2.8,
                      group=gid, source=src)
            if e.get("note"):
                self.text(x + w / 2, y + h + 2.5, e["note"], "labels", size=2.1,
                          color="#555555", group=gid, source=e.get("note_source") or src)
            if e.get("uncertain"):
                self.text(x + w + 1.2, y + 1.8, "?", "annotations", size=3.0,
                          color="#d62728", weight="bold", group=gid, source=src)
            if eid in step_map:
                st = step_map[eid]
                sg = "step-" + safe_id(st.get("n", eid))
                circ = Circle((x + 1.0, y + 1.0), 3.0, facecolor="#1f77b4",
                              edgecolor="white", lw=mm(0.3), zorder=6)
                self.patch(circ, "labels", sg, st.get("source"))
                self.text(x + 1.0, y + 1.1, st.get("n"), "labels", size=2.3,
                          color="white", weight="bold", group=sg, source=st.get("source"),
                          zorder=7)
                if st.get("label") and st.get("label") != e.get("label"):
                    self.text(x + w / 2, y + h + 5.3, st["label"], "labels", size=2.2,
                              group=sg, source=st.get("source"))

    def _draw_relations(self):
        for r in self.plan.get("relations", []):
            gid = "relation-" + safe_id(r.get("id", "r"))
            color = r.get("color", COLORS["material"])
            kind = r.get("kind", "arrow")
            pts = relation_points(self.plan, self.layout, r)
            self.line(pts, color, kind, group=gid, source=r.get("source"),
                      bidirectional=(kind == "bidir"))
            if r.get("label"):
                mid = polyline_midpoint(pts)
                self.text(mid[0], mid[1] - 2.0, r["label"], "labels", size=2.4,
                          color=color, group=gid, source=r.get("source"))
            if r.get("uncertain"):
                mid = polyline_midpoint(pts)
                self.text(mid[0] + 2, mid[1] + 2, "?", "annotations", size=2.8,
                          color="#d62728", weight="bold", group=gid, source=r.get("source"))

    def _draw_legend(self):
        items = self.plan.get("legend", [])
        if not items:
            return
        w, _ = self.canvas
        x0, y0 = w - 43, 10
        for i, item in enumerate(items):
            y = y0 + 7 * i
            color = item.get("color", "#333333")
            style = item.get("style", "solid")
            kind = "dashed" if style == "dashed" else "arrow"
            gid = "legend-" + safe_id(item.get("key", i + 1))
            self.line([(x0, y), (x0 + 10, y)], color, kind, layer="legend",
                      group=gid, bidirectional=False)
            self.text(x0 + 13, y + 0.5, item.get("label", ""), "legend", size=2.4,
                      color="#333333", ha="left", group=gid)

    def _draw_title(self):
        meta = self.plan.get("meta", {})
        if meta.get("title"):
            self.text(8, 7, meta["title"], "background", size=4.0, weight="bold",
                      ha="left", group="title")
        if self.plan.get("provenance"):
            self.text(8, self.canvas[1] - 4, wrap_label(self.plan["provenance"],
                      self.canvas[0] - 16, 2.1, max_lines=2), "background",
                      size=2.1, color="#555555", ha="left", group="provenance")

    def save(self, out_svg, out_png, out_pdf, only, metadata, dpi=200):
        produced, errors = {}, {}
        self.draw()
        targets = {"svg": out_svg, "png": out_png, "pdf": out_pdf}
        for fmt in ("svg", "png", "pdf"):
            if fmt not in only:
                continue
            try:
                if fmt == "svg":
                    raw = out_svg + ".raw"
                    self.fig.savefig(raw, facecolor="white", metadata=metadata,
                                     format="svg")
                    layer_svg(raw, out_svg, self.registry)
                    os.unlink(raw)
                else:
                    kwargs = {"dpi": dpi} if fmt == "png" else {}
                    self.fig.savefig(targets[fmt], facecolor="white",
                                     metadata=metadata, **kwargs)
                produced[fmt] = targets[fmt]
            except Exception as ex:
                errors[fmt] = "%s: %s" % (type(ex).__name__, ex)
        self.plt.close(self.fig)
        return produced, errors


def layer_svg(raw_path, out_path, registry):
    """将 Matplotlib 艺术家重组成 Inkscape 图层；不改变任何几何。"""
    ET.register_namespace("", SVG_NS)
    ET.register_namespace("inkscape", INK_NS)
    tree = ET.parse(raw_path)
    root = tree.getroot()
    parents = {child: parent for parent in root.iter() for child in parent}
    groups = {}
    for element in list(root.iter()):
        gid = element.get("id")
        if gid not in registry or element not in parents:
            continue
        info = registry[gid]
        layer, group = info["layer"], info.get("group") or info["layer"]
        key = (layer, group)
        groups.setdefault(key, []).append(element)
    layers = {}
    for layer_name in ("background", "phases", "entities", "connections",
                       "labels", "legend", "annotations"):
        lg = ET.Element("{%s}g" % SVG_NS, {
            "id": "layer-" + layer_name,
            "{%s}groupmode" % INK_NS: "layer",
            "{%s}label" % INK_NS: layer_name})
        layers[layer_name] = lg
    grouped = {}
    for (layer_name, group_name), elements in groups.items():
        if group_name not in grouped:
            group = ET.Element("{%s}g" % SVG_NS, {"id": group_name})
            first_source = registry[elements[0].get("id")].get("source") or {}
            if isinstance(first_source, dict):
                for key, attr in (("file", "data-source-file"),
                                  ("page", "data-source-page"),
                                  ("mode", "data-source-mode")):
                    if first_source.get(key) is not None:
                        group.set(attr, str(first_source[key]))
            grouped[group_name] = group
            layers.setdefault(layer_name, layers["annotations"]).append(group)
        for element in elements:
            parent = parents[element]
            parent.remove(element)
            grouped[group_name].append(element)
    for layer_name in ("background", "phases", "entities", "connections",
                       "labels", "legend", "annotations"):
        root.append(layers[layer_name])
    tree.write(out_path, encoding="utf-8", xml_declaration=True)


def chart_records(plan, plan_dir):
    """返回渲染将使用的逐点记录，原始字符串与数值分开，避免手工转录。"""
    chart = plan.get("chart", {})
    csv_path = chart.get("csv", "")
    if not os.path.isabs(csv_path):
        csv_path = os.path.join(plan_dir, csv_path)
    if not os.path.exists(csv_path):
        raise ValueError("chart.csv 文件不存在: %s" % csv_path)
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError("chart.csv 为空或没有表头")
    records = []
    for series_index, series in enumerate(chart.get("series", [])):
        xcol, ycol = series.get("x"), series.get("y")
        if not xcol or not ycol:
            raise ValueError("chart.series[%d] 缺少 x/y 列名" % series_index)
        if xcol not in rows[0] or ycol not in rows[0]:
            raise ValueError("CSV 缺少列 %s 或 %s" % (xcol, ycol))
        for row_index, row in enumerate(rows, start=2):
            x_raw, y_raw = row.get(xcol, ""), row.get(ycol, "")
            try:
                y = float(y_raw)
                x = float(x_raw)
                x_numeric = True
            except ValueError:
                try:
                    y = float(y_raw)
                except ValueError:
                    raise ValueError("第%d行 y 值不是数值: %r" % (row_index, y_raw))
                x, x_numeric = x_raw, False
            records.append({"row": row_index, "series_index": series_index,
                            "series": series.get("name", ycol),
                            "x_column": xcol, "y_column": ycol,
                            "x_raw": x_raw, "y_raw": y_raw,
                            "x_value": x, "y_value": y,
                            "x_numeric": x_numeric,
                            "type": series.get("type", chart.get("type", "line"))})
    return csv_path, records


def render_chart(plan, plan_dir, out_svg, out_png, out_pdf, only, dpi, font, metadata):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.sans-serif": ([font] if font else []) +
                         (discover_cjk_fonts() or ["sans-serif"]),
                         "axes.unicode_minus": False, "svg.fonttype": "none",
                         "svg.hashsalt": "apparatus-route-diagram-v4",
                         "pdf.fonttype": 42})
    csv_path, records = chart_records(plan, plan_dir)
    chart = plan.get("chart", {})
    width, height = plan.get("meta", {}).get("canvas_mm", [150, 100])
    fig, ax = plt.subplots(figsize=(width / 25.4, height / 25.4))
    categories = list(dict.fromkeys(str(r["x_raw"]) for r in records
                                    if not r["x_numeric"]))
    category_pos = {v: i for i, v in enumerate(categories)}
    series_list = chart.get("series", [])
    for si, series in enumerate(series_list):
        pts = [r for r in records if r["series_index"] == si]
        xs = [r["x_value"] if r["x_numeric"] else category_pos[str(r["x_raw"])]
              for r in pts]
        ys = [r["y_value"] for r in pts]
        typ = series.get("type", chart.get("type", "line"))
        color = series.get("color", "#1f77b4")
        name = series.get("name", series.get("y"))
        if typ == "bar":
            offset = (si - (len(series_list) - 1) / 2.0) * 0.8 / max(1, len(series_list))
            ax.bar([x + offset for x in xs], ys, width=0.8 / max(1, len(series_list)),
                   color=color, label=name)
        elif typ == "scatter":
            ax.scatter(xs, ys, s=24, color=color, label=name,
                       marker=series.get("marker", "o"))
        elif typ == "line":
            ax.plot(xs, ys, color=color, lw=1.4, marker=series.get("marker", "o"),
                    ms=4, label=name)
        else:
            raise ValueError("不支持的 chart.type: %r（支持 line/scatter/bar）" % typ)
    if categories:
        ax.set_xticks(range(len(categories)))
        ax.set_xticklabels(categories)
    ax.set_xlabel(chart.get("x_label", ""))
    ax.set_ylabel(chart.get("y_label", ""))
    if chart.get("title"):
        ax.set_title(chart["title"])
    if series_list:
        ax.legend(fontsize=7)
    ax.grid(True, lw=0.4, alpha=0.5)
    fig.tight_layout()
    produced, errors = {}, {}
    for fmt, path in (("svg", out_svg), ("png", out_png), ("pdf", out_pdf)):
        if fmt not in only:
            continue
        try:
            kwargs = {"dpi": dpi} if fmt == "png" else {}
            fig.savefig(path, facecolor="white", metadata=metadata, **kwargs)
            produced[fmt] = path
        except Exception as ex:
            errors[fmt] = "%s: %s" % (type(ex).__name__, ex)
    plt.close(fig)
    encoding = {"csv": chart.get("csv"), "rows": records,
                "note": "由渲染器自动从实际CSV生成；x_raw/y_raw保留原始字符串。"}
    return produced, errors, encoding


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("plan")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--only", default="svg,png,pdf")
    parser.add_argument("--dpi", type=int, default=200)
    parser.add_argument("--font", default=None)
    args = parser.parse_args()
    only = {x.strip() for x in args.only.split(",") if x.strip() and x.strip() in
            ("svg", "png", "pdf")}
    if not only:
        parser.error("--only 至少包含 svg/png/pdf 之一")
    os.makedirs(args.out_dir, exist_ok=True)
    plan_path = os.path.abspath(args.plan)
    report = {"plan_sha256": None, "deterministic": None,
              "requested_formats": sorted(only), "files": {}, "errors": {},
              "fonts": discover_cjk_fonts(), "font_override": args.font,
              "dpi": args.dpi, "source_date_epoch": os.environ["SOURCE_DATE_EPOCH"]}
    try:
        with open(plan_path, "rb") as f:
            raw_plan = f.read()
        report["plan_sha256"] = hashlib.sha256(raw_plan).hexdigest()
        plan = json.loads(raw_plan.decode("utf-8"))
        kind = plan.get("meta", {}).get("kind", "apparatus")
        if kind not in KINDS:
            raise ValueError("meta.kind 必须属于 %s，实际 %r" % (KINDS, kind))
        metadata = {"Date": None, "Creator": "", "Keywords": "", "Title": ""}
        with tempfile.TemporaryDirectory(prefix=".render-", dir=args.out_dir) as td:
            paths = {fmt: os.path.join(td, "diagram." + fmt)
                     for fmt in ("svg", "png", "pdf")}
            encoding = None
            if kind == "chart":
                produced, errors, encoding = render_chart(
                    plan, os.path.dirname(plan_path), paths["svg"], paths["png"],
                    paths["pdf"], only, args.dpi, args.font, metadata)
            else:
                try:
                    scene = Scene(plan, font=args.font)
                except ImportError as ex:
                    raise RuntimeError("缺少必需依赖 matplotlib: %s" % ex)
                produced, errors = scene.save(paths["svg"], paths["png"],
                                              paths["pdf"], only, metadata,
                                              dpi=args.dpi)
            report["errors"] = errors
            for fmt, path in produced.items():
                dest = os.path.join(args.out_dir, "diagram." + fmt)
                os.replace(path, dest)
                report["files"]["diagram." + fmt] = {
                    "bytes": os.path.getsize(dest), "sha256": sha256_file(dest)}
            if encoding is not None:
                dest = os.path.join(args.out_dir, "data_encoding.json")
                with open(dest, "w", encoding="utf-8") as f:
                    json.dump(encoding, f, ensure_ascii=False, indent=1)
                report["files"]["data_encoding.json"] = {
                    "bytes": os.path.getsize(dest), "sha256": sha256_file(dest)}
        with open(os.path.join(args.out_dir, "render_report.json"), "w",
                  encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
        print(json.dumps(report, ensure_ascii=False))
        return 1 if report["errors"] or len(report["files"]) < len(only) else 0
    except Exception as ex:
        report["errors"]["fatal"] = "%s: %s" % (type(ex).__name__, ex)
        try:
            with open(os.path.join(args.out_dir, "render_report.json"), "w",
                      encoding="utf-8") as f:
                json.dump(report, f, ensure_ascii=False, indent=1)
        finally:
            sys.stderr.write("[error] %s\n" % report["errors"]["fatal"])
        return 1


if __name__ == "__main__":
    sys.exit(main())
