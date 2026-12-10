#!/usr/bin/env python3
"""Render a deterministic, layered scientific graphical abstract from JSON.

Only the Python standard library is needed to create SVG.  PNG/PDF exporters
are discovered at run time; a missing exporter never invalidates the SVG.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape
LAYERS = ('background', 'panels', 'entities', 'relations', 'charts', 'labels', 'legend', 'annotations')
PALETTE = ('#0072B2', '#D55E00', '#009E73', '#CC79A7', '#E69F00', '#56B4E9', '#6E56A3', '#7A7A7A')
PANEL_FILL = {'question': '#E8F3FA', 'method': '#EAF6F1', 'results': '#FFF3E6', 'conclusion': '#F3ECF7', 'other': '#F2F4F5'}
MIN_FONT = {'entity': 8.0, 'panel': 9.0, 'text': 8.0, 'chart': 6.0, 'relation': 7.0, 'legend': 7.0}
STAGE_ORDER = {'question': 0, 'method': 1, 'results': 2, 'conclusion': 3, 'other': 4}

class PlanError(ValueError):
    """A user-correctable plan or command-line error."""

def is_num(v):
    try:
        return isinstance(v, (int, float, Decimal)) and (not isinstance(v, bool)) and math.isfinite(float(v))
    except (OverflowError, ValueError):
        return False

def fnum(v):
    """Compact, deterministic SVG geometry (not used for source data values)."""
    f = float(v)
    if abs(f) < 5e-07:
        f = 0.0
    return f'{f:.4f}'.rstrip('0').rstrip('.') or '0'

def data_num(v):
    """Preserve the JSON number's value, including Decimal trailing zeroes."""
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, int):
        return str(v)
    return repr(v)

def xml(v):
    s = str(v)
    for c in s:
        n = ord(c)
        if not (n in (9, 10, 13) or 32 <= n <= 55295 or 57344 <= n <= 65533 or (65536 <= n <= 1114111)):
            raise PlanError('text contains a character forbidden by XML 1.0')
    return escape(s, {'"': '&quot;', "'": '&apos;'})

def safe_id(prefix, raw):
    raw = str(raw)
    base = re.sub('[^A-Za-z0-9_.-]', '_', raw).strip('_') or 'item'
    if base != raw:
        base += '-' + hashlib.sha1(raw.encode('utf-8')).hexdigest()[:8]
    return prefix + '-' + base

def source_attr(obj):
    src = obj.get('source')
    if not src:
        return ''
    encoded = json.dumps(src, ensure_ascii=True, sort_keys=True, default=str, separators=(',', ':'))
    return f' data-source="{xml(encoded)}"'

def rect_float(rect):
    return tuple((float(v) for v in rect))

def char_width(c, size):
    if c == '\t':
        return size * 1.2
    if unicodedata.east_asian_width(c) in ('W', 'F'):
        return size
    if c.isspace():
        return size * 0.3
    if c in "ilI.,'`:;|!":
        return size * 0.29
    if c in 'mwMW@#%&':
        return size * 0.86
    if c.isupper():
        return size * 0.64
    if c.isdigit():
        return size * 0.56
    return size * 0.53

def text_width(text, size):
    return sum((char_width(c, size) for c in text))

def tokens(text):
    return re.findall("[A-Za-z0-9]+(?:[._+:/'’-][A-Za-z0-9]+)*|\\s+|.", text)

def wrap_text(text, width, size):
    width = max(1.0, float(width))
    result = []
    for paragraph in str(text).split('\n'):
        if paragraph == '':
            result.append('')
            continue
        lines, line = ([], '')
        for tok in tokens(paragraph):
            if tok.isspace():
                tok = ' '
            if not line and tok == ' ':
                continue
            if text_width(tok, size) > width and tok != ' ':
                if line:
                    lines.append(line.rstrip())
                    line = ''
                chunk = ''
                for c in tok:
                    if chunk and text_width(chunk + c, size) > width:
                        lines.append(chunk)
                        chunk = c
                    else:
                        chunk += c
                line = chunk
                continue
            candidate = line + tok
            if line and text_width(candidate, size) > width:
                lines.append(line.rstrip())
                line = '' if tok == ' ' else tok
            else:
                line = candidate
        if line or not lines:
            lines.append(line.rstrip())
        result.extend(lines)
    return result or ['']

def fit_measure(text, width, height, initial, minimum):
    """Return lines, size, required dimensions, overflow flag."""
    initial, minimum = (float(initial), float(minimum))
    if initial < minimum:
        minimum = initial
    steps = max(0, int(math.ceil((initial - minimum) * 2)))
    last = None
    for step in range(steps + 1):
        size = max(minimum, initial - step * 0.5)
        lines = wrap_text(text, width, size)
        req_w = max((text_width(s, size) for s in lines), default=0.0)
        req_h = len(lines) * size * 1.22
        last = (lines, size, req_w, req_h)
        if req_w <= width + 0.01 and req_h <= height + 0.01:
            return last + (False,)
    return last + (True,)

def nice_num(v):
    if abs(v) < 1e-12:
        return '0'
    return f'{v:.10g}'

def chart_domain(values):
    """Readable 1/2/2.5/5 ticks with headroom for exact value labels."""
    lo, hi = min(0.0, min(values)), max(0.0, max(values))
    if lo == hi:
        lo, hi = (-1.0, 1.0) if lo == 0 else (lo - abs(lo) * 0.1, hi + abs(hi) * 0.1)
    raw_step = (hi - lo) / 5 or 1.0
    magnitude = 10 ** math.floor(math.log10(raw_step))
    step = next(m * magnitude for m in (1, 2, 2.5, 5, 10) if raw_step <= m * magnitude)
    low = math.floor(lo / step) * step
    high = math.ceil(hi / step) * step
    if high == hi and high > 0:
        high += step
    if low == lo and low < 0:
        low -= step
    ticks = []
    for i in range(21):
        value = low + i * step
        if value > high + step * 1e-8:
            break
        ticks.append(0.0 if abs(value) < step * 1e-10 else value)
    return low, high, ticks


def load_plan(path):
    try:
        raw = Path(path).read_bytes()
    except OSError as e:
        raise PlanError(f'cannot read plan: {e}') from e
    try:

        def bad_constant(s):
            raise ValueError('non-finite number ' + s)
        plan = json.loads(raw.decode('utf-8-sig'), parse_float=Decimal, parse_constant=bad_constant)
    except (UnicodeError, json.JSONDecodeError, ValueError) as e:
        raise PlanError(f'invalid JSON plan: {e}') from e
    if not isinstance(plan, dict):
        raise PlanError('plan root must be an object')
    validate_plan(plan)
    return (plan, hashlib.sha256(raw).hexdigest())

def check(ok, message):
    if not ok:
        raise PlanError(message)

def require_rect(obj):
    r = obj.get('rect')
    check(isinstance(r, list) and len(r) == 4 and all((is_num(v) for v in r)), f'{obj.get("id", "?")}: rect must be four finite numbers')
    check(r[2] > 0 and r[3] > 0, f'{obj.get("id", "?")}: rect width/height must be positive')

