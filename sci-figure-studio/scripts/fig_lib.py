#!/usr/bin/env python3
"""fig_lib.py - shared utilities for the sci-figure-studio pipeline.

Everything in this pipeline is deterministic and dependency-light:
  - model validation (model_check.py and make_schematic.py share this)
  - text metrics (PIL when available, heuristic otherwise; CJK aware)
  - SVG building (layered, every element carries data-evidence-* attributes)
  - parallel PIL rasterisation of the same drawing model (guaranteed PNG
    without any external converter)
  - layered layout for entity-relation schematics

No file I/O side effects: this module is imported by the pipeline scripts.
"""
from __future__ import annotations

import json
import math
import os
import re
import unicodedata

# --------------------------------------------------------------------------
# constants

RELATION_TYPES = [
    "activates", "inhibits", "binds", "modifies", "transports",
    "indirect", "precedes", "contains", "parallels",
]
DIRECTIONS = ["A_to_B", "B_to_A", "bidirectional", "unknown"]

FONT_STACK = (
    "Helvetica, Arial, 'DejaVu Sans', 'Noto Sans', "
    "'Noto Sans CJK SC', 'Noto Sans SC', sans-serif"
)
C_TEXT = "#1F2933"
C_SUB = "#4B5563"
C_EDGE = "#1F2933"
C_GROUP_STROKE = "#9AA5B1"
C_GROUP_LABEL = "#4B5563"
C_WHITE = "#FFFFFF"

F_TITLE = 19.0
F_LABEL = 14.0
F_SUB = 10.0
F_ELABEL = 11.0
F_LEGEND = 12.0
F_GLABEL = 11.0
F_AXIS = 12.0
F_TICK = 10.5

PAD_X, PAD_Y = 14.0, 10.0
RANK_VGAP = 84.0
NODE_HGAP = 42.0
MARGIN = 46.0
NODE_MAX_W = 260.0
ARROW_SHORTEN = 12.0
EDGE_LABEL_GAP = 14.0

GENERATOR = "sci-figure-studio 1.0"


# --------------------------------------------------------------------------
# text metrics

_font_cache: dict = {}


def find_fonts():
    """Return {"latin": path or None, "cjk": [(path, index)]} discovered at runtime."""
    if "result" in _font_cache:
        return _font_cache["result"]
    latin = None
    cjk = []
    candidates = []

    def _walk(root, depth=0):
        if depth > 6:
            return
        try:
            entries = os.listdir(root)
        except OSError:
            return
        for name in entries:
            p = os.path.join(root, name)
            if os.path.isdir(p):
                if name not in (".git", "__pycache__", "node_modules"):
                    _walk(p, depth + 1)
                continue
            low = name.lower()
            if low.endswith((".ttf", ".otf", ".ttc")):
                candidates.append(p)

    for root in ("/usr/share/fonts", "/usr/local/share/fonts", os.path.expanduser("~/.fonts")):
        _walk(root)

    cjk_hits, latin_hits = [], []
    for p in candidates:
        low = p.lower()
        if "dejavusans" in low and "bold" not in low and "oblique" not in low:
            latin_hits.append((0, p))
        elif any(k in low for k in ("notosanscjk", "sourcehansans", "wqy", "uming", "ukai", "pingfang", "simhei", "microsoftyahei")):
            cjk_hits.append((0, p))

    try:
        from matplotlib import font_manager
        try:
            latin_hits.append((1, font_manager.findfont("DejaVu Sans", fallback_to_default=False)))
        except Exception:
            pass
    except Exception:
        pass

    if latin_hits:
        latin = sorted(latin_hits)[0][1]

    def _cjk_rank(p):
        low = p.lower()
        if "regular" in low:
            return 0
        if "black" in low:
            return 3
        if "bold" in low:
            return 2
        return 1

    cjk_hits = sorted(cjk_hits, key=lambda t: (_cjk_rank(t[1]), t[0], t[1]))
    for _, p in cjk_hits:
        idx = 0
        if p.lower().endswith(".ttc"):
            try:
                from PIL import ImageFont
                for i in range(4):
                    try:
                        ImageFont.truetype(p, 12, index=i)
                        idx = i
                        break
                    except Exception:
                        continue
            except Exception:
                pass
        cjk.append((p, idx))
    _font_cache["result"] = {"latin": latin, "cjk": cjk}
    return _font_cache["result"]


