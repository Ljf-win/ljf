#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
svgdiagram.py — 由结构化图稿计划 (plan.json) 生成科研图的渲染器。

输入: 一份 plan.json（实体、连接、步骤、图例、来源锚点、不确定性标记）。
输出: 可编辑分层 SVG（Inkscape 图层 + 可编辑文本）与 PNG/PDF 预览,
      以及 render_report.json（字体、尺寸、告警）。

同一 plan.json 重复运行产生字节级一致的输出（无时间戳、无随机 id），满足可复跑要求。

用法:
  python3 svgdiagram.py PLAN.json --out-dir DIR [--only svg,png,pdf] [--dpi 200] [--font FAMILY]
退出码: 0 成功; 1 失败（错误写入 stderr 与 render_report.json）。

依赖: Python 3.8+ 标准库; PNG/PDF 需要 matplotlib（缺失时仍产出 SVG 并在报告中说明）。
"""
import argparse
import csv
import json
import os
import subprocess
import sys

MM2PX = 3.7795275590551185  # 96 dpi
KINDS = ("apparatus", "process", "route", "chart")
DEFAULT_COLORS = {
    "material": "#1f77b4", "energy": "#d62728", "signal": "#2ca02c",
    "waste": "#7f7f7f", "entity_fill": "#eef3fb", "phase_fill": "#f5f7fa",
}

WARNINGS = []


def warn(msg):
    sys.stderr.write("[warn] %s\n" % msg)
    WARNINGS.append(msg)


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


# ---------------------------------------------------------------------------
# 字体发现: matplotlib 已知中文字体 > fc-list > 通用回退
# ---------------------------------------------------------------------------
def discover_cjk_fonts():
    fams = []
    try:
        import matplotlib.font_manager as fm
        installed = {f.name for f in fm.fontManager.ttflist}
        for cand in ("Noto Sans CJK SC", "Source Han Sans SC", "WenQuanYi Zen Hei",
                     "WenQuanYi Micro Hei", "Noto Sans SC", "SimHei",
                     "Microsoft YaHei", "AR PL UMing CN", "PingFang SC"):
            if cand in installed:
                fams.append(cand)
    except Exception:
        pass
    if not fams:
        try:
            out = subprocess.run(["fc-list", ":lang=zh", "family"],
                                 capture_output=True, text=True, timeout=10)
            for line in out.stdout.splitlines():
                name = line.strip().split(",")[0].strip()
                if name:
                    fams.append(name)
        except Exception:
            pass
    seen, uniq = set(), []
    for f in fams:
        if f and f not in seen:
            seen.add(f)
            uniq.append(f)
    return uniq


FONT_CANDIDATES = discover_cjk_fonts()
FONT_FAMILY = None


def font_stack():
    fams = [FONT_FAMILY] if FONT_FAMILY else FONT_CANDIDATES
    fams = [f for f in fams if f]
    return ", ".join("'%s'" % f for f in fams) + ", sans-serif" if fams \
        else "sans-serif"


def font_primary():
    if FONT_FAMILY:
        return FONT_FAMILY
    return FONT_CANDIDATES[0] if FONT_CANDIDATES else None


# ---------------------------------------------------------------------------
# 布局: 网格单元 -> 毫米坐标。显式坐标优先, 否则按图类自动布。
# ---------------------------------------------------------------------------
class Layout:
    def __init__(self, plan):
        self.plan = plan
        m = plan.get("meta", {})
        self.kind = m.get("kind", "apparatus")
        self.canvas_mm = [float(v) for v in m.get("canvas_mm", [180, 130])]
        g = plan.get("grid", {})
        self.cell_mm = [float(v) for v in g.get("cell_mm", [20, 16])]
        self.margin_mm = [float(v) for v in g.get("margin_mm", [10, 10])]
        self.entities = plan.get("entities", [])
        self.relations = plan.get("relations", [])
        self.phases = plan.get("phases", [])
        self.steps = plan.get("steps", [])
        self._cells, self._sizes = {}, {}
        self._assign()

    def _assign(self):
        cell, marg = self.cell_mm, self.margin_mm
        for e in self.entities:
            eid = e["id"]
            if "xy_mm" in e and "wh_mm" in e:
                self._cells[eid] = [float(v) for v in e["xy_mm"]]
                self._sizes[eid] = [float(v) for v in e["wh_mm"]]
            elif "cell" in e:
                c, s = e.get("cell", [0, 0]), e.get("size_cells", [1, 1])
                self._cells[eid] = [marg[0] + c[0] * cell[0],
                                    marg[1] + c[1] * cell[1]]
                self._sizes[eid] = [s[0] * cell[0] - cell[0] * 0.25,
                                    s[1] * cell[1] - cell[1] * 0.25]
        auto = [e["id"] for e in self.entities if e["id"] not in self._cells]
        if self.kind == "process":
            order = [s.get("entity") for s in self.steps
                     if s.get("entity") in auto]
            order += [eid for eid in auto if eid not in order]
            for i, eid in enumerate(order):
                self._cells[eid] = [marg[0] + cell[0] * 0.8,
                                    marg[1] + 4 + i * cell[1] * 1.05]
                self._sizes[eid] = [cell[0] * 2.2, cell[1] * 0.9]
        elif self.kind == "route":
            # 实体放进所属阶段带内部, 从上到下排
            by_phase = {}
            for e in self.entities:
                by_phase.setdefault(e.get("phase"), []).append(e["id"])
            for ph in self.phases:
                px, py, pw, phh = phase_box(self.plan, ph)
                for j, eid in enumerate(by_phase.get(ph["id"], [])):
                    if eid in self._cells:
                        continue
                    self._cells[eid] = [px + 2, py + 6 + j * cell[1] * 1.15]
                    self._sizes[eid] = [min(cell[0] * 1.8, pw - 4), cell[1] * 0.9]
            # 未挂阶段或阶段缺失的实体, 按列放
            placed = set(self._cells)
            cnt = {}
            for e in self.entities:
                if e["id"] in placed:
                    continue
                col = e.get("phase", 0) if isinstance(e.get("phase"), int) else 0
                row = cnt.get(col, 0)
                cnt[col] = row + 1
                self._cells[e["id"]] = [marg[0] + col * cell[0],
                                        marg[1] + 8 + row * cell[1] * 1.15]
                self._sizes[e["id"]] = [cell[0] * 1.8, cell[1] * 0.9]
        else:  # apparatus: 缺省两列网格
            for i, eid in enumerate(auto):
                col, row = i % 2, i // 2
                self._cells[eid] = [marg[0] + col * cell[0],
                                    marg[1] + row * cell[1] * 1.1]
                self._sizes[eid] = [cell[0] * 1.8, cell[1] * 0.9]

    def box(self, eid):
        x, y = self._cells.get(eid, [10, 10])
        w, h = self._sizes.get(eid, [20, 10])
        return x, y, w, h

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
    xa, ya, wa, ha = a
    bx, by, bw, bh = b
    dx = (bx + bw / 2) - (xa + wa / 2)
    dy = (by + bh / 2) - (ya + ha / 2)
    if abs(dx) > abs(dy):
        return ("e", 0.5) if dx > 0 else ("w", 0.5)
    return ("s", 0.5) if dy > 0 else ("n", 0.5)


def orthogonal(pts):
    out = [pts[0]]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 == x1 or y0 == y1:
            out.append((x1, y1))
        else:
            out.append((x1, y0))
            out.append((x1, y1))
    return out


def phase_box(plan, ph):
    if "xy_mm" in ph and "wh_mm" in ph:
        return ph["xy_mm"][0], ph["xy_mm"][1], ph["wh_mm"][0], ph["wh_mm"][1]
    g = plan.get("grid", {})
    cell = g.get("cell_mm", [20, 16])
    marg = g.get("margin_mm", [10, 10])
    c = ph.get("cell", [0, 0])
    s = ph.get("size_cells", [3, 4])
    return (marg[0] + c[0] * cell[0], marg[1] + c[1] * cell[1],
            s[0] * cell[0] - cell[0] * 0.2, s[1] * cell[1] - cell[1] * 0.2)


# ---------------------------------------------------------------------------
# SVG 构建（分层、确定性 id）
# ---------------------------------------------------------------------------
class Svg:
    def __init__(self, layout, font_stack, title="", provenance=""):
        self.l = layout
        self.w, self.h = layout.canvas_mm
        self.font = font_stack
        self.title = title
        self.provenance = provenance
        self.defs = []
        self.groups = {}
        self._markers = {}

    def add(self, group, xml):
        self.groups.setdefault(group, []).append(xml)

    def marker_for(self, color):
        if color not in self._markers:
            mid = "ar%d" % (len(self._markers) + 1)
            self.defs.append(
                "<marker id='%s' viewBox='0 0 10 10' refX='8' refY='5' "
                "markerWidth='7' markerHeight='7' orient='auto-start-reverse'>"
                "<path d='M 0 0 L 10 5 L 0 10 z' fill='%s'/></marker>"
                % (mid, color))
            self._markers[color] = mid
        return "url(#%s)" % self._markers[color]

    def rect(self, group, x, y, w, h, fill, stroke, sw=1.0, rx=1.5, dash=None):
        d = " stroke-dasharray='%s'" % dash if dash else ""
        self.add(group, "<rect x='%.2f' y='%.2f' width='%.2f' height='%.2f' "
                 "fill='%s' stroke='%s' stroke-width='%.2f' rx='%.2f'%s/>"
                 % (x, y, w, h, fill, stroke, sw, rx, d))

    def text(self, group, x, y, s, size, anchor="middle", fill="#111111",
             weight=None, italic=False):
        st = " font-weight='bold'" if weight else ""
        it = " font-style='italic'" if italic else ""
        lines = str(s).split("\n")
        ts = ""
        for i, ln in enumerate(lines):
            if len(lines) > 1:
                dy = (i - (len(lines) - 1) / 2) * size * 1.25
                tsp = "<tspan x='%.2f' dy='%.2f'>%s</tspan>" % (x, dy, esc(ln))
            else:
                tsp = esc(ln)
            ts += tsp
        self.add(group, "<text x='%.2f' y='%.2f' font-family=\"%s\" font-size='%.2f' "
                 "text-anchor='%s' fill='%s'%s%s%s>%s</text>"
                 % (x, y, self.font, size, anchor, fill, st, it, "", ts))

    def line(self, group, pts, stroke, sw, dash=None, marker_start=None,
             marker_end=None):
        d = " stroke-dasharray='%s'" % dash if dash else ""
        ms = " marker-start='%s'" % marker_start if marker_start else ""
        me = " marker-end='%s'" % marker_end if marker_end else ""
        p = " ".join("%.2f,%.2f" % (x, y) for x, y in pts)
        self.add(group, "<polyline points='%s' fill='none' stroke='%s' "
                 "stroke-width='%.2f'%s%s%s/>" % (p, stroke, sw, d, ms, me))

    def to_xml(self):
        parts = []
        parts.append("<?xml version='1.0' encoding='UTF-8'?>")
        parts.append("<svg xmlns='http://www.w3.org/2000/svg' "
                     "xmlns:inkscape='http://www.inkscape.org/namespaces/inkscape' "
                     "width='%.2fmm' height='%.2fmm' viewBox='0 0 %.2f %.2f'>"
                     % (self.w, self.h, self.w * MM2PX, self.h * MM2PX))
        parts.append("<defs>%s</defs>" % "".join(self.defs))
        parts.append("<metadata>source: %s</metadata>" % esc(self.provenance))
        if self.title:
            self.text("background", 10, 8, self.title, 11, anchor="start",
                      weight=True)
        if self.provenance:
            self.text("background", 10, self.h - 3.5, self.provenance, 6.5,
                      anchor="start", fill="#555555")
        for g in ("background", "phases", "entities", "connections", "labels",
                  "legend", "annotations"):
            parts.append("<g inkscape:groupmode='layer' inkscape:label='%s' "
                         "id='layer-%s'>" % (g, g))
            parts.extend(self.groups.get(g, []))
            parts.append("</g>")
        parts.append("</svg>")
        return "\n".join(parts)


# ---------------------------------------------------------------------------
# 图元绘制
# ---------------------------------------------------------------------------
def draw_entity(svg, e):
    lid = e["id"]
    x, y, w, h = svg.l.box(lid)
    shape = e.get("shape", "box")
    fill = e.get("fill", DEFAULT_COLORS["entity_fill"])
    stroke = e.get("stroke", "#333333")
    label = e.get("label", lid)
    if shape == "step":
        r = min(w, h) / 2
        cx, cy = x + w / 2, y + h / 2
        svg.add("entities", "<circle cx='%.2f' cy='%.2f' r='%.2f' fill='%s' "
                "stroke='%s' stroke-width='1.2'/>" % (cx, cy, r, fill, stroke))
        svg.text("entities", cx, cy + h * 0.10, label, h * 0.40, fill="#ffffff",
                 weight=True)
        if e.get("note"):
            svg.text("entities", cx, y + h + 3, e["note"], h * 0.34,
                     fill="#333333")
        _uncertain(svg, x, y, w, h, e)
        return
    if shape == "diamond":
        cx, cy = x + w / 2, y + h / 2
        p = "%.2f,%.2f %.2f,%.2f %.2f,%.2f %.2f,%.2f" % (
            cx, y, x + w, cy, cx, y + h, x, cy)
        svg.add("entities", "<polygon points='%s' fill='%s' stroke='%s' "
                "stroke-width='1.2'/>" % (p, fill, stroke))
        svg.text("entities", cx, cy + 2.5, label, h * 0.34)
    elif shape == "cylinder":
        ry = min(w / 4, h / 4)
        body = ("<path d='M %.2f %.2f L %.2f %.2f A %.2f %.2f 0 0 1 %.2f %.2f "
                "L %.2f %.2f A %.2f %.2f 0 0 1 %.2f %.2f Z' fill='%s' stroke='%s' "
                "stroke-width='1.2'/>" % (x, y + ry, x, y + h - ry, w / 2, ry,
                                          x + w, y + h - ry, x + w, y + ry,
                                          w / 2, ry, x, y + ry, fill, stroke))
        top = ("<ellipse cx='%.2f' cy='%.2f' rx='%.2f' ry='%.2f' fill='none' "
               "stroke='%s' stroke-width='1.2'/>" % (x + w / 2, y + ry,
                                                     w / 2, ry, stroke))
        svg.add("entities", body)
        svg.add("entities", top)
        svg.text("entities", x + w / 2, y + h / 2 + 2, label, h * 0.30)
    elif shape in ("tank", "pump", "valve", "sensor", "source", "sink"):
        svg.rect("entities", x, y, w, h, fill, stroke)
        sub = {"tank": "罐", "pump": "泵", "valve": "阀", "sensor": "检测",
               "source": "进", "sink": "出"}.get(shape, "")
        svg.text("entities", x + w / 2, y + h / 2 - h * 0.10, label, h * 0.32)
        svg.text("entities", x + w / 2, y + h / 2 + h * 0.26, sub, h * 0.22,
                 fill="#666666")
    elif shape == "ellipse":
        svg.add("entities", "<ellipse cx='%.2f' cy='%.2f' rx='%.2f' ry='%.2f' "
                "fill='%s' stroke='%s' stroke-width='1.2'/>"
                % (x + w / 2, y + h / 2, w / 2, h / 2, fill, stroke))
        svg.text("entities", x + w / 2, y + h / 2 + 2.5, label, h * 0.34)
    else:  # box / note / phase / milestone
        dash = "4,3" if shape == "note" else None
        sw = 0.8 if shape == "phase" else 1.2
        svg.rect("entities", x, y, w, h, fill, stroke, sw=sw, dash=dash)
        svg.text("entities", x + w / 2, y + h / 2 + 2.5, label, h * 0.32)
    if e.get("note") and shape not in ("step",):
        svg.text("entities", x + w / 2, y + h + 3.2, e["note"], h * 0.28,
                 fill="#555555")
    _uncertain(svg, x, y, w, h, e)


def _uncertain(svg, x, y, w, h, e):
    if e.get("uncertain"):
        svg.text("annotations", x + w + 1.5, y + 2.5, "?", 8, fill="#d62728",
                 weight=True)


def draw_relation(svg, r):
    a, b = svg.l.box(r["from"]), svg.l.box(r["to"])
    kind = r.get("kind", "arrow")
    color = r.get("color", DEFAULT_COLORS["material"])
    dash = {"dashed": "5,4", "signal": "2,3"}.get(kind, None)
    bidir = kind == "bidir"
    if r.get("waypoints"):
        pts = [tuple(p) for p in r["waypoints"]]
    else:
        side_a = r.get("port_from", "auto")
        side_b = r.get("port_to", "auto")
        if side_a == "auto":
            side_a, _ = nearest_side(a, b)
        if side_b == "auto":
            side_b, _ = nearest_side(b, a)
        p1 = svg.l.port(r["from"], side_a)
        p2 = svg.l.port(r["to"], side_b)
        if kind == "recycle":
            x1, y1, w1, h1 = b
            pts = [p1, (x1 + w1 + 5, p1[1]), (x1 + w1 + 5, p2[1]), p2]
        elif side_a in ("n", "s") and side_b in ("n", "s"):
            mx = (p1[0] + p2[0]) / 2
            pts = [p1, (mx, p1[1]), (mx, p2[1]), p2]
        elif side_a in ("e", "w") and side_b in ("e", "w"):
            my = (p1[1] + p2[1]) / 2
            pts = [p1, (p1[0], my), (p2[0], my), p2]
        else:
            pts = [p1, p2]
    pts = orthogonal(pts)
    mk = svg.marker_for(color)
    svg.line("connections", pts, color, 1.6, dash=dash,
             marker_start=mk if (bidir or kind == "recycle") else None,
             marker_end=mk)
    if r.get("label"):
        mid = pts[len(pts) // 2]
        svg.text("labels", mid[0], mid[1] - 1.8, r["label"], 8, fill=color)
    if r.get("uncertain"):
        mid = pts[len(pts) // 2]
        svg.text("annotations", mid[0] + 2, mid[1] + 3, "?", 7, fill="#d62728",
                 weight=True)


def draw_legend(svg, plan):
    items = plan.get("legend", [])
    if not items:
        return
    x0, y0 = svg.w - 40, 10
    svg.rect("legend", x0 - 3, y0 - 3, 36, 6 + 6.5 * len(items), "#ffffff",
             "#999999", sw=0.8, rx=1)
    for i, it in enumerate(items):
        y = y0 + 6.5 * i + 1.5
        color = it.get("color", "#333333")
        dash = "5,3" if it.get("style") == "dashed" else None
        svg.line("legend", [(x0, y + 1.2), (x0 + 10, y + 1.2)], color, 1.6,
                 dash=dash,
                 marker_end=svg.marker_for(color)
                 if it.get("marker") == "arrow" else None)
        svg.text("legend", x0 + 13, y + 3.2, it.get("label", ""), 7,
                 anchor="start", fill="#333333")


def draw_phases(svg, plan):
    for ph in plan.get("phases", []):
        x, y, w, h = phase_box(plan, ph)
        svg.rect("phases", x, y, w, h, ph.get("fill",
                                              DEFAULT_COLORS["phase_fill"]),
                 "#999999", sw=0.6, rx=2)
        svg.text("phases", x + w / 2, y + 4, ph.get("title", ""), 9,
                 weight=True)
        for i, ms in enumerate(ph.get("milestones", [])):
            mx = x + w / (len(ph["milestones"]) + 1) * (i + 1)
            svg.add("phases", "<polygon points='%.2f,%.2f %.2f,%.2f %.2f,%.2f "
                    "%.2f,%.2f' fill='#fff7e6' stroke='#d4a017' stroke-width='1'/>"
                    % (mx, y + 8, mx + 4, y + 11, mx, y + 14, mx - 4, y + 11))
            svg.text("phases", mx, y + 18.5, ms.get("label", ""), 6.5,
                     fill="#7a5c00")


# ---------------------------------------------------------------------------
# matplotlib 镜像渲染（PNG / PDF 预览, 与 SVG 同布局）
# ---------------------------------------------------------------------------
def render_mpl(plan, out_png, out_pdf, dpi=200, font=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch, Polygon
    fams = ([font] if font else []) + (FONT_CANDIDATES or ["sans-serif"])
    plt.rcParams["font.sans-serif"] = fams
    plt.rcParams["axes.unicode_minus"] = False
    m = plan.get("meta", {})
    wmm, hmm = m.get("canvas_mm", [180, 130])
    fig = plt.figure(figsize=(wmm / 25.4, hmm / 25.4), dpi=dpi)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, wmm)
    ax.set_ylim(0, hmm)
    ax.invert_yaxis()
    ax.axis("off")
    lay = Layout(plan)
    for e in plan.get("entities", []):
        x, y, w, h = lay.box(e["id"])
        shape = e.get("shape", "box")
        fill = e.get("fill", DEFAULT_COLORS["entity_fill"])
        stroke = e.get("stroke", "#333333")
        label = e.get("label", e["id"])
        if shape == "step":
            ax.add_patch(plt.Circle((x + w / 2, y + h / 2), min(w, h) / 2,
                                    facecolor=fill, edgecolor=stroke, lw=1.2))
            ax.text(x + w / 2, y + h / 2 + h * 0.06, label, ha="center",
                    va="center", fontsize=h * 0.34, color="white",
                    fontweight="bold")
        elif shape == "diamond":
            ax.add_patch(Polygon([(x + w / 2, y), (x + w, y + h / 2),
                                  (x + w / 2, y + h), (x, y + h / 2)],
                                 facecolor=fill, edgecolor=stroke, lw=1.2))
            ax.text(x + w / 2, y + h / 2 + h * 0.08, label, ha="center",
                    va="center", fontsize=h * 0.29)
        else:
            ax.add_patch(FancyBboxPatch(
                (x, y), w, h, boxstyle="round,pad=0,rounding_size=1.5",
                facecolor=fill, edgecolor=stroke, lw=1.2))
            ax.text(x + w / 2, y + h / 2 + h * 0.08, label, ha="center",
                    va="center", fontsize=h * 0.27)
        if e.get("note") and shape != "step":
            ax.text(x + w / 2, y + h + 2.6, e["note"], ha="center", va="center",
                    fontsize=h * 0.24, color="#555555")
        if e.get("uncertain"):
            ax.text(x + w + 1, y + 2, "?", fontsize=8, color="#d62728",
                    fontweight="bold", ha="center", va="center")
    for r in plan.get("relations", []):
        a, b = lay.box(r["from"]), lay.box(r["to"])
        kind = r.get("kind", "arrow")
        color = r.get("color", DEFAULT_COLORS["material"])
        ls = {"dashed": "--", "signal": ":", "recycle": "-"}.get(kind, "-")
        side_a = r.get("port_from", "auto")
        side_b = r.get("port_to", "auto")
        if side_a == "auto":
            side_a, _ = nearest_side(a, b)
        if side_b == "auto":
            side_b, _ = nearest_side(b, a)
        p1 = lay.port(r["from"], side_a)
        p2 = lay.port(r["to"], side_b)
        if r.get("waypoints"):
            pts = [tuple(p) for p in r["waypoints"]]
        else:
            pts = orthogonal([p1, p2])
        ax.plot([p[0] for p in pts], [p[1] for p in pts], color=color, lw=1.6,
                ls=ls)
        if len(pts) >= 2:
            ax.annotate("", xy=pts[-1], xytext=pts[-2],
                        arrowprops=dict(arrowstyle="-|>", color=color, lw=1.6))
        if kind in ("bidir", "recycle") and len(pts) >= 2:
            ax.annotate("", xy=pts[0], xytext=pts[1],
                        arrowprops=dict(arrowstyle="-|>", color=color, lw=1.6))
        if r.get("label"):
            mid = pts[len(pts) // 2]
            ax.text(mid[0], mid[1] - 1.6, r["label"], fontsize=8, color=color,
                    ha="center", va="center")
    for ph in plan.get("phases", []):
        x, y, w, h = phase_box(plan, ph)
        ax.add_patch(FancyBboxPatch(
            (x, y), w, h, boxstyle="round,pad=0,rounding_size=1",
            facecolor=ph.get("fill", DEFAULT_COLORS["phase_fill"]),
            edgecolor="#999999", lw=0.6))
        ax.text(x + w / 2, y + 3.5, ph.get("title", ""), fontsize=9,
                ha="center", va="center", fontweight="bold")
    if m.get("title"):
        ax.text(10, 8, m["title"], fontsize=11, ha="left", va="center",
                fontweight="bold")
    prov = plan.get("provenance", "")
    if prov:
        ax.text(10, hmm - 3.5, prov, fontsize=6.5, ha="left", va="center",
                color="#555555")
    for i, it in enumerate(plan.get("legend", [])):
        y = 11 + 6.5 * i
        ax.plot([wmm - 40, wmm - 30], [y, y],
                color=it.get("color", "#333333"), lw=1.6,
                ls="--" if it.get("style") == "dashed" else "-")
        ax.text(wmm - 27, y + 0.8, it.get("label", ""), fontsize=7,
                ha="left", va="center", color="#333333")
    fig.savefig(out_png, dpi=dpi, facecolor="white")
    fig.savefig(out_pdf, facecolor="white")
    plt.close(fig)


# ---------------------------------------------------------------------------
# chart 类图: matplotlib 从 CSV 绘制（数据映射写入 plan.json, 供校验）
# ---------------------------------------------------------------------------
def render_chart(plan, out_svg, out_png, out_pdf, dpi=200, font=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fams = ([font] if font else []) + (FONT_CANDIDATES or ["sans-serif"])
    plt.rcParams["font.sans-serif"] = fams
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["svg.fonttype"] = "none"  # SVG 文本保持可编辑
    plt.rcParams["svg.hashsalt"] = "apparatus-route-diagram-v1"  # 确定性 id
    _META = {"Date": None, "Creator": "", "Keywords": "", "Title": ""}
    ch = plan.get("chart", {})
    m = plan.get("meta", {})
    wmm, hmm = m.get("canvas_mm", [150, 100])
    fig, ax = plt.subplots(figsize=(wmm / 25.4, hmm / 25.4), dpi=dpi)
    csv_path = ch.get("csv")
    if not csv_path or not os.path.exists(csv_path):
        raise RuntimeError("chart.csv 指向的文件不存在: %r" % csv_path)
    rows = list(csv.DictReader(open(csv_path, encoding="utf-8-sig")))
    if not rows:
        raise RuntimeError("chart.csv 为空或表头无法解析: %r" % csv_path)
    for s in ch.get("series", []):
        xk, yk = s.get("x"), s.get("y")
        xs = [float(r[xk]) for r in rows]
        ys = [float(r[yk]) for r in rows]
        ax.plot(xs, ys, marker=s.get("marker", "o"), ms=4, lw=1.4,
                color=s.get("color", "#1f77b4"), label=s.get("name", yk))
    ax.set_xlabel(ch.get("x_label", ""))
    ax.set_ylabel(ch.get("y_label", ""))
    if ch.get("title"):
        ax.set_title(ch["title"])
    if any(s.get("name") for s in ch.get("series", [])):
        ax.legend(fontsize=7)
    ax.grid(True, lw=0.4, alpha=0.5)
    fig.tight_layout()
    fig.savefig(out_svg, facecolor="white", metadata=_META)
    try:
        fig.savefig(out_png, dpi=dpi, facecolor="white", metadata=_META)
        fig.savefig(out_pdf, facecolor="white", metadata=_META)
    except Exception as ex:
        warn("chart PNG/PDF 渲染失败(%s: %s); SVG 已生成" % (type(ex).__name__, ex))
    plt.close(fig)


# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--only", default="svg,png,pdf",
                    help="逗号分隔: svg,png,pdf（chart 类始终输出全部）")
    ap.add_argument("--dpi", type=int, default=200)
    ap.add_argument("--font", default=None)
    args = ap.parse_args()
    global FONT_FAMILY
    FONT_FAMILY = args.font
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    report = {"fonts": {"candidates": FONT_CANDIDATES,
                        "primary": font_primary(),
                        "svg_stack": font_stack()},
              "warnings": [], "files": {}, "deterministic": True}
    try:
        plan = json.load(open(args.plan, encoding="utf-8"))
        m = plan.get("meta", {})
        kind = m.get("kind", "apparatus")
        if kind not in KINDS:
            raise ValueError("meta.kind 必须属于 %s, 实际: %r" % (KINDS, kind))
        os.makedirs(args.out_dir, exist_ok=True)
        out_svg = os.path.join(args.out_dir, "diagram.svg")
        out_png = os.path.join(args.out_dir, "diagram.png")
        out_pdf = os.path.join(args.out_dir, "diagram.pdf")
        if kind == "chart":
            render_chart(plan, out_svg, out_png, out_pdf, args.dpi, args.font)
        else:
            lay = Layout(plan)
            svg = Svg(lay, font_stack(), title=m.get("title", ""),
                      provenance=plan.get("provenance", ""))
            draw_phases(svg, plan)
            for e in plan.get("entities", []):
                draw_entity(svg, e)
            for r in plan.get("relations", []):
                draw_relation(svg, r)
            draw_legend(svg, plan)
            if "svg" in only:
                with open(out_svg, "w", encoding="utf-8") as f:
                    f.write(svg.to_xml())
            if {"png", "pdf"} & only:
                try:
                    render_mpl(plan, out_png, out_pdf, args.dpi, args.font)
                except ImportError as ex:
                    warn("matplotlib 不可用(%s), 跳过 PNG/PDF; SVG 已生成" % ex)
                except Exception as ex:
                    warn("PNG/PDF 渲染失败(%s: %s); SVG 已生成, 检查 plan 颜色/数值"
                         % (type(ex).__name__, ex))
        for f in (out_svg, out_png, out_pdf):
            if os.path.exists(f):
                report["files"][os.path.basename(f)] = os.path.getsize(f)
        report["warnings"] = WARNINGS
        json.dump(report, open(os.path.join(args.out_dir, "render_report.json"),
                               "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(json.dumps(report, ensure_ascii=False))
        return 0
    except Exception as ex:
        report["error"] = "%s: %s" % (type(ex).__name__, ex)
        report["warnings"] = WARNINGS
        try:
            json.dump(report, open(os.path.join(args.out_dir, "render_report.json"),
                                   "w", encoding="utf-8"), ensure_ascii=False,
                      indent=1)
        except Exception:
            pass
        sys.stderr.write("[error] %s: %s\n" % (type(ex).__name__, ex))
        return 1


if __name__ == "__main__":
    sys.exit(main())