def validate_plan(p):
    meta = p.get('meta')
    check(isinstance(meta, dict), 'meta must be an object')
    for key in ('case_id', 'title'):
        check(isinstance(meta.get(key), str) and meta[key], 'meta.' + key + ' must be non-empty text')
    for key in ('kind', 'operation'):
        check(key not in meta or isinstance(meta[key], str), 'meta.' + key + ' must be text')
    cp = meta.get('canvas_px')
    check(isinstance(cp, list) and len(cp) == 2 and all((is_num(v) for v in cp)) and (min(cp) > 0), 'meta.canvas_px must contain two positive numbers')
    if 'canvas_mm' in meta:
        cm = meta['canvas_mm']
        check(isinstance(cm, list) and len(cm) == 2 and all((is_num(v) for v in cm)) and (min(cm) > 0), 'meta.canvas_mm must contain two positive numbers')
    collections = {}
    for name in ('panels', 'entities', 'relations', 'texts', 'charts', 'legend', 'uncertainty'):
        value = p.get(name, [])
        check(isinstance(value, list), name + ' must be an array')
        collections[name] = value
    panel_ids, entity_ids = (set(), set())
    for collection in ('panels', 'entities', 'relations', 'texts', 'charts'):
        seen = set()
        for obj in collections[collection]:
            check(isinstance(obj, dict) and isinstance(obj.get('id'), str) and obj['id'], collection + ' entries need a non-empty string id')
            check(obj['id'] not in seen, f'duplicate {collection} id: {obj["id"]}')
            seen.add(obj['id'])
            check(isinstance(obj.get('source', {}), dict), f'{obj["id"]}: source must be an object')
    for obj in collections['panels']:
        require_rect(obj)
        check(obj.get('stage', 'other') in STAGE_ORDER, f'{obj["id"]}: invalid panel stage')
        check(isinstance(obj.get('title', ''), str), f'{obj["id"]}: title must be text')
        panel_ids.add(obj['id'])
    shapes = {'rect', 'roundrect', 'ellipse', 'circle', 'diamond', 'hexagon', 'cylinder', 'cell', 'particle', 'document'}
    for obj in collections['entities']:
        require_rect(obj)
        check(obj.get('shape', 'rect') in shapes, f'{obj["id"]}: invalid entity shape')
        check(obj.get('panel') in panel_ids, f'{obj["id"]}: unknown panel')
        check(isinstance(obj.get('label', ''), str), f'{obj["id"]}: label must be text')
        check('font_size' not in obj or (is_num(obj['font_size']) and obj['font_size'] > 0), f'{obj["id"]}: invalid font_size')
        entity_ids.add(obj['id'])
    kinds = {'arrow', 'inhibition', 'bidirectional', 'dashed', 'binding', 'recycle'}
    for obj in collections['relations']:
        check(obj.get('from') in entity_ids and obj.get('to') in entity_ids, f'{obj["id"]}: relation endpoints must be entity ids')
        check(obj.get('kind', 'arrow') in kinds, f'{obj["id"]}: invalid relation kind')
        check('width' not in obj or (is_num(obj['width']) and obj['width'] > 0), f'{obj["id"]}: invalid relation width')
        wp = obj.get('waypoints', [])
        check(isinstance(wp, list) and all((isinstance(q, list) and len(q) == 2 and all((is_num(v) for v in q)) for q in wp)), f'{obj["id"]}: invalid waypoints')
    for obj in collections['texts']:
        xy = obj.get('xy')
        check(isinstance(xy, list) and len(xy) == 2 and all((is_num(v) for v in xy)), f'{obj["id"]}: xy must be two finite numbers')
        check(isinstance(obj.get('content', ''), str), f'{obj["id"]}: content must be text')
        check(obj.get('role', 'label') in {'title', 'takeaway', 'caption', 'label', 'unit'} and obj.get('align', 'left') in {'left', 'center', 'right'}, f'{obj["id"]}: invalid role/alignment')
        for key in ('width', 'font_size'):
            check(key not in obj or (is_num(obj[key]) and obj[key] > 0), f'{obj["id"]}: invalid {key}')
    for obj in collections['charts']:
        require_rect(obj)
        check(obj.get('type') in {'bar', 'line', 'scatter'}, f'{obj["id"]}: invalid chart type')
        xs, series = (obj.get('x'), obj.get('series'))
        check(isinstance(xs, list) and xs and isinstance(series, list) and series, f'{obj["id"]}: chart x and series must be non-empty arrays')
        check(all((is_num(v) or isinstance(v, str) for v in xs)) and (obj['type'] != 'scatter' or all((is_num(v) for v in xs))), f'{obj["id"]}: invalid chart x values')
        for s in series:
            check(isinstance(s, dict) and isinstance(s.get('values'), list) and (len(s['values']) == len(xs)) and all((is_num(v) for v in s['values'])), f'{obj["id"]}: each series needs one finite value per x')
            check(isinstance(s.get('name', ''), str), f'{obj["id"]}: series name must be text')
        check(isinstance(obj.get('show_values', False), bool), f'{obj["id"]}: show_values must be boolean')
    for obj in collections['legend']:
        check(isinstance(obj, dict) and isinstance(obj.get('label'), str) and (obj.get('kind', 'swatch') in {'arrow', 'inhibition', 'dashed', 'swatch'}), 'legend entries need label and a valid kind')
    for obj in collections['uncertainty']:
        check(isinstance(obj, dict) and isinstance(obj.get('element'), str), 'uncertainty entries need an element id')