def _get_pil_font(size: int):
    key = ("latin", size)
    if key in _font_cache:
        return _font_cache[key]
    f = None
    fonts = find_fonts()
    if fonts["latin"]:
        try:
            from PIL import ImageFont
            f = ImageFont.truetype(fonts["latin"], size)
        except Exception:
            f = None
    if f is None:
        try:
            from PIL import ImageFont
            f = ImageFont.load_default()
        except Exception:
            f = None
    _font_cache[key] = f
    return f


def _get_pil_cjk(size: int):
    key = ("cjk", size)
    if key in _font_cache:
        return _font_cache[key]
    f = None
    for path, idx in find_fonts()["cjk"]:
        try:
            from PIL import ImageFont
            f = ImageFont.truetype(path, size, index=idx)
            break
        except Exception:
            continue
    _font_cache[key] = f
    return f


def is_cjk(ch: str) -> bool:
    o = ord(ch)
    return (
        (0x2E80 <= o and o <= 0x9FFF) or (0x3040 <= o and o <= 0x30FF)
        or (0xAC00 <= o and o <= 0xD7AF) or (0xF900 <= o and o <= 0xFAFF)
    )


def est_text_width(s: str, size: float) -> float:
    """Width in SVG px units. Measured with the same font file and the same
    em-size convention the PIL rasteriser uses (so layout and preview can never
    disagree); 5% headroom covers bold/ browser-font variation."""
    qsize = int(round(size * 4))
    font = (_get_pil_cjk(qsize) if any(is_cjk(c) for c in s)
            else None) or _get_pil_font(qsize)
    if font is not None:
        try:
            return font.getlength(s) / 4.0 * 1.05
        except Exception:
            pass
    w = 0.0
    for ch in s:
        if is_cjk(ch):
            w += size
        elif ch in "MW@#%&":
            w += size * 0.78
        elif ch.isupper() or ch.isdigit():
            w += size * 0.62
        elif ch.isspace():
            w += size * 0.32
        else:
            w += size * 0.5
    return w


def wrap_label(label: str, max_w: float, size: float) -> list:
    label = str(label)
    if est_text_width(label, size) <= max_w:
        return [label]
    words = re.split(r"([\s,;()\[\]+-/])", label)
    lines, cur = [], ""
    for piece in words:
        if not piece:
            continue
        candidate = cur + piece
        if est_text_width(candidate, size) > max_w and cur:
            lines.append(cur)
            cur = piece
        else:
            cur = candidate
    if cur:
        lines.append(cur)
    # hard per-character break for overlong CJK runs
    out = []
    for ln in lines:
        if est_text_width(ln, size) <= max_w:
            out.append(ln)
            continue
        acc = ""
        for ch in ln:
            if est_text_width(acc + ch, size) > max_w and acc:
                out.append(acc)
                acc = ch
            else:
                acc += ch
        if acc:
            out.append(acc)
    return out or [""]


def sanitize_id(raw: str) -> str:
    s = unicodedata.normalize("NFKD", str(raw))
    s = re.sub(r"[^A-Za-z0-9_.-]+", "-", s).strip("-")
    if not s:
        s = "x"
    if s[0].isdigit():
        s = "n" + s
    return s[:80]


def fmt_float(v: float, nd=2) -> str:
    if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
        return "0"
    return ("%%.%df" % nd) % float(v)


def unit(v):
    L = math.hypot(v[0], v[1]) or 1.0
    return (v[0] / L, v[1] / L)


# --------------------------------------------------------------------------
# model validation (shared by model_check.py and make_schematic.py)

