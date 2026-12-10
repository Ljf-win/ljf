#!/usr/bin/env python3
"""Export a Harbor graphical-abstract plan.json to an editable one-slide PPTX.

Only Python's standard library is used.  Coordinates and font sizes in the plan
are SVG pixels; the slide is 12192000 EMU wide and preserves the canvas aspect.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import posixpath
import re
import sys
import zipfile
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

EMU_W = 12192000
SLIDE_POINTS = 960  # 12192000 / 12700
ZIP_DATE = (1980, 1, 1, 0, 0, 0)
CORE_DATE = "2000-01-01T00:00:00Z"
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
XML_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
PALETTE = ("2563EB", "DC2626", "059669", "D97706", "7C3AED", "0891B2", "DB2777")
SHAPES = {
    "rect": "rect", "roundrect": "roundRect", "ellipse": "ellipse",
    "circle": "ellipse", "diamond": "diamond", "hexagon": "hexagon",
    "cylinder": "can", "cell": "ellipse", "particle": "ellipse",
    "document": "foldedCorner",
}
REL_KINDS = {"arrow", "inhibition", "bidirectional", "dashed", "binding", "recycle"}
STAGES = {"question", "method", "results", "conclusion", "other"}
ROLES = {"title", "takeaway", "caption", "label", "unit"}
ALIGN = {"left": "l", "center": "ctr", "right": "r"}


class PlanError(ValueError):
    pass


def dec(value, where="number"):
    if isinstance(value, bool) or value is None:
        raise PlanError(f"{where}: expected a finite number")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise PlanError(f"{where}: expected a finite number") from None
    if not result.is_finite():
        raise PlanError(f"{where}: expected a finite number")
    return result


def emu(value, scale):
    return int((dec(value) * scale).to_integral_value(rounding=ROUND_HALF_UP))


def num_text(value):
    """Non-lossy numeric label; Decimal retains values parsed from JSON."""
    value = dec(value)
    if not value:
        return "0"
    return format(value, "f")


def axis_text(value):
    value = dec(value)
    if not value:
        return "0"
    # Tick labels are informational only; data labels use num_text instead.
    result = format(float(value), ".5g")
    return result.replace("e+", "e")


def clean_text(value, where="text"):
    if not isinstance(value, str):
        value = str(value)
    for char in value:
        code = ord(char)
        if (code < 32 and char not in "\t\n\r") or 0xD800 <= code <= 0xDFFF or code > 0x10FFFF:
            raise PlanError(f"{where}: character U+{code:04X} is not valid in XML")
    return value


def attr(value):
    return quoteattr(clean_text(value))


def color_xml(value, default="000000"):
    if value is None:
        value = default
    value = clean_text(value, "color").strip()
    if value.lower() in ("none", "transparent", ""):
        return "<a:noFill/>"
    if value.startswith("#"):
        value = value[1:]
    if re.fullmatch(r"[0-9A-Fa-f]{3}", value):
        value = "".join(c * 2 for c in value)
    alpha = None
    if re.fullmatch(r"[0-9A-Fa-f]{8}", value):
        alpha = int(value[6:], 16)
        value = value[:6]
    if not re.fullmatch(r"[0-9A-Fa-f]{6}", value):
        raise PlanError(f"invalid color {value!r}; use RRGGBB or #RRGGBB")
    value = value.upper()
    if alpha is not None and alpha < 255:
        return f'<a:srgbClr val="{value}"><a:alpha val="{round(alpha * 100000 / 255)}"/></a:srgbClr>'
    return f'<a:srgbClr val="{value}"/>'


def fill_xml(value, default="FFFFFF"):
    value = default if value is None else value
    if str(value).strip().lower() in ("none", "transparent", ""):
        return "<a:noFill/>"
    return f"<a:solidFill>{color_xml(value, default)}</a:solidFill>"


def line_xml(color="000000", width=1, dash=None, head=None, tail=None):
    color = "none" if color is None else color
    if str(color).lower() in ("none", "transparent", ""):
        return "<a:ln><a:noFill/></a:ln>"
    w = max(1, int(width))
    bits = [f'<a:ln w="{w}" cap="flat">', f'<a:solidFill>{color_xml(color)}</a:solidFill>']
    bits.append(f'<a:prstDash val="{dash or "solid"}"/>')
    bits.append(f'<a:headEnd type="{head or "none"}" w="med" len="med"/>')
    bits.append(f'<a:tailEnd type="{tail or "none"}" w="med" len="med"/>')
    bits.append("</a:ln>")
    return "".join(bits)


def font_xml(size, color="000000", bold=False):
    size = max(100, min(400000, int(size)))
    b = ' b="1"' if bold else ""
    return (f'<a:rPr lang="en-US" altLang="zh-CN" sz="{size}"{b} dirty="0">'
            f'<a:solidFill>{color_xml(color)}</a:solidFill><a:latin typeface="Arial"/>'
            '<a:ea typeface="Noto Sans CJK SC"/><a:cs typeface="Arial"/></a:rPr>')


def paragraphs(text, size, color="000000", bold=False, align="left"):
    text = clean_text(text).replace("\r\n", "\n").replace("\r", "\n")
    result = []
    for line in text.split("\n"):
        result.append(f'<a:p><a:pPr algn="{ALIGN[align]}"/>')
        if line:
            result.append(f'<a:r>{font_xml(size, color, bold)}<a:t xml:space="preserve">{escape(line)}</a:t></a:r>')
        result.append(f'<a:endParaRPr lang="en-US" sz="{max(100, min(400000, int(size)))}"/></a:p>')
    return "".join(result)


def group_root():
    return ('<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
            '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>')


def rect_values(value, where):
    if not isinstance(value, list) or len(value) != 4:
        raise PlanError(f"{where}.rect must be [x,y,w,h]")
    vals = [dec(v, where) for v in value]
    if vals[2] <= 0 or vals[3] <= 0:
        raise PlanError(f"{where}.rect width and height must be positive")
    return vals


def source_parts(source):
    if not source:
        return None
    if not isinstance(source, dict):
        raise PlanError("source must be an object")
    file = clean_text(source.get("file", ""), "source.file").replace("\n", " ")
    locators = []
    for key in ("page", "section", "figure", "record"):
        if key in source and source[key] is not None and source[key] != "":
            val = " ".join(clean_text(source[key], f"source.{key}").split())
            locators.append(f"{key}={val}")
    quote = " ".join(clean_text(source.get("quote", ""), "source.quote").split())
    observation = " ".join(clean_text(source.get("observation", ""), "source.observation").split())
    evidence = f"quote={quote}" if quote else f"observation={observation}" if observation else ""
    if len(evidence) > 300:
        evidence = evidence[:297].rstrip() + "..."
    return file, "; ".join(locators), evidence


def evidence_line(element_id, source):
    parts = source_parts(source)
    if parts is None:
        return None
    file, locator, quote = parts
    return f"{element_id} | {file} | {locator} | {quote}"


class Deck:
    def __init__(self, plan):
        self.plan = plan
        self.meta = plan.get("meta", {})
        if not isinstance(self.meta, dict):
            raise PlanError("meta must be an object")
        canvas = self.meta.get("canvas_px")
        if not isinstance(canvas, list) or len(canvas) != 2:
            raise PlanError("meta.canvas_px must be [W,H]")
        self.w, self.h = dec(canvas[0], "canvas width"), dec(canvas[1], "canvas height")
        if self.w <= 0 or self.h <= 0:
            raise PlanError("canvas dimensions must be positive")
        self.slide_h = int((EMU_W * self.h / self.w).to_integral_value(rounding=ROUND_HALF_UP))
        if self.slide_h <= 0:
            raise PlanError("canvas aspect produces an invalid slide height")
        self.sx = Decimal(EMU_W) / self.w
        self.sy = Decimal(self.slide_h) / self.h
        self.shapes = []
        self.next_id = 2
        self.names = set()
        self.entity_ids = {}
        self.entity_rects = {}
        self.entity_kinds = {}

    def X(self, x): return emu(x, self.sx)
    def Y(self, y): return emu(y, self.sy)
    def font(self, px): return int((dec(px) * Decimal(SLIDE_POINTS) * 100 / self.w).to_integral_value(rounding=ROUND_HALF_UP))

    def add_name(self, name):
        name = clean_text(name, "shape name")
        if name in self.names:
            raise PlanError(f"duplicate shape name {name!r}")
        self.names.add(name)
        ident = self.next_id
        self.next_id += 1
        return ident

    def xfrm(self, rect, rotation=None):
        x, y, w, h = rect
        rot = f' rot="{int(rotation)}"' if rotation is not None else ""
        return (f'<a:xfrm{rot}><a:off x="{self.X(x)}" y="{self.Y(y)}"/>'
                f'<a:ext cx="{max(0, self.X(w))}" cy="{max(0, self.Y(h))}"/></a:xfrm>')

    def shape(self, name, rect, preset="rect", fill="FFFFFF", stroke="000000",
              line_width=1, text=None, font_px=16, text_color="000000", bold=False,
              align="center", anchor="ctr", textbox=False, dash=None, rotation=None,
              margin=4, autofit=True):
        ident = self.add_name(name)
        x, y, w, h = rect
        geom = SHAPES.get(preset, preset)
        if textbox:
            fill, stroke = "none", "none"
        body = ""
        if text is not None or not textbox:
            size = self.font(font_px)
            margins = [self.X(margin)] * 4
            fit = "<a:normAutofit/>" if autofit else "<a:noAutofit/>"
            body = (f'<p:txBody><a:bodyPr wrap="square" lIns="{margins[0]}" tIns="{margins[1]}" '
                    f'rIns="{margins[2]}" bIns="{margins[3]}" anchor="{anchor}">{fit}</a:bodyPr>'
                    f'<a:lstStyle/>{paragraphs("" if text is None else text, size, text_color, bold, align)}</p:txBody>')
        c_nv = '<p:cNvSpPr txBox="1"/>' if textbox else '<p:cNvSpPr/>'
        xml = (f'<p:sp><p:nvSpPr><p:cNvPr id="{ident}" name={attr(name)}/>{c_nv}<p:nvPr/></p:nvSpPr>'
               f'<p:spPr>{self.xfrm(rect, rotation)}<a:prstGeom prst="{geom}"><a:avLst/></a:prstGeom>'
               f'{fill_xml(fill)}{line_xml(stroke, self.X(line_width), dash=dash)}</p:spPr>{body}</p:sp>')
        self.shapes.append(xml)
        return ident

    def textbox(self, name, rect, text, font_px=16, color="000000", bold=False,
                align="left", fill="none", stroke="none", rotation=None, margin=0):
        # textbox=True normally suppresses fill; preserve an explicitly requested label backdrop.
        if fill != "none" or stroke != "none":
            ident = self.add_name(name)
            size = self.font(font_px)
            body = (f'<p:txBody><a:bodyPr wrap="square" lIns="{self.X(margin)}" tIns="0" '
                    f'rIns="{self.X(margin)}" bIns="0" anchor="ctr"><a:normAutofit/></a:bodyPr>'
                    f'<a:lstStyle/>{paragraphs(text, size, color, bold, align)}</p:txBody>')
            xml = (f'<p:sp><p:nvSpPr><p:cNvPr id="{ident}" name={attr(name)}/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
                   f'<p:spPr>{self.xfrm(rect, rotation)}<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
                   f'{fill_xml(fill)}{line_xml(stroke, self.X(1))}</p:spPr>{body}</p:sp>')
            self.shapes.append(xml)
            return ident
        return self.shape(name, rect, text=text, font_px=font_px, text_color=color,
                          bold=bold, align=align, anchor="t", textbox=True,
                          rotation=rotation, margin=margin, autofit=False)

    def connector(self, name, p1, p2, color="000000", width_px=1, dash=None,
                  head=None, tail=None, preset="straightConnector1", start_id=None, end_id=None):
        ident = self.add_name(name)
        x1, y1, x2, y2 = [dec(v) for v in (*p1, *p2)]
        x, y = min(x1, x2), min(y1, y2)
        w, h = abs(x2 - x1), abs(y2 - y1)
        flips = (' flipH="1"' if x2 < x1 else "") + (' flipV="1"' if y2 < y1 else "")
        xfrm = (f'<a:xfrm{flips}><a:off x="{self.X(x)}" y="{self.Y(y)}"/>'
                f'<a:ext cx="{self.X(w)}" cy="{self.Y(h)}"/></a:xfrm>')
        connections = ""
        if start_id is not None:
            connections += f'<a:stCxn id="{start_id}" idx="0"/>'
        if end_id is not None:
            connections += f'<a:endCxn id="{end_id}" idx="0"/>'
        xml = (f'<p:cxnSp><p:nvCxnSpPr><p:cNvPr id="{ident}" name={attr(name)}/>'
               f'<p:cNvCxnSpPr>{connections}</p:cNvCxnSpPr><p:nvPr/></p:nvCxnSpPr>'
               f'<p:spPr>{xfrm}<a:prstGeom prst="{preset}"><a:avLst/></a:prstGeom>'
               f'{line_xml(color, self.X(width_px), dash, head, tail)}</p:spPr></p:cxnSp>')
        self.shapes.append(xml)
        return ident

    def build(self):
        plan = self.plan
        for key in ("panels", "entities", "relations", "texts", "charts", "legend", "uncertainty"):
            if key in plan and not isinstance(plan[key], list):
                raise PlanError(f"{key} must be an array")
        panels = plan.get("panels", [])
        entities = plan.get("entities", [])
        panel_ids = set()
        for i, panel in enumerate(panels):
            if not isinstance(panel, dict):
                raise PlanError(f"panels[{i}] must be an object")
            pid = self.identifier(panel, f"panels[{i}]")
            if pid in panel_ids:
                raise PlanError(f"duplicate panel id {pid!r}")
            panel_ids.add(pid)
            stage = panel.get("stage", "other")
            if stage not in STAGES:
                raise PlanError(f"panel {pid}: invalid stage {stage!r}")
            rect = rect_values(panel.get("rect"), f"panel {pid}")
            self.shape(f"panel:{pid}", rect, fill=panel.get("fill", "F8FAFC"),
                       stroke=panel.get("stroke", "94A3B8"), text=panel.get("title", ""),
                       font_px=panel.get("font_size", 20), bold=True, align="left", anchor="t", margin=8)
        for i, entity in enumerate(entities):
            if not isinstance(entity, dict):
                raise PlanError(f"entities[{i}] must be an object")
            eid = self.identifier(entity, f"entities[{i}]")
            if eid in self.entity_ids:
                raise PlanError(f"duplicate entity id {eid!r}")
            if entity.get("panel") not in panel_ids:
                raise PlanError(f"entity {eid}: unknown panel {entity.get('panel')!r}")
            kind = entity.get("shape", "rect")
            if kind not in SHAPES:
                raise PlanError(f"entity {eid}: unsupported shape {kind!r}")
            rect = rect_values(entity.get("rect"), f"entity {eid}")
            ident = self.shape(f"entity:{eid}", rect, preset=kind,
                               fill=entity.get("fill", "FFFFFF"), stroke=entity.get("stroke", "334155"),
                               text=entity.get("label", ""), font_px=entity.get("font_size", 16),
                               text_color=entity.get("text_color", "0F172A"),
                               dash="dash" if entity.get("uncertain") else None)
            self.entity_ids[eid], self.entity_rects[eid], self.entity_kinds[eid] = ident, rect, kind
            if kind == "cell" and rect[2] >= 20 and rect[3] >= 20:
                x, y, w, h = rect
                nw, nh = w * Decimal("0.12"), h * Decimal("0.12")
                self.shape(f"entity:{eid}:nucleus", [x + w * Decimal("0.72"), y + h * Decimal("0.16"), nw, nh],
                           preset="ellipse", fill=entity.get("stroke", "334155"),
                           stroke=entity.get("stroke", "334155"), text=None)
        for i, relation in enumerate(plan.get("relations", [])):
            self.add_relation(relation, i)
        for i, item in enumerate(plan.get("texts", [])):
            self.add_text(item, i)
        for i, chart in enumerate(plan.get("charts", [])):
            self.add_chart(chart, i)
        self.add_legend(plan.get("legend", []))
        return "".join(self.shapes)

    @staticmethod
    def identifier(item, where):
        value = item.get("id")
        if not isinstance(value, str) or not value.strip():
            raise PlanError(f"{where}: id must be a non-empty string")
        return value

    def anchor(self, eid, target):
        x, y, w, h = self.entity_rects[eid]
        cx, cy = x + w / 2, y + h / 2
        dx, dy = dec(target[0]) - cx, dec(target[1]) - cy
        if not dx and not dy:
            return cx, cy
        kind = self.entity_kinds[eid]
        if kind in ("ellipse", "circle", "cell", "particle"):
            t = Decimal(str(1 / math.sqrt(float((dx / (w / 2)) ** 2 + (dy / (h / 2)) ** 2))))
        elif kind == "diamond":
            t = 1 / (abs(dx) / (w / 2) + abs(dy) / (h / 2))
        else:
            tx = (w / 2) / abs(dx) if dx else Decimal("1E+100")
            ty = (h / 2) / abs(dy) if dy else Decimal("1E+100")
            t = min(tx, ty)
        return cx + dx * t, cy + dy * t

    def add_relation(self, rel, index):
        if not isinstance(rel, dict):
            raise PlanError(f"relations[{index}] must be an object")
        rid = self.identifier(rel, f"relations[{index}]")
        kind = rel.get("kind", "arrow")
        if kind not in REL_KINDS:
            raise PlanError(f"relation {rid}: invalid kind {kind!r}")
        source, target = rel.get("from"), rel.get("to")
        if source not in self.entity_ids or target not in self.entity_ids:
            raise PlanError(f"relation {rid}: from/to must reference existing entities")
        waypoints = rel.get("waypoints", [])
        if not isinstance(waypoints, list):
            raise PlanError(f"relation {rid}.waypoints must be an array")
        points = []
        for point in waypoints:
            if not isinstance(point, list) or len(point) != 2:
                raise PlanError(f"relation {rid}: each waypoint must be [x,y]")
            points.append((dec(point[0]), dec(point[1])))
        if source == target and not points:
            x, y, w, h = self.entity_rects[source]
            points = [(x + w + 25, y + h / 2), (x + w + 25, y + h + 25), (x + w / 2, y + h + 25)]
        first_target = points[0] if points else self.center(target)
        last_source = points[-1] if points else self.center(source)
        start = self.anchor(source, first_target)
        end = self.anchor(target, last_source)
        path = [start] + points + [end]
        color = rel.get("color", "475569")
        width = dec(rel.get("width", 2), f"relation {rid}.width")
        if width <= 0:
            raise PlanError(f"relation {rid}.width must be positive")
        dash = "dash" if kind == "dashed" else None
        for j, (p1, p2) in enumerate(zip(path, path[1:])):
            name = f"relation:{rid}" if len(path) == 2 else f"relation:{rid}:segment:{j + 1}"
            head = "triangle" if kind == "bidirectional" and j == 0 else None
            tail = "triangle" if kind in ("arrow", "bidirectional", "recycle") and j == len(path) - 2 else None
            preset = "bentConnector3" if points and (p1[0] == p2[0] or p1[1] == p2[1]) else "straightConnector1"
            self.connector(name, p1, p2, color, width, dash, head, tail, preset,
                           self.entity_ids[source] if j == 0 else None,
                           self.entity_ids[target] if j == len(path) - 2 else None)
        if kind == "inhibition":
            p1, p2 = path[-2], path[-1]
            dx, dy = float(p2[0] - p1[0]), float(p2[1] - p1[1])
            length = math.hypot(dx, dy)
            if length == 0:
                dx, dy, length = 1.0, 0.0, 1.0
            cap = max(12.0, float(width) * 5)
            ox, oy = -dy / length * cap / 2, dx / length * cap / 2
            self.connector(f"relation:{rid}:inhibition", (p2[0] - Decimal(str(ox)), p2[1] - Decimal(str(oy))),
                           (p2[0] + Decimal(str(ox)), p2[1] + Decimal(str(oy))), color, width)
        label = rel.get("label", "")
        if label:
            mx, my = self.path_midpoint(path)
            fs = dec(rel.get("font_size", 14))
            lw = max(Decimal(70), min(self.w / 2, Decimal(len(str(label))) * fs * Decimal("0.7") + 20))
            self.textbox(f"relation:{rid}:label", [mx - lw / 2, my - fs, lw, fs * 2], label,
                         fs, color, align="center", fill="FFFFFF", margin=2)

    def center(self, eid):
        x, y, w, h = self.entity_rects[eid]
        return x + w / 2, y + h / 2

    @staticmethod
    def path_midpoint(path):
        lengths = [math.hypot(float(b[0] - a[0]), float(b[1] - a[1])) for a, b in zip(path, path[1:])]
        total = sum(lengths)
        if not total:
            return path[0]
        half = total / 2
        for (a, b), length in zip(zip(path, path[1:]), lengths):
            if half <= length and length:
                ratio = Decimal(str(half / length))
                return a[0] + (b[0] - a[0]) * ratio, a[1] + (b[1] - a[1]) * ratio
            half -= length
        return path[-1]

    def add_text(self, item, index):
        if not isinstance(item, dict):
            raise PlanError(f"texts[{index}] must be an object")
        tid = self.identifier(item, f"texts[{index}]")
        xy = item.get("xy")
        if not isinstance(xy, list) or len(xy) != 2:
            raise PlanError(f"text {tid}.xy must be [x,y]")
        x, y = dec(xy[0]), dec(xy[1])
        content = clean_text(item.get("content", ""), f"text {tid}.content")
        role = item.get("role", "label")
        if role not in ROLES:
            raise PlanError(f"text {tid}: invalid role {role!r}")
        align = item.get("align", "left")
        if align not in ALIGN:
            raise PlanError(f"text {tid}: invalid align {align!r}")
        fs = dec(item.get("font_size", {"title": 32, "takeaway": 24}.get(role, 15)))
        if fs <= 0:
            raise PlanError(f"text {tid}.font_size must be positive")
        width = dec(item.get("width", min(self.w, max(100, len(content) * float(fs) * 0.65 + 24))))
        if width <= 0:
            raise PlanError(f"text {tid}.width must be positive")
        left = x if align == "left" else x - width / 2 if align == "center" else x - width
        lines = content.replace("\r", "").count("\n") + 1
        height = dec(item.get("height", max(fs * Decimal("1.35") * lines + 6, fs * Decimal("1.5"))))
        if height <= 0:
            raise PlanError(f"text {tid}.height must be positive")
        self.textbox(f"text:{tid}", [left, y, width, height], content, fs,
                     item.get("color", "0F172A"), role in ("title", "takeaway"), align)

    def add_chart(self, chart, index):
        if not isinstance(chart, dict):
            raise PlanError(f"charts[{index}] must be an object")
        cid = self.identifier(chart, f"charts[{index}]")
        ctype = chart.get("type")
        if ctype not in ("bar", "line", "scatter"):
            raise PlanError(f"chart {cid}: type must be bar, line, or scatter")
        x0, y0, w, h = rect_values(chart.get("rect"), f"chart {cid}")
        if w < 100 or h < 90:
            raise PlanError(f"chart {cid}: rect must be at least 100x90 px")
        xs = chart.get("x")
        series = chart.get("series")
        if not isinstance(xs, list) or not xs or not isinstance(series, list) or not series:
            raise PlanError(f"chart {cid}: x and series must be non-empty arrays")
        parsed = []
        for si, ser in enumerate(series):
            if not isinstance(ser, dict) or not isinstance(ser.get("values"), list):
                raise PlanError(f"chart {cid}: series[{si}] requires values")
            values = [dec(v, f"chart {cid} value") for v in ser["values"]]
            if len(values) != len(xs):
                raise PlanError(f"chart {cid}: every series must have len(values) == len(x)")
            parsed.append((clean_text(ser.get("name", f"Series {si + 1}")), values,
                           ser.get("color", PALETTE[si % len(PALETTE)])))
        if ctype in ("line", "scatter"):
            try:
                xnums = [dec(v) for v in xs]
            except PlanError:
                raise PlanError(f"chart {cid}: line/scatter x values must be numeric") from None
        else:
            xnums = None
        all_y = [v for _, values, _ in parsed for v in values]
        ymin, ymax = min(all_y), max(all_y)
        if ctype == "bar":
            ymin, ymax = min(ymin, Decimal(0)), max(ymax, Decimal(0))
        if ymin == ymax:
            pad = abs(ymin) * Decimal("0.1") or Decimal(1)
            ymin, ymax = ymin - pad, ymax + pad
        left, right = min(Decimal(58), w * Decimal("0.24")), Decimal(12)
        top, bottom = min(Decimal(52), h * Decimal("0.3")), min(Decimal(55), h * Decimal("0.3"))
        pl, pr = x0 + left, x0 + w - right
        pt, pb = y0 + top, y0 + h - bottom
        pw, ph = pr - pl, pb - pt
        if pw <= 20 or ph <= 20:
            raise PlanError(f"chart {cid}: plot area is too small")
        self.shape(f"chart:{cid}:background", [x0, y0, w, h], fill="FFFFFF", stroke="CBD5E1", text=None)
        self.textbox(f"chart:{cid}:title", [x0 + 5, y0 + 2, w - 10, 22], chart.get("title", ""),
                     16, "0F172A", True, "center")
        # Native series key, positioned under the title.
        key_x = x0 + 8
        for si, (name, _, color) in enumerate(parsed):
            key_w = min(w / len(parsed), max(Decimal(65), Decimal(len(name)) * 8 + 32))
            if key_x + key_w > x0 + w:
                break
            self.connector(f"chart:{cid}:series:{si}:key", (key_x, y0 + 33), (key_x + 20, y0 + 33), color, 2)
            if ctype == "bar":
                self.shape(f"chart:{cid}:series:{si}:key:swatch", [key_x + 4, y0 + 28, 12, 10],
                           fill=color, stroke=color, text=None)
            self.textbox(f"chart:{cid}:series:{si}:key:label", [key_x + 24, y0 + 25, key_w - 24, 17],
                         name, 10, color)
            key_x += key_w
        def sy(v): return pb - (v - ymin) / (ymax - ymin) * ph
        # Axes, ticks, and grid lines are native connectors and text.
        self.connector(f"chart:{cid}:axis:y", (pl, pt), (pl, pb), "64748B", 1)
        for ti in range(5):
            value = ymin + (ymax - ymin) * ti / 4
            yy = sy(value)
            self.connector(f"chart:{cid}:grid:y:{ti}", (pl, yy), (pr, yy), "E2E8F0", Decimal("0.7"), "dash")
            self.textbox(f"chart:{cid}:tick:y:{ti}", [x0, yy - 7, left - 6, 15], axis_text(value),
                         9, "475569", align="right")
        unit = clean_text(chart.get("unit", ""))
        xlabel = clean_text(chart.get("x_label", ""))
        ylabel = clean_text(chart.get("y_label", ""))
        if unit:
            ylabel = f"{ylabel} ({unit})" if ylabel else unit
        self.textbox(f"chart:{cid}:axis:y:label", [x0 - ph / 2 + 15, pt + ph / 2 - 8, ph - 30, 18],
                     ylabel, 11, "334155", align="center", rotation=-5400000)
        self.textbox(f"chart:{cid}:axis:x:label", [pl, y0 + h - 18, pw, 17], xlabel,
                     11, "334155", align="center")
        if ctype == "bar":
            zero_y = sy(Decimal(0))
            self.connector(f"chart:{cid}:axis:x", (pl, zero_y), (pr, zero_y), "64748B", 1)
            group = pw / len(xs)
            bar_w = group * Decimal("0.72") / len(parsed)
            for i, category in enumerate(xs):
                cat = num_text(category) if isinstance(category, (int, float, Decimal)) and not isinstance(category, bool) else clean_text(category)
                self.textbox(f"chart:{cid}:tick:x:{i}", [pl + group * i, pb + 3, group, 18], cat,
                             9, "475569", align="center")
                for si, (_, values, color) in enumerate(parsed):
                    value = values[i]
                    yy = sy(value)
                    bx = pl + group * i + group * Decimal("0.14") + bar_w * si
                    by, bh = min(yy, zero_y), abs(zero_y - yy)
                    self.shape(f"chart:{cid}:bar:{si}:{i}", [bx, by, bar_w * Decimal("0.9"), bh],
                               fill=color, stroke=color, text=None)
                    label_y = by - 16 if value >= 0 else by + bh + 1
                    self.textbox(f"chart:{cid}:value:{si}:{i}", [bx + bar_w / 2 - 35, label_y, 70, 15],
                                 num_text(value), 9, "0F172A", align="center")
        else:
            xmin, xmax = min(xnums), max(xnums)
            if xmin == xmax:
                xmin, xmax = xmin - 1, xmax + 1
            def sx(v): return pl + (v - xmin) / (xmax - xmin) * pw
            self.connector(f"chart:{cid}:axis:x", (pl, pb), (pr, pb), "64748B", 1)
            for ti in range(5):
                value = xmin + (xmax - xmin) * ti / 4
                xx = sx(value)
                self.connector(f"chart:{cid}:tick:x:{ti}", (xx, pb), (xx, pb + 4), "64748B", 1)
                self.textbox(f"chart:{cid}:tick:x:label:{ti}", [xx - 32, pb + 4, 64, 16], axis_text(value),
                             9, "475569", align="center")
            for si, (_, values, color) in enumerate(parsed):
                coords = [(sx(xv), sy(yv)) for xv, yv in zip(xnums, values)]
                if ctype == "line":
                    for pi, (p1, p2) in enumerate(zip(coords, coords[1:])):
                        self.connector(f"chart:{cid}:line:{si}:{pi}", p1, p2, color, 2)
                for pi, ((xx, yy), value) in enumerate(zip(coords, values)):
                    self.shape(f"chart:{cid}:point:{si}:{pi}", [xx - 3, yy - 3, 6, 6],
                               preset="ellipse", fill=color, stroke="FFFFFF", text=None)
                    self.textbox(f"chart:{cid}:value:{si}:{pi}", [xx - 32, yy - 21, 64, 15],
                                 num_text(value), 9, "0F172A", align="center")

    def add_legend(self, items):
        if not items:
            return
        fs = Decimal(12)
        widths = []
        for i, item in enumerate(items):
            if not isinstance(item, dict) or item.get("kind", "swatch") not in ("arrow", "inhibition", "dashed", "swatch"):
                raise PlanError(f"legend[{i}] has an invalid kind")
            widths.append(max(Decimal(90), Decimal(len(clean_text(item.get("label", "")))) * 7 + 52))
        rows, row, used = [], [], Decimal(0)
        for i, width in enumerate(widths):
            if row and used + width > self.w - 24:
                rows.append(row)
                row, used = [], Decimal(0)
            row.append(i)
            used += width
        if row:
            rows.append(row)
        y = self.h - Decimal(24) * len(rows) - 6
        for row in rows:
            x = Decimal(12)
            for i in row:
                item, width = items[i], widths[i]
                kind, color = item.get("kind", "swatch"), item.get("color", "475569")
                if kind == "swatch":
                    self.shape(f"legend:{i}:swatch", [x, y + 3, 22, 12], fill=color, stroke=color, text=None)
                else:
                    tail = "triangle" if kind == "arrow" else None
                    dash = "dash" if kind == "dashed" else None
                    self.connector(f"legend:{i}:{kind}", (x, y + 9), (x + 30, y + 9), color, 2, dash, tail=tail)
                    if kind == "inhibition":
                        self.connector(f"legend:{i}:inhibition:cap", (x + 30, y + 2), (x + 30, y + 16), color, 2)
                self.textbox(f"legend:{i}:label", [x + 36, y, width - 36, 20], item.get("label", ""), fs)
                x += width
            y += 24


def theme_xml(name="Harbor"):
    return XML_HEAD + f'''<a:theme xmlns:a="{NS_A}" name={attr(name)}><a:themeElements>
<a:clrScheme name="Harbor"><a:dk1><a:sysClr val="windowText" lastClr="000000"/></a:dk1><a:lt1><a:sysClr val="window" lastClr="FFFFFF"/></a:lt1><a:dk2><a:srgbClr val="1F2937"/></a:dk2><a:lt2><a:srgbClr val="F8FAFC"/></a:lt2><a:accent1><a:srgbClr val="2563EB"/></a:accent1><a:accent2><a:srgbClr val="DC2626"/></a:accent2><a:accent3><a:srgbClr val="059669"/></a:accent3><a:accent4><a:srgbClr val="D97706"/></a:accent4><a:accent5><a:srgbClr val="7C3AED"/></a:accent5><a:accent6><a:srgbClr val="0891B2"/></a:accent6><a:hlink><a:srgbClr val="0000FF"/></a:hlink><a:folHlink><a:srgbClr val="800080"/></a:folHlink></a:clrScheme>
<a:fontScheme name="Harbor"><a:majorFont><a:latin typeface="Arial"/><a:ea typeface="Noto Sans CJK SC"/><a:cs typeface="Arial"/><a:font script="Hans" typeface="Noto Sans CJK SC"/></a:majorFont><a:minorFont><a:latin typeface="Arial"/><a:ea typeface="Noto Sans CJK SC"/><a:cs typeface="Arial"/><a:font script="Hans" typeface="Noto Sans CJK SC"/></a:minorFont></a:fontScheme>
<a:fmtScheme name="Harbor"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="accent1"/></a:solidFill><a:solidFill><a:schemeClr val="accent2"/></a:solidFill></a:fillStyleLst><a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:prstDash val="solid"/></a:ln><a:ln w="19050"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:prstDash val="solid"/></a:ln><a:ln w="28575"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:prstDash val="solid"/></a:ln></a:lnStyleLst><a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst><a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="lt1"/></a:solidFill><a:solidFill><a:schemeClr val="lt2"/></a:solidFill></a:bgFillStyleLst></a:fmtScheme>
</a:themeElements><a:objectDefaults/><a:extraClrSchemeLst/></a:theme>'''


def slide_xml(deck):
    return XML_HEAD + f'''<p:sld xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}"><p:cSld><p:bg><p:bgPr><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill><a:effectLst/></p:bgPr></p:bg><p:spTree>{group_root()}{deck.build()}</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>'''


def notes_text(plan):
    meta = plan.get("meta", {})
    lines = ["# Harbor graphical abstract — speaker notes", "", f"case_id: {meta.get('case_id', '')}"]
    if meta.get("title"):
        lines.append(f"title: {meta.get('title')}")
    narrative = plan.get("narrative")
    if isinstance(narrative, dict):
        lines.extend(["", "## Narrative"])
        for section in ("question", "method", "results", "conclusion"):
            if section not in narrative:
                continue
            entry = narrative[section]
            if isinstance(entry, dict):
                lines.append(f"{section}: {entry.get('text', '')}")
                ev = evidence_line(f"narrative:{section}", entry.get("source"))
                if ev:
                    lines.append(f"source: {ev}")
            else:
                lines.append(f"{section}: {entry}")
    lines.extend(["", "## Element-level evidence mapping"])
    count = 0
    for collection, prefix in (("panels", "panel"), ("entities", "entity"), ("relations", "relation"),
                               ("texts", "text"), ("charts", "chart")):
        for index, item in enumerate(plan.get(collection, []) or []):
            if not isinstance(item, dict):
                continue
            eid = item.get("id", f"{index}")
            ev = evidence_line(f"{prefix}:{eid}", item.get("source"))
            if ev:
                lines.append(ev)
                count += 1
    if not count:
        lines.append("(none)")
    entity_notes = [f"entity:{e.get('id', i)} | {e.get('note')}" for i, e in enumerate(plan.get("entities", []) or [])
                    if isinstance(e, dict) and e.get("note")]
    if entity_notes:
        lines.extend(["", "## Element notes"] + entity_notes)
    lines.extend(["", "## Uncertainties"])
    uncertainties = plan.get("uncertainty", []) or []
    if uncertainties:
        for item in uncertainties:
            if isinstance(item, dict):
                lines.append(f"{item.get('element', '')} | {item.get('issue', '')} | {item.get('disposition', '')}")
            else:
                lines.append(clean_text(item))
    else:
        lines.append("(none)")
    hc = meta.get("human_confirmation")
    if hc is None or hc is False or hc == "":
        confirmation = "not performed"
    elif hc is True:
        confirmation = "performed"
    elif isinstance(hc, dict):
        confirmation = str(hc.get("status", hc.get("disposition", "performed")))
    else:
        confirmation = str(hc)
    lines.extend(["", f"Human confirmation: {confirmation}", ""])
    return clean_text("\n".join(lines), "notes")


def notes_slide_xml(text):
    body = paragraphs(text, 1200, "000000", False, "left")
    return XML_HEAD + f'''<p:notes xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}"><p:cSld><p:spTree>{group_root()}
<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide Image Placeholder"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="sldImg"/></p:nvPr></p:nvSpPr><p:spPr><a:xfrm><a:off x="1524000" y="685800"/><a:ext cx="3810000" cy="2857500"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr/><a:lstStyle/><a:p/></p:txBody></p:sp>
<p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes Placeholder"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr><p:spPr><a:xfrm><a:off x="685800" y="3886200"/><a:ext cx="5486400" cy="4572000"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr wrap="square"><a:normAutofit/></a:bodyPr><a:lstStyle/>{body}</p:txBody></p:sp>
</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>'''


def _nums(rect):
    return tuple((float(v) for v in rect))


def _base_slice(plan):
    import copy
    base = copy.deepcopy(plan)
    base["panels"] = []
    base["entities"] = []
    base["relations"] = []
    base["texts"] = []
    base["charts"] = []
    base["legend"] = copy.deepcopy(plan.get("legend", []))
    base["uncertainty"] = copy.deepcopy(plan.get("uncertainty", []))
    base["narrative"] = copy.deepcopy(plan.get("narrative", {}))
    return base


def _slice_panel(plan, panel):
    px, py, pw, ph = _nums(panel["rect"])
    W, H = _nums(plan["meta"]["canvas_px"])
    scale = min((W - 120.0) / pw, (H - 120.0) / ph)
    off_x = (W - pw * scale) / 2 - px * scale
    off_y = (H - ph * scale) / 2 - py * scale
    def tpt(point):
        return [round(float(point[0]) * scale + off_x, 2), round(float(point[1]) * scale + off_y, 2)]
    def trect(rect):
        x, y, w, h = _nums(rect)
        return [round(x * scale + off_x, 2), round(y * scale + off_y, 2), round(w * scale, 2), round(h * scale, 2)]
    base = _base_slice(plan)
    base["panels"] = [dict(panel, rect=trect(panel["rect"]))]
    base["entities"] = [dict(e, rect=trect(e["rect"])) for e in plan.get("entities", [])
                        if e.get("panel") == panel["id"] and "rect" in e]
    member_ids = {e["id"] for e in base["entities"]}
    base["relations"] = [dict(r, waypoints=[tpt(q) for q in r["waypoints"]]) for r in plan.get("relations", [])
                         if r.get("from") in member_ids and r.get("to") in member_ids and r.get("waypoints")]
    for t in plan.get("texts", []):
        x, y = (float(v) for v in t["xy"])
        if px <= x <= px + pw and py <= y <= py + ph:
            adjusted = dict(t, xy=tpt(t["xy"]))
            if "width" in adjusted:
                adjusted["width"] = round(float(adjusted["width"]) * scale, 2)
            if "height" in adjusted:
                adjusted["height"] = round(float(adjusted["height"]) * scale, 2)
            base["texts"].append(adjusted)
    for c in plan.get("charts", []):
        cx, cy, cw, ch = _nums(c["rect"])
        if px <= cx + cw / 2 <= px + pw and py <= cy + ch / 2 <= py + ph:
            base["charts"].append(dict(c, rect=trect(c["rect"])))
    return base


def _slice_chart(plan, chart):
    cx, cy, cw, ch = _nums(chart["rect"])
    W, H = _nums(plan["meta"]["canvas_px"])
    scale = min((W - 160.0) / cw, (H - 160.0) / ch)
    off_x = (W - cw * scale) / 2 - cx * scale
    off_y = (H - ch * scale) / 2 - cy * scale
    def trect(rect):
        x, y, w, h = _nums(rect)
        return [round(x * scale + off_x, 2), round(y * scale + off_y, 2), round(w * scale, 2), round(h * scale, 2)]
    base = _base_slice(plan)
    base["charts"] = [dict(chart, rect=trect(chart["rect"]))]
    return base


def build_decks(plan, mode):
    """Return [(label, slice_plan)] for the PPTX deck."""
    if mode == "single":
        return [("overview", plan)]
    decks = [("overview", plan)]
    stage_order = {"question": 0, "method": 1, "results": 2, "conclusion": 3}
    for panel in sorted(plan.get("panels", []), key=lambda q: (stage_order.get(q.get("stage"), 4), q.get("id", ""))):
        decks.append((f"{panel.get('stage', 'other')}:{panel.get('id', 'panel')}", _slice_panel(plan, panel)))
    for chart in plan.get("charts", []):
        decks.append((f"chart:{chart.get('id', 'chart')}", _slice_chart(plan, chart)))
    return decks


def master_xml():
    root = group_root()
    tx = '''<p:txStyles><p:titleStyle><a:lvl1pPr algn="l"><a:defRPr sz="3200" b="1"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="Arial"/><a:ea typeface="Noto Sans CJK SC"/></a:defRPr></a:lvl1pPr></p:titleStyle><p:bodyStyle><a:lvl1pPr><a:defRPr sz="1800"><a:latin typeface="Arial"/><a:ea typeface="Noto Sans CJK SC"/></a:defRPr></a:lvl1pPr></p:bodyStyle><p:otherStyle><a:lvl1pPr><a:defRPr sz="1800"><a:latin typeface="Arial"/><a:ea typeface="Noto Sans CJK SC"/></a:defRPr></a:lvl1pPr></p:otherStyle></p:txStyles>'''
    return XML_HEAD + f'''<p:sldMaster xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}"><p:cSld><p:spTree>{root}</p:spTree></p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/><p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>{tx}</p:sldMaster>'''


def notes_master_xml():
    return XML_HEAD + f'''<p:notesMaster xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}"><p:cSld><p:spTree>{group_root()}</p:spTree></p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/><p:notesStyle><a:lvl1pPr><a:defRPr sz="1200"><a:latin typeface="Arial"/><a:ea typeface="Noto Sans CJK SC"/></a:defRPr></a:lvl1pPr></p:notesStyle></p:notesMaster>'''


def package_multi(plan, deck_items):
    """deck_items: list of (label, deck, notes_text)."""
    title = clean_text(plan.get("meta", {}).get("title", "Harbor graphical abstract"), "meta.title")
    case_id = clean_text(plan.get("meta", {}).get("case_id", ""), "meta.case_id")
    n = len(deck_items)
    if n < 1:
        raise PlanError("deck has no slides")
    files = {}
    slide_overrides = "".join(
        f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        f'<Override PartName="/ppt/notesSlides/notesSlide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>'
        for i in range(1, n + 1))
    files["[Content_Types].xml"] = XML_HEAD + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/><Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/><Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>' + slide_overrides + '<Override PartName="/ppt/notesMasters/notesMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml"/><Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/><Override PartName="/ppt/theme/theme2.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/><Override PartName="/ppt/presProps.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presProps+xml"/><Override PartName="/ppt/viewProps.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.viewProps+xml"/><Override PartName="/ppt/tableStyles.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.tableStyles+xml"/><Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/><Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/></Types>'
    files["_rels/.rels"] = XML_HEAD + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/><Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/></Relationships>'
    sld_ids = "".join(f'<p:sldId id="{256 + i}" r:id="rId{3 + i}"/>' for i in range(n))
    files["ppt/presentation.xml"] = XML_HEAD + f'<p:presentation xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}" saveSubsetFonts="1"><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst><p:notesMasterIdLst><p:notesMasterId r:id="rId2"/></p:notesMasterIdLst><p:sldIdLst>{sld_ids}</p:sldIdLst><p:sldSz cx="{EMU_W}" cy="{deck_items[0][1].slide_h}" type="custom"/><p:notesSz cx="6858000" cy="9144000"/><p:defaultTextStyle><a:defPPr><a:defRPr lang="en-US"/></a:defPPr></p:defaultTextStyle></p:presentation>'
    slide_rels = "".join(f'<Relationship Id="rId{3 + i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{i + 1}.xml"/>' for i in range(n))
    files["ppt/_rels/presentation.xml.rels"] = XML_HEAD + f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster" Target="notesMasters/notesMaster1.xml"/>{slide_rels}<Relationship Id="rId{3 + n}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/presProps" Target="presProps.xml"/><Relationship Id="rId{4 + n}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/viewProps" Target="viewProps.xml"/><Relationship Id="rId{5 + n}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/tableStyles" Target="tableStyles.xml"/><Relationship Id="rId{6 + n}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="theme/theme1.xml"/></Relationships>'
    titles = "".join(f"<vt:lpstr>{escape(title)}</vt:lpstr>" for _ in range(n))
    for i, (label, deck, notes) in enumerate(deck_items, 1):
        files[f"ppt/slides/slide{i}.xml"] = slide_xml(deck)
        files[f"ppt/slides/_rels/slide{i}.xml.rels"] = XML_HEAD + f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" Target="../notesSlides/notesSlide{i}.xml"/></Relationships>'
        files[f"ppt/notesSlides/notesSlide{i}.xml"] = notes_slide_xml(notes)
        files[f"ppt/notesSlides/_rels/notesSlide{i}.xml.rels"] = XML_HEAD + f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster" Target="../notesMasters/notesMaster1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="../slides/slide{i}.xml"/></Relationships>'
    files["ppt/slideMasters/slideMaster1.xml"] = master_xml()
    files["ppt/slideMasters/_rels/slideMaster1.xml.rels"] = XML_HEAD + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme1.xml"/></Relationships>'
    files["ppt/slideLayouts/slideLayout1.xml"] = XML_HEAD + f'<p:sldLayout xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}" type="blank" preserve="1"><p:cSld name="Blank"><p:spTree>{group_root()}</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>'
    files["ppt/slideLayouts/_rels/slideLayout1.xml.rels"] = XML_HEAD + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/></Relationships>'
    files["ppt/notesMasters/notesMaster1.xml"] = notes_master_xml()
    files["ppt/notesMasters/_rels/notesMaster1.xml.rels"] = XML_HEAD + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme2.xml"/></Relationships>'
    files["ppt/theme/theme1.xml"] = theme_xml()
    files["ppt/theme/theme2.xml"] = theme_xml("Harbor Notes")
    files["ppt/presProps.xml"] = XML_HEAD + f'<p:presentationPr xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}"/>'
    files["ppt/viewProps.xml"] = XML_HEAD + f'<p:viewPr xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}" lastView="sldView"/>'
    files["ppt/tableStyles.xml"] = XML_HEAD + f'<a:tblStyleLst xmlns:a="{NS_A}" def="{{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}}"/>'
    files["docProps/core.xml"] = XML_HEAD + f'<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:dcmitype="http://purl.org/dc/dcmitype/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><dc:title>{escape(title)}</dc:title><dc:subject>Harbor graphical abstract</dc:subject><dc:creator>Harbor</dc:creator><cp:keywords>{escape(case_id)}</cp:keywords><cp:revision>1</cp:revision><dcterms:created xsi:type="dcterms:W3CDTF">{CORE_DATE}</dcterms:created><dcterms:modified xsi:type="dcterms:W3CDTF">{CORE_DATE}</dcterms:modified></cp:coreProperties>'
    files["docProps/app.xml"] = XML_HEAD + f'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"><Application>Microsoft Office PowerPoint</Application><PresentationFormat>Custom</PresentationFormat><Slides>{n}</Slides><Notes>{n}</Notes><HiddenSlides>0</HiddenSlides><MMClips>0</MMClips><ScaleCrop>false</ScaleCrop><HeadingPairs><vt:vector size="2" baseType="variant"><vt:variant><vt:lpstr>Slides</vt:lpstr></vt:variant><vt:variant><vt:i4>{n}</vt:i4></vt:variant></vt:vector></HeadingPairs><TitlesOfParts><vt:vector size="{n}" baseType="lpstr">{titles}</vt:vector></TitlesOfParts><Company></Company><LinksUpToDate>false</LinksUpToDate><SharedDoc>false</SharedDoc><HyperlinksChanged>false</HyperlinksChanged><AppVersion>16.0000</AppVersion></Properties>'
    return {name: data.encode("utf-8") for name, data in files.items()}


def zip_bytes(files):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o600 << 16
            archive.writestr(info, files[name])
    return stream.getvalue()


REQUIRED = {
    "[Content_Types].xml", "_rels/.rels", "docProps/core.xml", "docProps/app.xml",
    "ppt/presentation.xml", "ppt/_rels/presentation.xml.rels", "ppt/presProps.xml",
    "ppt/viewProps.xml", "ppt/tableStyles.xml", "ppt/theme/theme1.xml", "ppt/theme/theme2.xml",
    "ppt/slideMasters/slideMaster1.xml", "ppt/slideMasters/_rels/slideMaster1.xml.rels",
    "ppt/slideLayouts/slideLayout1.xml", "ppt/slideLayouts/_rels/slideLayout1.xml.rels",
    "ppt/notesMasters/notesMaster1.xml", "ppt/notesMasters/_rels/notesMaster1.xml.rels",
}


def validate_pptx(path):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise PlanError("output ZIP contains duplicate entries")
        missing = REQUIRED - set(names)
        if missing:
            raise PlanError(f"output is missing package entries: {sorted(missing)}")
        slides = sorted(name for name in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", name))
        notes = sorted(name for name in names if re.fullmatch(r"ppt/notesSlides/notesSlide\d+\.xml", name))
        if not slides:
            raise PlanError("output has no slides")
        if len(notes) != len(slides):
            raise PlanError(f"slide/notes count mismatch: {len(slides)} slides, {len(notes)} notes")
        bad = archive.testzip()
        if bad:
            raise PlanError(f"output ZIP CRC failure: {bad}")
        for info in archive.infolist():
            if info.date_time != ZIP_DATE:
                raise PlanError(f"non-deterministic timestamp on {info.filename}")
        for name in names:
            if name.endswith(".xml") or name.endswith(".rels"):
                try:
                    root = ET.fromstring(archive.read(name))
                except ET.ParseError as exc:
                    raise PlanError(f"invalid XML in {name}: {exc}") from None
                if name.endswith(".rels"):
                    if name == "_rels/.rels":
                        base = ""
                    else:
                        prefix, filename = name.rsplit("/_rels/", 1)
                        source = posixpath.join(prefix, filename[:-5])
                        base = posixpath.dirname(source)
                    for rel in root:
                        if rel.attrib.get("TargetMode") == "External":
                            continue
                        target = rel.attrib.get("Target", "")
                        resolved = posixpath.normpath(target.lstrip("/") if target.startswith("/") else posixpath.join(base, target))
                        if resolved not in names:
                            raise PlanError(f"broken relationship in {name}: {target}")




def load_plan(path):
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise PlanError(f"cannot read plan: {exc}") from None
    try:
        plan = json.loads(raw, parse_float=Decimal)
    except (json.JSONDecodeError, InvalidOperation) as exc:
        raise PlanError(f"invalid plan JSON: {exc}") from None
    if not isinstance(plan, dict):
        raise PlanError("plan root must be an object")
    return plan


def export(plan_path, out_path, notes_path=None, mode="single"):
    plan = load_plan(plan_path)
    deck_items = []
    with localcontext() as context:
        context.prec = 50
        for label, slice_plan in build_decks(plan, mode):
            deck_items.append((label, Deck(slice_plan), notes_text(slice_plan)))
    files = package_multi(plan, deck_items)
    data = zip_bytes(files)
    out = Path(out_path)
    if notes_path and os.path.abspath(out) == os.path.abspath(notes_path):
        raise PlanError("--notes and --out must be different files")
    notes_markdown = "\n\n".join(
        f"# Slide {i} \u2014 {label}\n\n{notes}" for i, (label, _, notes) in enumerate(deck_items, 1))
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        validate_pptx(out)
        if notes_path:
            notes_out = Path(notes_path)
            notes_out.parent.mkdir(parents=True, exist_ok=True)
            with notes_out.open("w", encoding="utf-8", newline="\n") as handle:
                handle.write(notes_markdown)
    except OSError as exc:
        raise PlanError(f"cannot write output: {exc}") from None
    shape_count = sum(deck.next_id - 2 for _, deck, _ in deck_items)
    return {"pptx": str(out), "slide_count": len(deck_items), "shape_count": shape_count,
            "notes_characters": len(notes_markdown), "sha256": hashlib.sha256(out.read_bytes()).hexdigest()}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Export a Harbor plan.json as an editable one-slide PPTX")
    parser.add_argument("plan", help="input plan.json")
    parser.add_argument("--out", required=True, help="output PPTX")
    parser.add_argument("--notes", help="also write UTF-8 speaker notes as Markdown")
    parser.add_argument("--mode", choices=("single", "deck"), default="single",
                        help="single: one full-graphic slide; deck: overview plus one slide per panel and per chart")
    args = parser.parse_args(argv)
    try:
        summary = export(args.plan, args.out, args.notes, args.mode)
    except (PlanError, OSError, ValueError, TypeError) as exc:
        print(f"pptx_export.py: error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