class Renderer:

    def __init__(self, plan, plan_sha, font_stack):
        self.plan, self.plan_sha, self.font_stack = (plan, plan_sha, font_stack)
        self.meta = plan['meta']
        self.w, self.h = (float(v) for v in self.meta['canvas_px'])
        if 'canvas_mm' in self.meta:
            self.mm_w, self.mm_h = (float(v) for v in self.meta['canvas_mm'])
        else:
            self.mm_w, self.mm_h = (self.w / 6.6667, self.h / 6.6667)
        self.layers = {name: [] for name in LAYERS}
        self.defs, self.overflows, self.warnings = ([], [], [])
        self.entity_rect, self.known_rect = ({}, {})
        self.label_boxes = []

    def overflow(self, element, ident, width, height, req_w, req_h):
        self.overflows.append({'element': element, 'id': str(ident), 'available': {'width': round(max(0, width), 2), 'height': round(max(0, height), 2)}, 'required': {'width': round(req_w, 2), 'height': round(req_h, 2)}})

    def text(self, element, ident, content, x, y, width, height, size, minimum, align='center', color='#17202A', weight='400', valign='center', extra=''):
        width, height = (max(1.0, float(width)), max(1.0, float(height)))
        lines, actual, req_w, req_h, over = fit_measure(content, width, height, size, minimum)
        if over:
            self.overflow(element, ident, width, height, req_w, req_h)
        anchor = {'left': 'start', 'center': 'middle', 'right': 'end'}[align]
        tx = x if align == 'left' else x + width if align == 'right' else x + width / 2
        total = len(lines) * actual * 1.22
        if valign == 'top':
            first_y = y + actual * 0.92
        elif valign == 'bottom':
            first_y = y + height - total + actual * 0.92
        else:
            first_y = y + (height - total) / 2 + actual * 0.92
        attrs = f' data-overflow="true"' if over else ''
        out = [f'<text id="{xml(safe_id("text-" + element, ident))}" x="{fnum(tx)}" y="{fnum(first_y)}" fill="{xml(color)}" font-size="{fnum(actual)}" font-weight="{xml(weight)}" text-anchor="{anchor}"{attrs} data-text-element="{xml(element)}" {extra}>']
        for i, line in enumerate(lines):
            if i == 0:
                out.append(f'<tspan x="{fnum(tx)}" y="{fnum(first_y)}">{xml(line)}</tspan>')
            else:
                out.append(f'<tspan x="{fnum(tx)}" dy="{fnum(actual * 1.22)}">{xml(line)}</tspan>')
        out.append('</text>')
        return ''.join(out)

    def draw_panels(self):
        indexed = list(enumerate(self.plan.get('panels', [])))
        indexed.sort(key=lambda q: (STAGE_ORDER[q[1].get('stage', 'other')], q[0]))
        for order, (_, p) in enumerate(indexed, 1):
            x, y, w, h = rect_float(p['rect'])
            pid = safe_id('panel', p['id'])
            stage = p.get('stage', 'other')
            self.known_rect[p['id']] = (x, y, w, h)
            fill = p.get('fill', PANEL_FILL[stage])
            stroke = p.get('stroke', '#90A4AE')
            out = [f'<g id="{xml(pid)}" data-panel-id="{xml(p["id"])}" data-stage="{xml(stage)}" data-reading-order="{order}"{source_attr(p)}>', f'<title>{xml(p.get("title", p["id"]))}</title>', f'<rect x="{fnum(x)}" y="{fnum(y)}" width="{fnum(w)}" height="{fnum(h)}" rx="12" fill="{xml(fill)}" stroke="{xml(stroke)}" stroke-width="1.5"/>']
            if p.get('title'):
                out.append(self.text('panel-title', p['id'], p['title'], x + 12, y + 6, max(1, w - 24), min(42, max(1, h - 12)), 16, MIN_FONT['panel'], 'left', '#263238', '700'))
            out.append('</g>')
            self.layers['panels'].append(''.join(out))

    def entity_shapes(self, e, fill, stroke):
        x, y, w, h = rect_float(e['rect'])
        shape = e.get('shape', 'rect')
        common = f'fill="{xml(fill)}" stroke="{xml(stroke)}" stroke-width="1.6"'
        cx, cy = (x + w / 2, y + h / 2)
        if shape == 'rect':
            return [f'<rect x="{fnum(x)}" y="{fnum(y)}" width="{fnum(w)}" height="{fnum(h)}" {common}/>']
        if shape == 'roundrect':
            return [f'<rect x="{fnum(x)}" y="{fnum(y)}" width="{fnum(w)}" height="{fnum(h)}" rx="{fnum(min(14, h / 5))}" {common}/>']
        if shape in ('ellipse', 'cell'):
            out = [f'<ellipse cx="{fnum(cx)}" cy="{fnum(cy)}" rx="{fnum(w / 2)}" ry="{fnum(h / 2)}" {common}/>']
            if shape == 'cell':
                out.append(f'<ellipse data-part="membrane" cx="{fnum(cx)}" cy="{fnum(cy)}" rx="{fnum(w * 0.45)}" ry="{fnum(h * 0.43)}" fill="none" stroke="{xml(stroke)}" stroke-width="1"/>')
                out.append(f'<circle data-part="nucleus" cx="{fnum(cx + w * 0.20)}" cy="{fnum(cy - h * 0.20)}" r="{fnum(min(w, h) * 0.10)}" fill="{xml(stroke)}" fill-opacity=".25" stroke="{xml(stroke)}" stroke-width="1"/>')
            return out
        if shape in ('circle', 'particle'):
            r = min(w, h) / 2
            out = [f'<circle cx="{fnum(cx)}" cy="{fnum(cy)}" r="{fnum(r)}" {common}/>']
            if shape == 'particle':
                out.append(f'<circle data-part="particle-highlight" cx="{fnum(cx - r * 0.28)}" cy="{fnum(cy - r * 0.28)}" r="{fnum(r * 0.22)}" fill="#FFFFFF" fill-opacity=".45" stroke="none"/>')
            return out
        if shape == 'diamond':
            pts = [(cx, y), (x + w, cy), (cx, y + h), (x, cy)]
        elif shape == 'hexagon':
            pts = [(x + w * 0.25, y), (x + w * 0.75, y), (x + w, cy), (x + w * 0.75, y + h), (x + w * 0.25, y + h), (x, cy)]
        elif shape == 'cylinder':
            ry = min(h * 0.16, w * 0.18)
            d = f'M {fnum(x)} {fnum(y + ry)} L {fnum(x)} {fnum(y + h - ry)} A {fnum(w / 2)} {fnum(ry)} 0 0 0 {fnum(x + w)} {fnum(y + h - ry)} L {fnum(x + w)} {fnum(y + ry)} A {fnum(w / 2)} {fnum(ry)} 0 0 1 {fnum(x)} {fnum(y + ry)} Z'
            return [f'<path d="{d}" {common}/>', f'<ellipse data-part="cylinder-top" cx="{fnum(cx)}" cy="{fnum(y + ry)}" rx="{fnum(w / 2)}" ry="{fnum(ry)}" {common}/>']
        elif shape == 'document':
            fold = min(w, h) * 0.22
            d = f'M {fnum(x)} {fnum(y)} L {fnum(x + w - fold)} {fnum(y)} L {fnum(x + w)} {fnum(y + fold)} L {fnum(x + w)} {fnum(y + h)} L {fnum(x)} {fnum(y + h)} Z'
            return [f'<path d="{d}" {common}/>', f'<path data-part="document-fold" d="M {fnum(x + w - fold)} {fnum(y)} L {fnum(x + w - fold)} {fnum(y + fold)} L {fnum(x + w)} {fnum(y + fold)} Z" fill="#FFFFFF" fill-opacity=".65" stroke="{xml(stroke)}" stroke-width="1"/>']
        else:
            return []
        points = ' '.join((f'{fnum(a)},{fnum(b)}' for a, b in pts))
        return [f'<polygon points="{points}" {common}/>']

    def draw_entities(self):
        for i, e in enumerate(self.plan.get('entities', [])):
            x, y, w, h = rect_float(e['rect'])
            self.entity_rect[e['id']] = (x, y, w, h)
            self.known_rect[e['id']] = (x, y, w, h)
            eid = safe_id('entity', e['id'])
            fill = e.get('fill', '#F5F9FB')
            stroke = e.get('stroke', PALETTE[i % len(PALETTE)])
            flags = ''
            if e.get('uncertain'):
                flags += ' data-uncertain="true" stroke-dasharray="6 3"'
            if e.get('decorative'):
                flags += ' data-decorative="true" opacity=".72" pointer-events="none"'
            tooltip = e.get('label', e['id'])
            if e.get('note'):
                tooltip += ' — ' + str(e['note'])
            out = [f'<g id="{xml(eid)}" data-entity-id="{xml(e["id"])}" data-shape="{xml(e.get("shape", "rect"))}"{flags}{source_attr(e)}>', f'<title>{xml(tooltip)}</title>']
            out.extend(self.entity_shapes(e, fill, stroke))
            if e.get('label'):
                shape = e.get('shape', 'rect')
                fw = 0.68 if shape in ('diamond', 'hexagon', 'circle', 'particle') else 0.84
                fh = 0.58 if shape == 'diamond' else 0.68
                if shape == 'cell':
                    fw, fh = 0.56, 0.52
                label_x = x + w * 0.07 if shape == 'cell' else x + w * (1 - fw) / 2
                out.append(self.text('entity-label', e['id'], e['label'], label_x, y + h * (1 - fh) / 2, w * fw, h * fh, e.get('font_size', 14), MIN_FONT['entity'], 'center', e.get('text_color', '#17202A'), '600'))
            out.append('</g>')
            self.layers['entities'].append(''.join(out))

    @staticmethod
    def boundary(rect, target):
        x, y, w, h = rect
        cx, cy = (x + w / 2, y + h / 2)
        dx, dy = (target[0] - cx, target[1] - cy)
        if abs(dx) + abs(dy) < 1e-09:
            return (x + w, cy)
        candidates = []
        if abs(dx) > 1e-09:
            candidates.append(w / 2 / abs(dx))
        if abs(dy) > 1e-09:
            candidates.append(h / 2 / abs(dy))
        t = min(candidates)
        return (cx + dx * t, cy + dy * t)

    @staticmethod
    def midpoint(points):
        lengths = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(points, points[1:])]
        total = sum(lengths)
        if total == 0:
            return (points[0], (1.0, 0.0))
        target = total / 2
        walked = 0.0
        for (a, b), length in zip(zip(points, points[1:]), lengths):
            if walked + length >= target and length:
                t = (target - walked) / length
                return ((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])), ((b[0] - a[0]) / length, (b[1] - a[1]) / length))
            walked += length
        a, b = (points[-2], points[-1])
        length = math.hypot(b[0] - a[0], b[1] - a[1]) or 1
        return (points[-1], ((b[0] - a[0]) / length, (b[1] - a[1]) / length))

    def marker(self, rid, color):
        mid = 'marker-' + rid
        self.defs.append(f'<marker id="{xml(mid)}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="10" markerHeight="10" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 Z" fill="{xml(color)}"/></marker>')
        return mid

    @staticmethod
    def intersects(a, b):
        return a[0] < b[0] + b[2] and a[0] + a[2] > b[0] and (a[1] < b[1] + b[3]) and (a[1] + a[3] > b[1])

    def relation_label(self, rel, ident, point, tangent, index):
        label = rel.get('label', '')
        if not label:
            return ''
        maxw = min(180.0, max(70.0, self.w * 0.15))
        lines = wrap_text(label, maxw - 10, 11)
        bw = min(maxw, max(30, max((text_width(s, 11) for s in lines)) + 10))
        bh = max(20, len(lines) * 13.42 + 6)
        px, py = point
        tx, ty = tangent
        nx, ny = (-ty, tx)
        candidates = []
        for along, normal in ((0, 16), (0, -16), (0, 32), (0, -32), (22, 16), (-22, -16)):
            cx = px + along * tx + normal * nx
            cy = py + along * ty + normal * ny
            candidates.append((cx - bw / 2, cy - bh / 2, bw, bh))
        obstacles = list(self.entity_rect.values()) + self.label_boxes

        def score(box):
            collision = sum((self.intersects(box, o) for o in obstacles))
            outside = max(0, -box[0]) + max(0, -box[1]) + max(0, box[0] + box[2] - self.w) + max(0, box[1] + box[3] - self.h)
            return collision * 10000 + outside
        box = min(enumerate(candidates), key=lambda q: (score(q[1]), q[0]))[1]
        self.label_boxes.append(box)
        x, y, w, h = box
        return f'<g data-relation-label="{xml(rel["id"])}"><rect x="{fnum(x)}" y="{fnum(y)}" width="{fnum(w)}" height="{fnum(h)}" rx="3" fill="#FFFFFF" fill-opacity=".90"/>' + self.text('relation-label', rel['id'], label, x + 4, y + 2, w - 8, h - 4, 11, MIN_FONT['relation'], 'center', rel.get('color', '#37474F'), '400') + '</g>'

    def draw_relations(self):
        for i, rel in enumerate(self.plan.get('relations', [])):
            a, b = (self.entity_rect[rel['from']], self.entity_rect[rel['to']])
            ac = (a[0] + a[2] / 2, a[1] + a[3] / 2)
            bc = (b[0] + b[2] / 2, b[1] + b[3] / 2)
            waypoints = [tuple((float(v) for v in q)) for q in rel.get('waypoints', [])]
            first = waypoints[0] if waypoints else bc
            last = waypoints[-1] if waypoints else ac
            start, end = (self.boundary(a, first), self.boundary(b, last))
            kind = rel.get('kind', 'arrow')
            curved = kind == 'recycle' and (not waypoints)
            if rel['from'] == rel['to']:
                start, end = ((a[0] + a[2], ac[1]), (ac[0], a[1]))
                control = (a[0] + a[2] + 35, a[1] - 35)
                curved = True
            elif curved:
                dx, dy = (end[0] - start[0], end[1] - start[1])
                dist = math.hypot(dx, dy) or 1
                control = ((start[0] + end[0]) / 2 - dy / dist * max(30, dist * 0.25), (start[1] + end[1]) / 2 + dx / dist * max(30, dist * 0.25))
            points = [start] + waypoints + [end]
            if curved:
                d = f'M {fnum(start[0])} {fnum(start[1])} Q {fnum(control[0])} {fnum(control[1])} {fnum(end[0])} {fnum(end[1])}'
                point = (0.25 * start[0] + 0.5 * control[0] + 0.25 * end[0], 0.25 * start[1] + 0.5 * control[1] + 0.25 * end[1])
                vx, vy = (end[0] - control[0], end[1] - control[1])
                vl = math.hypot(vx, vy) or 1
                tangent = (vx / vl, vy / vl)
            else:
                d = 'M ' + ' L '.join((f'{fnum(x)} {fnum(y)}' for x, y in points))
                point, tangent = self.midpoint(points)
            color = rel.get('color', '#009E73' if kind == 'recycle' else '#455A64')
            width = float(rel.get('width', 2))
            rid = safe_id('relation', rel['id'])
            markers = ''
            if kind in ('arrow', 'dashed', 'bidirectional', 'recycle'):
                mid = self.marker(rid, color)
                markers += f' marker-end="url(#{xml(mid)})"'
                if kind == 'bidirectional':
                    markers += f' marker-start="url(#{xml(mid)})"'
            dash = ' stroke-dasharray="7 5"' if kind == 'dashed' else ''
            out = [f'<g id="{xml(rid)}" data-relation-id="{xml(rel["id"])}" data-kind="{xml(kind)}"{source_attr(rel)}>', f'<title>{xml(rel.get("label", rel["id"]))}</title>', f'<path d="{d}" fill="none" stroke="{xml(color)}" stroke-width="{fnum(width)}" stroke-linecap="round" stroke-linejoin="round"{dash}{markers}/>']
            if kind == 'inhibition':
                size = 7 + width
                dx, dy = (end[0] - points[-2][0], end[1] - points[-2][1])
                length = math.hypot(dx, dy) or 1
                nx, ny = (-dy / length, dx / length)
                out.append(f'<line data-part="inhibition-T" x1="{fnum(end[0] - nx * size)}" y1="{fnum(end[1] - ny * size)}" x2="{fnum(end[0] + nx * size)}" y2="{fnum(end[1] + ny * size)}" stroke="{xml(color)}" stroke-width="{fnum(width)}"/>')
            out.append(self.relation_label(rel, rid, point, tangent, i))
            out.append('</g>')
            self.layers['relations'].append(''.join(out))
            self.known_rect[rel['id']] = (point[0] - 2, point[1] - 2, 4, 4)

    def chart_legend(self, chart, series, x, y, w):
        items = [(s.get('name', ''), s.get('color', PALETTE[i % len(PALETTE)])) for i, s in enumerate(series) if s.get('name', '')]
        if not items:
            return ('', 0)
        rows, row, used = ([], [], 0.0)
        widths = [min(170, max(42, text_width(name, 9) + 24)) for name, _ in items]
        for item, iw in zip(items, widths):
            if row and used + iw > w:
                rows.append(row)
                row, used = ([], 0.0)
            row.append((item, iw))
            used += iw
        if row:
            rows.append(row)
        out, cy = ([], y)
        for ri, row in enumerate(rows):
            cx = x
            for ci, ((name, color), iw) in enumerate(row):
                out.append(f'<rect x="{fnum(cx)}" y="{fnum(cy + 2)}" width="10" height="8" rx="1" fill="{xml(color)}"/>')
                out.append(self.text('chart-series-label', f'{chart["id"]}:series:{ri}:{ci}', name, cx + 14, cy, iw - 14, 13, 9, MIN_FONT['chart'], 'left', '#37474F'))
                cx += iw
            cy += 15
        return (''.join(out), len(rows) * 15)

    def draw_chart(self, chart):
        x, y, w, h = rect_float(chart['rect'])
        cid = chart['id']
        self.known_rect[cid] = (x, y, w, h)
        series = chart['series']
        title = chart.get('title', '')
        title_h = 28 if title else 5
        legend_svg, legend_h = self.chart_legend(chart, series, x + 5, y + title_h, max(20, w - 10))
        left = min(52, w * 0.28)
        top = min(h * 0.55, title_h + legend_h + 14)
        bottom = min(h * 0.4, 38 + (18 if chart.get('x_label') else 0))
        px, py = (x + left, y + top)
        pw, ph = (max(5, w - left - 12), max(5, h - top - bottom))
        values = [v for s in series for v in s['values']]
        vf = [float(v) for v in values]
        lo, hi, y_ticks = chart_domain(vf)
        span = hi - lo or 1.0

        def sy(v):
            return py + ph - (float(v) - lo) / span * ph
        out = [f'<g id="{xml(safe_id("chart", cid))}" data-chart-id="{xml(cid)}" data-chart-type="{xml(chart["type"])}"{source_attr(chart)}>', f'<rect x="{fnum(x)}" y="{fnum(y)}" width="{fnum(w)}" height="{fnum(h)}" rx="7" fill="#FFFFFF" stroke="#CFD8DC" stroke-width="1"/>']
        if title:
            out.append(self.text('chart-title', cid, title, x + 5, y + 3, w - 10, title_h - 4, 14, MIN_FONT['chart'], 'center', '#263238', '700'))
        out.append(legend_svg)
        for i, value in enumerate(y_ticks):
            yy = sy(value)
            out.append(f'<line x1="{fnum(px)}" y1="{fnum(yy)}" x2="{fnum(px + pw)}" y2="{fnum(yy)}" stroke="{("#B0BEC5" if abs(value) < span * 1e-08 else "#E5EAED")}" stroke-width="{("1.3" if abs(value) < span * 1e-08 else ".7")}"/>')
            out.append(self.text('chart-y-tick', f'{cid}:ytick:{i}', nice_num(value), x + 2, yy - 7, left - 7, 14, 8.5, MIN_FONT['chart'], 'right', '#546E7A'))
        out.append(f'<line x1="{fnum(px)}" y1="{fnum(py)}" x2="{fnum(px)}" y2="{fnum(py + ph)}" stroke="#546E7A" stroke-width="1"/>')
        out.append(f'<line x1="{fnum(px)}" y1="{fnum(py + ph)}" x2="{fnum(px + pw)}" y2="{fnum(py + ph)}" stroke="#546E7A" stroke-width="1"/>')
        xs = chart['x']
        numeric_x = all((is_num(v) for v in xs))
        if numeric_x:
            xfv = [float(v) for v in xs]
            xlo, xhi = (min(xfv), max(xfv))
            if xlo == xhi:
                pad = max(0.5, abs(xlo) * 0.05)
                xlo, xhi = (xlo - pad, xhi + pad)

            def sx(v):
                return px + (float(v) - xlo) / (xhi - xlo) * pw
        if chart['type'] == 'bar':
            group = pw / len(xs)
            barw = group * 0.78 / len(series)
            zero = sy(0)
            for j, s in enumerate(series):
                color = s.get('color', PALETTE[j % len(PALETTE)])
                for i, value in enumerate(s['values']):
                    bx = px + i * group + group * 0.11 + j * barw
                    yy = sy(value)
                    by, bh = (min(yy, zero), abs(yy - zero))
                    out.append(f'<rect id="{xml(safe_id("bar", f"{cid}:{j}:{i}"))}" x="{fnum(bx)}" y="{fnum(by)}" width="{fnum(max(0.2, barw - 1))}" height="{fnum(bh)}" fill="{xml(color)}" data-series="{xml(s.get("name", str(j)))}" data-category="{xml(xs[i])}" data-value="{xml(data_num(value))}"/>')
                    if chart.get('show_values'):
                        ly = yy - 14 if float(value) >= 0 else yy + 1
                        out.append(self.text('chart-value', f'{cid}:value:{j}:{i}', data_num(value), bx + barw / 2 - group * 0.45, ly, group * 0.9, 13, 8, 5, 'center', '#37474F', '400', 'top'))
            for i, value in enumerate(xs):
                out.append(self.text('chart-x-category', f'{cid}:xcat:{i}', str(value), px + i * group + 1, py + ph + 3, group - 2, 28, 9, MIN_FONT['chart'], 'center', '#455A64', '400', 'top'))
        else:
            if numeric_x:
                for i in range(5):
                    value = xlo + (xhi - xlo) * i / 4
                    xx = sx(value)
                    out.append(f'<line x1="{fnum(xx)}" y1="{fnum(py + ph)}" x2="{fnum(xx)}" y2="{fnum(py + ph + 3)}" stroke="#546E7A"/>')
                    out.append(self.text('chart-x-tick', f'{cid}:xtick:{i}', nice_num(value), xx - pw / 10, py + ph + 3, pw / 5, 18, 8.5, MIN_FONT['chart'], 'center', '#546E7A', '400', 'top'))
            else:
                for i, value in enumerate(xs):
                    xx = px + (i + 0.5) * pw / len(xs)
                    out.append(self.text('chart-x-category', f'{cid}:xcat:{i}', str(value), xx - pw / len(xs) / 2, py + ph + 3, pw / len(xs), 25, 9, MIN_FONT['chart'], 'center', '#455A64', '400', 'top'))
            for j, s in enumerate(series):
                color = s.get('color', PALETTE[j % len(PALETTE)])
                points = [(sx(xv) if numeric_x else px + (i + 0.5) * pw / len(xs), sy(v)) for i, (xv, v) in enumerate(zip(xs, s['values']))]
                if chart['type'] == 'line':
                    d = 'M ' + ' L '.join((f'{fnum(a)} {fnum(b)}' for a, b in points))
                    out.append(f'<path d="{d}" fill="none" stroke="{xml(color)}" stroke-width="2" stroke-linejoin="round"/>')
                radius = 2.8 if chart['type'] == 'line' else 4.2
                for i, ((xx, yy), value) in enumerate(zip(points, s['values'])):
                    out.append(f'<circle id="{xml(safe_id("point", f"{cid}:{j}:{i}"))}" cx="{fnum(xx)}" cy="{fnum(yy)}" r="{fnum(radius)}" fill="{xml(color)}" stroke="#FFFFFF" stroke-width=".6" data-series="{xml(s.get("name", str(j)))}" data-x="{xml(xs[i])}" data-value="{xml(data_num(value))}"/>')
                    if chart.get('show_values'):
                        out.append(self.text('chart-value', f'{cid}:value:{j}:{i}', data_num(value), xx - 35, yy - 16, 70, 13, 8, 5, 'center', '#37474F', '400', 'top'))
        if chart.get('x_label'):
            out.append(self.text('chart-x-label', cid + ':xlabel', chart['x_label'], px, py + ph + 30, pw, 17, 10, MIN_FONT['chart'], 'center', '#37474F', '600'))
        if chart.get('y_label'):
            label = self.text('chart-y-label', cid + ':ylabel', chart['y_label'], -ph / 2, -8, ph, 16, 10, MIN_FONT['chart'], 'center', '#37474F', '600')
            out.append(f'<g transform="translate({fnum(x + 13)} {fnum(py + ph / 2)}) rotate(-90)">{label}</g>')
        if chart.get('unit'):
            out.append(self.text('chart-unit', cid + ':unit', chart['unit'], px, max(y, py - 14), pw, 12, 9, MIN_FONT['chart'], 'left', '#607D8B', '400'))
        out.append('</g>')
        self.layers['charts'].append(''.join(out))

    def draw_texts(self):
        texts = self.plan.get('texts', [])
        if self.meta.get('title') and (not any((t.get('role') == 'title' for t in texts))):
            self.layers['labels'].append(self.text('title', 'meta-title', self.meta['title'], 16, 10, self.w - 32, 48, 28, 12, 'center', '#16324F', '700', 'top', 'data-role="title"'))
        defaults = {'title': (28, '#16324F', '700'), 'takeaway': (20, '#004D40', '700'), 'caption': (11, '#546E7A', '400'), 'label': (14, '#263238', '400'), 'unit': (11, '#607D8B', '400')}
        for t in texts:
            x, y = (float(v) for v in t['xy'])
            role = t.get('role', 'label')
            size, color, weight = defaults[role]
            size = t.get('font_size', size)
            align = t.get('align', 'left')
            if 'width' in t:
                width = float(t['width'])
            elif align == 'left':
                width = self.w - x - 16
            elif align == 'right':
                width = x - 16
            else:
                width = max(20, 2 * min(x, self.w - x) - 16)
            left = x - width / 2 if align == 'center' else x - width if align == 'right' else x
            height = float(t.get('height', max(12, self.h - y - 8)))
            if height <= 0:
                raise PlanError(f'text {t["id"]}: height must be positive')
            self.layers['labels'].append(self.text(role, t['id'], t.get('content', ''), left, y, width, height, size, MIN_FONT['text'], align, t.get('color', color), weight, 'top', f'data-role="{xml(role)}"' + source_attr(t)))
            est_h = min(height, len(wrap_text(t.get('content', ''), width, float(size))) * float(size) * 1.22)
            self.known_rect[t['id']] = (left, y, width, est_h)

    def draw_legend(self):
        entries = self.plan.get('legend', [])
        if not entries:
            return
        widths = [max(82, text_width(e.get('label', ''), 10) + 42) for e in entries]
        rows, row, used = ([], [], 0.0)
        for e, ew in zip(entries, widths):
            if row and used + ew > self.w - 24:
                rows.append(row)
                row, used = ([], 0.0)
            row.append((e, ew))
            used += ew
        if row:
            rows.append(row)
        y = self.h - len(rows) * 24 - 6
        for ri, row in enumerate(rows):
            total = sum((v for _, v in row))
            x = max(12, (self.w - total) / 2)
            for ci, (e, ew) in enumerate(row):
                color = e.get('color', '#455A64')
                kind = e.get('kind', 'swatch')
                if kind == 'swatch':
                    sample = f'<rect x="{fnum(x)}" y="{fnum(y + 5)}" width="24" height="12" rx="2" fill="{xml(color)}"/>'
                else:
                    dash = ' stroke-dasharray="5 3"' if kind == 'dashed' else ''
                    marker = ''
                    if kind == 'arrow':
                        mid = self.marker(f'legend-{ri}-{ci}', color)
                        marker = f' marker-end="url(#{xml(mid)})"'
                    sample = f'<line x1="{fnum(x)}" y1="{fnum(y + 11)}" x2="{fnum(x + 26)}" y2="{fnum(y + 11)}" stroke="{xml(color)}" stroke-width="2"{dash}{marker}/>'
                    if kind == 'inhibition':
                        sample += f'<line x1="{fnum(x + 26)}" y1="{fnum(y + 4)}" x2="{fnum(x + 26)}" y2="{fnum(y + 18)}" stroke="{xml(color)}" stroke-width="2"/>'
                self.layers['legend'].append(f'<g id="legend-item-{ri}-{ci}">{sample}' + self.text('legend-label', f'legend:{ri}:{ci}', e.get('label', ''), x + 32, y, ew - 32, 22, 10, MIN_FONT['legend'], 'left') + '</g>')
                x += ew
            y += 24

    def draw_annotations(self):
        for i, u in enumerate(self.plan.get('uncertainty', [])):
            target = u.get('element', '')
            if target not in self.known_rect:
                self.warnings.append(f'uncertainty {i}: unknown target {target!r}; retained in report only')
                continue
            x, y, w, _ = self.known_rect[target]
            cx, cy = (x + w - 3, y + 3)
            issue = str(u.get('issue', ''))
            disposition = str(u.get('disposition', ''))
            self.layers['annotations'].append(f'<g id="uncertainty-{i}" data-element="{xml(target)}" data-issue="{xml(issue)}" data-disposition="{xml(disposition)}"><title>{xml(issue + (" — " + disposition if disposition else ""))}</title><circle cx="{fnum(cx)}" cy="{fnum(cy)}" r="9" fill="#E69F00" stroke="#FFFFFF" stroke-width="1"/>' + self.text('uncertainty-badge', f'uncertainty:{i}', '?', cx - 7, cy - 7, 14, 14, 11, 8, 'center', '#000000', '700') + '</g>')

    def render(self):
        self.layers['background'].append(f'<rect id="background-white" x="0" y="0" width="{fnum(self.w)}" height="{fnum(self.h)}" fill="#FFFFFF"/>')
        self.draw_panels()
        self.draw_entities()
        self.draw_relations()
        for chart in self.plan.get('charts', []):
            self.draw_chart(chart)
        self.draw_texts()
        self.draw_legend()
        self.draw_annotations()
        body = []
        for name in LAYERS:
            body.append(f'<g id="layer-{name}" inkscape:groupmode="layer" inkscape:label="{name}" data-layer="{name}">')
            body.extend(self.layers[name])
            body.append('</g>')
        narrative = self.plan.get('narrative', '')
        if not isinstance(narrative, str):
            narrative = json.dumps(narrative, ensure_ascii=False, sort_keys=True, default=str)
        svg = [f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" xmlns:ga="urn:graphical-abstract:render" version="1.1" id="graphical-abstract" width="{fnum(self.mm_w)}mm" height="{fnum(self.mm_h)}mm" viewBox="0 0 {fnum(self.w)} {fnum(self.h)}" font-family="{xml(self.font_stack)}" shape-rendering="geometricPrecision">', f'<title id="svg-title">{xml(self.meta["title"])}</title>', f'<desc id="svg-description">{xml(self.meta.get("kind", ""))} {xml(self.meta.get("operation", ""))}</desc>', f'<metadata id="plan-metadata"><ga:plan sha256="{self.plan_sha}" case-id="{xml(self.meta["case_id"])}" source-version="{xml(self.meta.get("version", ""))}"/><ga:narrative>{xml(narrative)}</ga:narrative></metadata>', '<defs id="relation-markers">' + ''.join(self.defs) + '</defs>']
        svg.extend(body)
        svg.append('</svg>\n')
        return '\n'.join(svg).encode('utf-8')

def discover_font(requested):
    """Return (stack, report, warnings); never claims to embed a font."""
    errors, warnings = ([], [])
    discovered = None
    if not requested:
        preferred = ('Noto Sans CJK SC', 'Noto Sans CJK JP', 'Source Han Sans SC', 'Source Han Sans CN', 'WenQuanYi Micro Hei', 'Microsoft YaHei', 'PingFang SC', 'SimHei', 'Arial Unicode MS')
        if shutil.which('fc-list'):
            try:
                cp = subprocess.run(['fc-list', ':lang=zh', 'family'], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=8, check=False)
                if cp.returncode == 0:
                    names = sorted({part.strip() for line in cp.stdout.splitlines() for part in line.split(',') if part.strip()})
                    discovered = next((p for p in preferred if any((p == n for n in names))), None)
                    if not discovered:
                        discovered = next((n for n in names if 'sans' in n.lower() or 'hei' in n.lower()), None)
                else:
                    errors.append('fc-list: ' + cp.stderr.strip()[:500])
            except (OSError, subprocess.SubprocessError) as e:
                errors.append('fc-list: ' + str(e)[:500])
        if not discovered:
            try:
                from matplotlib import font_manager
                names = sorted({f.name for f in font_manager.fontManager.ttflist})
                discovered = next((p for p in preferred if p in names), None)
            except Exception as e:
                errors.append('matplotlib font discovery: ' + str(e)[:500])
        if not discovered:
            warnings.append('No installed sans CJK family was discovered; SVG uses fallback families and CJK appearance depends on the viewer.')
    selected = requested or discovered or 'Noto Sans CJK SC'
    fallbacks = [selected, 'Noto Sans CJK SC', 'Source Han Sans SC', 'WenQuanYi Micro Hei', 'Microsoft YaHei', 'PingFang SC', 'Arial', 'Helvetica', 'sans-serif']
    stack = ', '.join(('"' + x.replace('"', '') + '"' if ' ' in x else x for x in dict.fromkeys(fallbacks)))
    report = {'requested': requested, 'discovered': discovered, 'selected': selected, 'family_stack': stack, 'embedded': False, 'discovery_errors': errors}
    return (stack, report, warnings)

def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()

def png_dimensions(path):
    with open(path, 'rb') as f:
        header = f.read(24)
    if len(header) != 24 or header[:8] != b'\x89PNG\r\n\x1a\n' or header[12:16] != b'IHDR':
        raise ValueError('not a valid PNG signature/IHDR')
    width, height = (int.from_bytes(header[16:20], 'big'), int.from_bytes(header[20:24], 'big'))
    if width < 1 or height < 1:
        raise ValueError('PNG has invalid zero dimensions')
    return (width, height)

def pdf_signature(path):
    with open(path, 'rb') as f:
        if f.read(5) != b'%PDF-':
            raise ValueError('output lacks a PDF signature')

class Exporter:

    def __init__(self, svg, out_dir, basename, dpi, expected_mm):
        self.svg, self.out_dir = (Path(svg), Path(out_dir))
        self.basename, self.dpi, self.expected_mm = (basename, dpi, expected_mm)
        self.commands = []
        self.errors = {'png': [], 'pdf': []}

    def clean(self, value):
        s = str(value)
        replacements = [(str(self.svg), '<svg>'), (str(self.out_dir), '<out-dir>'), (tempfile.gettempdir(), '<tmp>')]
        for old, new in replacements:
            if old:
                s = s.replace(old, new)
        return s[:3000]

    def display_command(self, cmd):
        result = []
        for i, arg in enumerate(cmd):
            arg = str(arg)
            if i == 0:
                result.append(os.path.basename(arg))
            elif arg == str(self.svg):
                result.append('<svg>')
            elif arg == str(self.out_dir):
                result.append('<out-dir>')
            elif self.out_dir in Path(arg).parents if not arg.startswith('-') else False:
                result.append('<out-dir>/' + os.path.basename(arg))
            elif arg.startswith('-env:UserInstallation='):
                result.append('-env:UserInstallation=<profile>')
            else:
                result.append(self.clean(arg))
        return result

    def record(self, backend, purpose, command, ok, error='', invoked=True):
        entry = {'backend': backend, 'purpose': purpose, 'command': command, 'invoked': invoked, 'ok': bool(ok)}
        if error:
            entry['error'] = self.clean(error)
        self.commands.append(entry)
        if not ok:
            kind = 'png' if 'png' in purpose else 'pdf' if 'pdf' in purpose else None
            if kind:
                self.errors[kind].append(f'{backend}: {self.clean(error)}')

    def unavailable(self, backend, purpose, cmd, error):
        self.record(backend, purpose, cmd, False, error, False)
        return False

    def tool(self, name, purpose, cmd, validator=None):
        if shutil.which(name):
            return self.run(name, purpose, cmd, validator)
        return self.unavailable(name, purpose, self.display_command(cmd), 'executable not found')

    def run(self, backend, purpose, cmd, validator=None, timeout=60, env=None):
        display = self.display_command(cmd)
        try:
            cp = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout, check=False, env=env)
            if cp.returncode != 0:
                raise RuntimeError(f'exit {cp.returncode}: {(cp.stderr or cp.stdout).strip()}')
            if validator:
                validator()
            self.record(backend, purpose, display, True)
            return True
        except (OSError, subprocess.SubprocessError, RuntimeError, ValueError) as e:
            self.record(backend, purpose, display, False, e)
            return False

    def cairo(self, kind, dest):
        purpose = kind + '-cairo'
        cmd = ['python3', 'cairosvg.svg2' + kind, '<svg>', '<' + kind + '>']
        try:
            import cairosvg
        except Exception as e:
            return self.unavailable('cairosvg', purpose, cmd, f'{type(e).__name__}: {e}')
        try:
            if kind == 'png':
                cairosvg.svg2png(url=str(self.svg), write_to=str(dest), dpi=self.dpi)
                png_dimensions(dest)
            else:
                cairosvg.svg2pdf(url=str(self.svg), write_to=str(dest), dpi=self.dpi)
                pdf_signature(dest)
            self.record('cairosvg', purpose, cmd, True)
            return True
        except Exception as e:
            self.record('cairosvg', purpose, cmd, False, f'{type(e).__name__}: {e}')
            return False

    def direct_pdf(self, dest):
        dest = Path(dest)
        dest.unlink(missing_ok=True)
        if self.cairo('pdf', dest):
            return True
        dest.unlink(missing_ok=True)
        cmd = ['rsvg-convert', '-f', 'pdf', '-o', str(dest), str(self.svg)]
        if self.tool('rsvg-convert', 'pdf-rsvg', cmd, lambda: pdf_signature(dest)):
            return True
        dest.unlink(missing_ok=True)
        cmd = ['inkscape', str(self.svg), '--export-type=pdf', '--export-filename=' + str(dest)]
        if self.tool('inkscape', 'pdf-inkscape', cmd, lambda: pdf_signature(dest)):
            return True
        dest.unlink(missing_ok=True)
        cmd = ['libreoffice', '--headless', '--convert-to', 'pdf', '--outdir', '<out-dir>', str(self.svg)]
        if not shutil.which('libreoffice'):
            return self.unavailable('libreoffice', 'pdf-libreoffice', self.display_command(cmd), 'executable not found')
        with tempfile.TemporaryDirectory(prefix='.ga-lo-', dir=self.out_dir) as td:
            env = os.environ.copy()
            env['HOME'] = td
            cmd[5] = td
            generated = Path(td) / (self.basename + '.pdf')

            def finish():
                if not generated.exists():
                    raise RuntimeError('LibreOffice returned success but produced no PDF')
                pdf_signature(generated)
                os.replace(generated, dest)
            if self.run('libreoffice', 'pdf-libreoffice', cmd, finish, 90, env):
                return True
        return False

    def direct_png(self, dest):
        dest = Path(dest)
        dest.unlink(missing_ok=True)
        if self.cairo('png', dest):
            return True
        dest.unlink(missing_ok=True)
        cmd = ['rsvg-convert', '-f', 'png', '--dpi-x', str(self.dpi), '--dpi-y', str(self.dpi), '-o', str(dest), str(self.svg)]
        if self.tool('rsvg-convert', 'png-rsvg', cmd, lambda: png_dimensions(dest)):
            return True
        dest.unlink(missing_ok=True)
        cmd = ['inkscape', str(self.svg), '--export-type=png', '--export-dpi=' + str(self.dpi), '--export-filename=' + str(dest)]
        if self.tool('inkscape', 'png-inkscape', cmd, lambda: png_dimensions(dest)):
            return True
        return False

    def png_fallbacks(self, dest, existing_pdf=None):
        dest = Path(dest)

        def from_pdf(pdf):
            dest.unlink(missing_ok=True)
            cmd = ['pdftoppm', '-png', '-r', str(self.dpi), '-singlefile', str(pdf), str(dest)[:-4]]
            return self.run('pdftoppm', 'png-pdftoppm', cmd, lambda: png_dimensions(dest))
        if shutil.which('pdftoppm'):
            if existing_pdf and from_pdf(existing_pdf):
                return True
            if not existing_pdf:
                with tempfile.TemporaryDirectory(prefix='.ga-pdf-for-png-', dir=self.out_dir) as td:
                    temp_pdf = Path(td) / (self.basename + '.pdf')
                    if self.direct_pdf(temp_pdf) and from_pdf(temp_pdf):
                        return True
        else:
            cmd = ['pdftoppm', '-png', '-r', str(self.dpi), '-singlefile', '<pdf>', '<png-prefix>']
            self.unavailable('pdftoppm', 'png-pdftoppm', cmd, 'executable not found')
        dest.unlink(missing_ok=True)
        cmd = ['convert', '-density', str(self.dpi), str(self.svg), '-background', 'white', '-alpha', 'remove', '-alpha', 'off', str(dest)]
        if self.tool('convert', 'png-imagemagick', cmd, lambda: png_dimensions(dest)):
            return True
        return False

    def pdf_details(self, path):
        details = {'page_count': None, 'page_size_pts': None, 'expected_page_size_pts': [self.expected_mm[0] / 25.4 * 72, self.expected_mm[1] / 25.4 * 72], 'page_size_matches': None}
        if shutil.which('pdfinfo'):
            cmd = ['pdfinfo', str(path)]
            try:
                cp = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=20, check=False)
                if cp.returncode == 0:
                    self.record('pdfinfo', 'inspect-pdf', self.display_command(cmd), True)
                    m = re.search('^Pages:\\s+(\\d+)', cp.stdout, re.M)
                    if m:
                        details['page_count'] = int(m.group(1))
                    m = re.search('^Page size:\\s+([0-9.]+)\\s+x\\s+([0-9.]+)\\s+pts', cp.stdout, re.M)
                    if m:
                        size = [float(m.group(1)), float(m.group(2))]
                        details['page_size_pts'] = size
                        details['page_size_matches'] = all((abs(a - b) <= max(1.5, b * 0.015) for a, b in zip(size, details['expected_page_size_pts'])))
                else:
                    self.record('pdfinfo', 'inspect-pdf', self.display_command(cmd), False, f'exit {cp.returncode}: {cp.stderr.strip()}')
            except (OSError, subprocess.SubprocessError) as e:
                self.record('pdfinfo', 'inspect-pdf', self.display_command(cmd), False, e)
        if details['page_count'] is None:
            try:
                data = Path(path).read_bytes()
                count = len(re.findall(b'/Type\\s*/Page(?!s)\\b', data))
                details['page_count'] = count or None
            except OSError:
                pass
        return details