def check_model(model: dict) -> dict:
    """Validate a figure model. Returns {"errors": [...], "warns": [...]}."""
    errors, warns = [], []

    if not isinstance(model, dict):
        return {"errors": ["not_a_json_object"], "warns": warns}
    entities = model.get("entities") or []
    relations = model.get("relations") or []
    groups = model.get("groups") or []
    if not entities and not relations:
        errors.append("empty_model")

    seen_e, seen_g, seen_r = set(), set(), set()
    for e in entities:
        eid = e.get("id")
        if not eid:
            errors.append("entity_missing_id")
            continue
        if eid in seen_e:
            errors.append("duplicate_entity_id:" + str(eid))
        seen_e.add(eid)
        if sanitize_id(str(eid)) != str(eid):
            warns.append("id_needs_sanitising:" + str(eid))
        if not (e.get("label") or "").strip():
            errors.append("entity_missing_label:" + str(eid))
        if not (e.get("evidence") or {}).get("quote"):
            warns.append("entity_no_evidence:" + str(eid))

    for g in groups:
        gid = g.get("id")
        if not gid:
            errors.append("group_missing_id")
            continue
        if gid in seen_g:
            errors.append("duplicate_group_id:" + str(gid))
        seen_g.add(gid)
        members = g.get("members") or []
        if not members:
            warns.append("empty_group:" + str(gid))
        for m in members:
            if m not in seen_e and m not in seen_g:
                errors.append("dangling_group_member:%s->%s" % (gid, m))
            if m == gid:
                errors.append("group_self_containment:" + str(gid))
        if not (g.get("evidence") or {}).get("quote"):
            warns.append("group_no_evidence:" + str(gid))

    # containment cycles
    parent = {g["id"]: None for g in groups}
    for g in groups:
        for m in g.get("members") or []:
            if m in parent:
                parent[m] = g["id"]
    for g in groups:
        cur, seen = g["id"], set()
        while cur in parent and parent[cur]:
            cur = parent[cur]
            if cur == g["id"]:
                errors.append("group_cycle:" + str(g["id"]))
                break
            if cur in seen:
                break
            seen.add(cur)

    for r in relations:
        rid = r.get("id")
        if not rid:
            errors.append("relation_missing_id")
            continue
        if rid in seen_r:
            errors.append("duplicate_relation_id:" + str(rid))
        seen_r.add(rid)
        f, t = r.get("from"), r.get("to")
        if f not in seen_e and f not in seen_g:
            errors.append("dangling_relation_endpoint:%s.from=%s" % (rid, f))
        if t not in seen_e and t not in seen_g:
            errors.append("dangling_relation_endpoint:%s.to=%s" % (rid, t))
        rtype = r.get("type")
        if rtype not in RELATION_TYPES:
            errors.append("unknown_relation_type:%s=%s" % (rid, rtype))
        direction = r.get("direction")
        if direction not in DIRECTIONS:
            errors.append("invalid_direction:%s=%s" % (rid, direction))
        ev = r.get("evidence") or {}
        if not (ev.get("quote") or "").strip():
            errors.append("relation_no_evidence:" + str(rid))
        if f == t and rtype not in ("parallels", "contains"):
            warns.append("self_loop:" + str(rid))

    return {"errors": errors, "warns": warns}


def load_symbols(skill_root: str) -> dict:
    p = os.path.join(skill_root, "symbols", "symbols.json")
    with open(p, "r", encoding="utf-8") as fh:
        return json.load(fh)


def load_palettes(skill_root: str) -> dict:
    p = os.path.join(skill_root, "symbols", "palettes.json")
    with open(p, "r", encoding="utf-8") as fh:
        return json.load(fh)


# --------------------------------------------------------------------------
# SVG building

_ATTR_ESCAPE = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}


def esc(s) -> str:
    return "".join(_ATTR_ESCAPE.get(ch, ch) for ch in str(s))