def export_files(renderer, svg_bytes, out_dir, basename, dpi, only):
    svg_path = out_dir / (basename + '.svg')
    svg_path.write_bytes(svg_bytes)
    svg_hash = hashlib.sha256(svg_bytes).hexdigest()
    exports = {'svg': {'status': 'written', 'path': str(svg_path.resolve()), 'bytes': len(svg_bytes), 'sha256': svg_hash, 'backend': 'stdlib'}}
    if only == {'svg'}:
        return (exports, [], [], False)
    ex = Exporter(svg_path, out_dir, basename, dpi, (renderer.mm_w, renderer.mm_h))
    warnings = []
    pdf_ok = False
    pdf_path = out_dir / (basename + '.pdf')
    if 'pdf' in only:
        pdf_ok = ex.direct_pdf(pdf_path)
        if pdf_ok:
            entry = {'status': 'written', 'path': str(pdf_path.resolve()), 'bytes': pdf_path.stat().st_size, 'sha256': sha256(pdf_path), 'backend': next((c['backend'] for c in reversed(ex.commands) if c['purpose'].startswith('pdf-') and c['ok']), 'unknown'), 'source_svg_sha256': svg_hash}
            entry.update(ex.pdf_details(pdf_path))
            exports['pdf'] = entry
            if entry.get('page_size_matches') is False:
                warnings.append('PDF page size differs from the SVG physical canvas by more than tolerance; inspect exporter output.')
        else:
            exports['pdf'] = {'status': 'missing', 'path': str(pdf_path.resolve()), 'error': ' | '.join(ex.errors['pdf']) or 'no PDF backend succeeded', 'source_svg_sha256': svg_hash}
            warnings.append('PDF export missing; the SVG was retained. See exports.pdf.error and backend_commands.')
    if 'png' in only:
        png_path = out_dir / (basename + '.png')
        ok = ex.direct_png(png_path)
        if not ok:
            ok = ex.png_fallbacks(png_path, pdf_path if pdf_ok else None)
        if ok:
            width, height = png_dimensions(png_path)
            exports['png'] = {'status': 'written', 'path': str(png_path.resolve()), 'bytes': png_path.stat().st_size, 'sha256': sha256(png_path), 'backend': next((c['backend'] for c in reversed(ex.commands) if c['purpose'].startswith('png-') and c['ok']), 'unknown'), 'dimensions_px': [width, height], 'dpi_requested': dpi, 'source_svg_sha256': svg_hash}
        else:
            exports['png'] = {'status': 'missing', 'path': str(png_path.resolve()), 'error': ' | '.join(ex.errors['png']) or 'no PNG backend succeeded', 'source_svg_sha256': svg_hash}
            warnings.append('PNG export missing; the SVG was retained. See exports.png.error and backend_commands.')
    partial = any((v.get('status') == 'missing' for v in exports.values()))
    return (exports, ex.commands, warnings, partial)