class Drawing:
    """Ordered list of primitives; renders to SVG and to PIL in parallel."""

    def __init__(self, width: float, height: float, physical_width_mm=None):
        self.width, self.height = width, height
        self.physical_width_mm = physical_width_mm
        self.items = []
        self._group_stack = []

    # -- primitives -----------------------------------------------------
    def rect(self, x, y, w, h, *, rx=0, fill="none", stroke=None, sw=1.0,
             dash=None, eid=None, cls=None, data=None):
        self.items.append({
            "kind": "rect", "x": x, "y": y, "w": w, "h": h, "rx": rx,
            "fill": fill, "stroke": stroke, "sw": sw, "dash": dash,
            "id": eid, "cls": cls, "data": data or {},
        })

    def line(self, pts, *, stroke=C_EDGE, sw=1.4, dash=None, eid=None,
             cls=None, data=None, arrow_start=False, arrow_end=False,
             arrow_bar=False):
        self.items.append({
            "kind": "line", "pts": list(pts), "stroke": stroke, "sw": sw,
            "dash": dash, "id": eid, "cls": cls, "data": data or {},
            "arrow_start": arrow_start, "arrow_end": arrow_end,
            "arrow_bar": arrow_bar,
        })

    def polygon(self, pts, *, fill=C_EDGE, stroke=None, sw=0.8, eid=None,
                cls=None, data=None):
        self.items.append({
            "kind": "polygon", "pts": list(pts), "fill": fill,
            "stroke": stroke, "sw": sw, "id": eid, "cls": cls, "data": data or {},
        })

    def text(self, x, y, s, *, size=F_LABEL, fill=C_TEXT, anchor="start",
             weight=None, style=None, family=FONT_STACK, eid=None, cls=None,
             data=None, rotate=0.0):
        self.items.append({
            "kind": "text", "x": x, "y": y, "s": str(s), "size": size,
            "fill": fill, "anchor": anchor, "weight": weight, "style": style,
            "family": family, "id": eid, "cls": cls, "data": data or {},
            "rotate": rotate,
        })

    def group_open(self, eid=None, cls=None, data=None):
        self._group_stack.append(len(self.items))
        self.items.append({"kind": "group_open", "id": eid, "cls": cls, "data": data or {}})

    def group_close(self):
        self.items.append({"kind": "group_close"})

    # -- serialisation ---------------------------------------------------
    def to_svg(self) -> str:
        w = fmt_float(self.width, 2)
        h = fmt_float(self.height, 2)
        head = ['<?xml version="1.0" encoding="UTF-8"?>']
        if self.physical_width_mm:
            mm_h = self.physical_width_mm * self.height / max(self.width, 1e-9)
            head.append(
                '<svg xmlns="http://www.w3.org/2000/svg" width="%smm" height="%smm" '
                'viewBox="0 0 %s %s" font-family="%s">'
                % (fmt_float(self.physical_width_mm, 3), fmt_float(mm_h, 3), w, h, FONT_STACK)
            )
        else:
            head.append(
                '<svg xmlns="http://www.w3.org/2000/svg" width="%s" height="%s" '
                'viewBox="0 0 %s %s" font-family="%s">'
                % (w, h, w, h, FONT_STACK)
            )
        out = []
        for it in self.items:
            if it["kind"] == "group_open":
                attrs = []
                if it.get("id"):
                    attrs.append('id="%s"' % esc(it["id"]))
                if it.get("cls"):
                    attrs.append('class="%s"' % esc(it["cls"]))
                for k, v in it.get("data", {}).items():
                    attrs.append('data-%s="%s"' % (esc(k), esc(v)))
                out.append("<g %s>" % " ".join(attrs))
            elif it["kind"] == "group_close":
                out.append("</g>")
            elif it["kind"] == "rect":
                attrs = ['x="%s" y="%s" width="%s" height="%s" rx="%s"' % (
                    fmt_float(it["x"]), fmt_float(it["y"]), fmt_float(it["w"]),
                    fmt_float(it["h"]), fmt_float(it["rx"]))]
                if it["fill"]:
                    attrs.append('fill="%s"' % esc(it["fill"]))
                else:
                    attrs.append('fill="none"')
                if it["stroke"]:
                    attrs.append('stroke="%s" stroke-width="%s"' % (esc(it["stroke"]), fmt_float(it["sw"])))
                if it.get("dash"):
                    attrs.append('stroke-dasharray="%s"' % esc(it["dash"]))
                self._add_common(attrs, it)
                out.append("<rect %s/>" % " ".join(attrs))
            elif it["kind"] == "line":
                pts = " ".join("%s,%s" % (fmt_float(x), fmt_float(y)) for x, y in it["pts"])
                attrs = ['points="%s"' % pts, 'fill="none"', 'stroke="%s"' % esc(it["stroke"]),
                         'stroke-width="%s"' % fmt_float(it["sw"]), 'stroke-linejoin="round"']
                if it.get("dash"):
                    attrs.append('stroke-dasharray="%s"' % esc(it["dash"]))
                self._add_common(attrs, it)
                out.append("<polyline %s/>" % " ".join(attrs))
            elif it["kind"] == "polygon":
                pts = " ".join("%s,%s" % (fmt_float(x), fmt_float(y)) for x, y in it["pts"])
                attrs = ['points="%s"' % pts, 'fill="%s"' % esc(it["fill"])]
                if it["stroke"]:
                    attrs.append('stroke="%s" stroke-width="%s"' % (esc(it["stroke"]), fmt_float(it["sw"])))
                self._add_common(attrs, it)
                out.append("<polygon %s/>" % " ".join(attrs))
            elif it["kind"] == "text":
                attrs = ['x="%s" y="%s" font-size="%s" fill="%s"' % (
                    fmt_float(it["x"]), fmt_float(it["y"]), fmt_float(it["size"]), esc(it["fill"]))]
                if it["anchor"] == "middle":
                    attrs.append('text-anchor="middle"')
                elif it["anchor"] == "end":
                    attrs.append('text-anchor="end"')
                if it.get("weight") == "bold":
                    attrs.append('font-weight="bold"')
                if it.get("style"):
                    attrs.append('font-style="%s"' % esc(it["style"]))
                if it.get("family"):
                    attrs.append('font-family="%s"' % esc(it["family"]))
                if it.get("rotate"):
                    attrs.append('transform="rotate(%s %s %s)"' % (
                        fmt_float(it["rotate"]), fmt_float(it["x"]), fmt_float(it["y"])))
                self._add_common(attrs, it)
                out.append("<text %s>%s</text>" % (" ".join(attrs), esc(it["s"])))
        return "\n".join(head) + "\n" + "\n".join(out) + "\n</svg>\n"

    @staticmethod
    def _add_common(attrs, it):
        if it.get("id"):
            attrs.append('id="%s"' % esc(it["id"]))
        if it.get("cls"):
            attrs.append('class="%s"' % esc(it["cls"]))
        for k, v in it.get("data", {}).items():
            attrs.append('data-%s="%s"' % (esc(k), esc(v)))

    # -- parallel PIL rasterisation -------------------------------------
    def to_pil(self, scale: float, fonts: dict) -> object:
        """Rasterise at `scale` px per svg unit. Returns PIL Image (RGB, white bg)."""
        try:
            from PIL import Image, ImageDraw, ImageFont
        except Exception:
            return None
        W, H = int(math.ceil(self.width * scale)), int(math.ceil(self.height * scale))
        img = Image.new("RGB", (W, H), "white")
        dr = ImageDraw.Draw(img)

        def P(x, y):
            return (x * scale, y * scale)

        def font_for(size: float, weight=None, text: str = ""):
            px = max(6, int(round(size * scale)))
            needs_cjk = any(is_cjk(c) for c in text)
            key = ("pil", px, bool(weight), needs_cjk)
            if key in _font_cache:
                return _font_cache[key]
            f = None
            try:
                paths = []
                if weight:
                    paths += [p for p, _ in fonts.get("cjk", []) if "bold" in p.lower()]
                cjk_paths = [p for p, _ in fonts.get("cjk", [])]
                if needs_cjk:
                    # a latin-only font renders CJK as tofu; lead with CJK
                    # (NotoSansCJK also carries full Latin glyphs)
                    paths += cjk_paths
                if fonts.get("latin"):
                    lat = fonts["latin"]
                    if weight:
                        bold = re.sub(r"(?i)(regular|\.ttf$)", "Bold", lat, count=1)
                        if bold != lat and os.path.exists(bold):
                            lat = bold
                    paths.append(lat)
                if not needs_cjk:
                    paths += cjk_paths
                for path in paths:
                    try:
                        f = ImageFont.truetype(path, px)
                        break
                    except Exception:
                        continue
                if f is None:
                    f = ImageFont.load_default()
            except Exception:
                f = ImageFont.load_default()
            _font_cache[key] = f
            return f

        # arrowheads
        for it in self.items:
            kind = it["kind"]

            def _col(c):
                return None if (c is None or c == "none") else c

            if kind == "rect":
                xy = [P(it["x"], it["y"]), P(it["x"] + it["w"], it["y"] + it["h"])]
                fill = _col(it["fill"])
                outline = _col(it["stroke"])
                width = max(1, int(round(it["sw"] * scale)))
                dr.rounded_rectangle(xy, radius=max(1, it["rx"] * scale), fill=fill, outline=outline, width=width)
            elif kind == "line":
                pts = [P(x, y) for x, y in it["pts"]]
                width = max(1, int(round(it["sw"] * scale)))
                stroke = _col(it["stroke"]) or "#1F2933"
                if it.get("dash") == "6,5":
                    dr.line(pts, fill=stroke, width=width, joint="curve")
                    # redraw dashed manually
                    img2 = Image.new("L", (W, H), 0)
                    dr2 = ImageDraw.Draw(img2)
                    segs = list(zip(pts, pts[1:]))
                    for (x0, y0), (x1, y1) in segs:
                        total = math.hypot(x1 - x0, y1 - y0)
                        if total == 0:
                            continue
                        step = 11 * scale
                        t = 0.0
                        while t < total:
                            t1 = min(t + step * 0.55, total)
                            a = (x0 + (x1 - x0) * t / total, y0 + (y1 - y0) * t / total)
                            b = (x0 + (x1 - x0) * t1 / total, y0 + (y1 - y0) * t1 / total)
                            dr2.line([a, b], fill=255, width=width)
                            t += step
                    col = tuple(int(it["stroke"].lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)) if it["stroke"].startswith("#") else (31, 41, 51)
                    img.paste(Image.new("RGB", (W, H), col), (0, 0), img2)
                else:
                    dr.line(pts, fill=stroke, width=width, joint="curve")
            elif kind == "polygon":
                dr.polygon([P(x, y) for x, y in it["pts"]], fill=_col(it["fill"]) or "#1F2933")
            elif kind == "text":
                f = font_for(it["size"], it.get("weight"), it["s"])
                xy = P(it["x"], it["y"])
                if it.get("anchor") == "middle":
                    try:
                        bbox = dr.textbbox((0, 0), it["s"], font=f)
                        xy = (xy[0] - (bbox[2] - bbox[0]) / 2, xy[1])
                    except Exception:
                        pass
                elif it.get("anchor") == "end":
                    try:
                        bbox = dr.textbbox((0, 0), it["s"], font=f)
                        xy = (xy[0] - (bbox[2] - bbox[0]), xy[1])
                    except Exception:
                        pass
                # SVG y is the baseline; PIL's default anchor is the ascender
                # top, so shift up by the font ascent or every label drifts
                # ~0.8em below its SVG position.
                try:
                    ascent, _descent = f.getmetrics()
                    xy = (xy[0], xy[1] - ascent)
                except Exception:
                    pass
                # rotated text is only used for axis labels; draw axis text
                # unrotated in the PIL fallback so the preview stays legible.
                dr.text(xy, it["s"], font=f, fill=_col(it["fill"]) or "#1F2933")
        return img