def parse_only(value):
    if not value:
        return {'svg', 'png', 'pdf'}
    items = value.split(',')
    if any((v not in {'svg', 'png', 'pdf'} for v in items)) or not items:
        raise argparse.ArgumentTypeError('--only accepts comma-separated svg,png,pdf')
    return set(items)

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan')
    parser.add_argument('--out-dir', required=True)
    parser.add_argument('--basename', default='graphical_abstract')
    parser.add_argument('--dpi', type=int, default=300)
    parser.add_argument('--only', type=parse_only, default={'svg', 'png', 'pdf'})
    parser.add_argument('--font')
    args = parser.parse_args(argv)
    try:
        if not re.fullmatch('[A-Za-z0-9._-]+', args.basename) or args.basename in {'.', '..'}:
            raise PlanError('--basename must contain only letters, digits, dot, underscore, or hyphen')
        if not 1 <= args.dpi <= 2400:
            raise PlanError('--dpi must be between 1 and 2400')
        plan, plan_sha = load_plan(args.plan)
        out_dir = Path(args.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        if not out_dir.is_dir():
            raise PlanError('--out-dir is not a directory')
        font_stack, font_report, font_warnings = discover_font(args.font)
        renderer = Renderer(plan, plan_sha, font_stack)
        svg_bytes = renderer.render()
        root = ET.fromstring(svg_bytes)
        svg_ids = [e.get('id') for e in root.iter() if e.get('id')]
        if len(svg_ids) != len(set(svg_ids)):
            raise PlanError('internal error: duplicate SVG IDs')
        editable_count = sum((1 for e in root.iter() if e.tag.endswith('text')))
        raster_count = sum((1 for e in root.iter() if e.tag.endswith('image')))
        if root.get('viewBox') != f'0 0 {fnum(renderer.w)} {fnum(renderer.h)}':
            raise PlanError('internal error: SVG viewBox mismatch')
        exports, commands, export_warnings, partial = export_files(renderer, svg_bytes, out_dir, args.basename, args.dpi, args.only)
        report = {'status': 'partial' if partial else 'success', 'plan_sha256': plan_sha, 'case_id': plan['meta']['case_id'], 'source_version': str(plan['meta'].get('version', '')), 'canvas': {'px': [renderer.w, renderer.h], 'mm': [renderer.mm_w, renderer.mm_h], 'default_scale_px_per_mm': 6.6667, 'viewBox': root.get('viewBox')}, 'dpi': args.dpi, 'requested_exports': sorted(args.only), 'font': font_report, 'layers': list(LAYERS), 'counts': {name: len(plan.get(name, [])) for name in ('panels', 'entities', 'relations', 'texts', 'charts', 'legend', 'uncertainty')}, 'editable_text_count': editable_count, 'embedded_raster_count': raster_count, 'overflow': renderer.overflows, 'exports': exports, 'backend_commands': commands, 'warnings': font_warnings + renderer.warnings + export_warnings, 'limits': {'text_measurement': 'Deterministic character-width estimates, not font raster metrics; unresolved overflow is marked.', 'minimum_font_px': MIN_FONT, 'relation_label_collision_avoidance': 'Greedy offsets; some overlaps may remain in dense plans.', 'conversion_timeout_seconds': {'standard': 60, 'libreoffice': 90, 'pdfinfo': 20}, 'font_embedding': 'Not performed; SVG text depends on installed/fallback fonts.', 'numeric_data': 'Original JSON numbers are retained in data-value attributes; Decimal preserves decimal literals.'}}
        report_path = out_dir / 'render_report.json'
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
        print(f'SVG: {exports["svg"]["path"]}')
        print(f'Report: {report_path}')
        for kind in ('png', 'pdf'):
            if kind in exports:
                print(f'{kind.upper()}: {exports[kind]["status"]}')
        return 0
    except (PlanError, OSError, ET.ParseError) as e:
        print(f'render.py: error: {e}', file=sys.stderr)
        return 2
if __name__ == '__main__':
    sys.exit(main())
