#!/usr/bin/env python3
"""Validate graphical abstract. Exit 0/1/2 = PASS/FAIL/ERROR."""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
import zlib
from decimal import Decimal, InvalidOperation
from pathlib import Path
LAYERS = ("background", "panels", "entities", "relations", "charts", "labels", "legend", "annotations")
COLLECTIONS = ("panels", "entities", "relations", "texts", "charts")
STAGES = {"question", "method", "results", "conclusion", "other"}
RELATION_KINDS = {"arrow", "inhibition", "bidirectional", "dashed", "binding", "recycle"}
SHAPES = {"rect", "roundrect", "ellipse", "circle", "diamond", "hexagon", "cylinder", "cell", "particle", "document"}
CHECK_ORDER = ("plan", "evidence", "chart_data", "outputs", "determinism", "pptx", "edit_report", "uncertainty")
HEX256 = re.compile(r"[0-9a-fA-F]{64}\Z")
class InputError(ValueError):
	pass
def short(value, limit=180):
	text = repr(value)
	return text if len(text) <= limit else text[:limit - 3] + "..."
def is_num(value):
	if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
		return False
	try:
		return math.isfinite(value) if isinstance(value, float) else Decimal(value).is_finite()
	except (ValueError, InvalidOperation, OverflowError):
		return False
def dec(value):
	if not is_num(value):
		return None
	try:
		result = Decimal(str(value))
		return result if result.is_finite() else None
	except (InvalidOperation, ValueError, OverflowError):
		return None
def sha256_file(path):
	digest = hashlib.sha256()
	with Path(path).open("rb") as handle:
		for block in iter(lambda: handle.read(1024 * 1024), b""):
			digest.update(block)
	return digest.hexdigest()
def load_plan(path):
	pp = Path(path)
	try:
		raw = pp.read_bytes()
	except OSError as exc:
		raise InputError(f"cannot read plan {path!r}: {exc}") from None
	try:
		plan = json.loads(raw.decode("utf-8-sig"), parse_float=Decimal,
						parse_constant=lambda value: float(value))
	except (UnicodeError, json.JSONDecodeError, ValueError) as exc:
		raise InputError(f"invalid plan JSON: {exc}") from None
	if not isinstance(plan, dict):
		raise InputError("plan root must be an object")
	return plan, hashlib.sha256(raw).hexdigest()
def candidate_paths(raw, bases):
	if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
		return []
	try:
		path = Path(raw).expanduser()
		candidates = [path] if path.is_absolute() else [Path(base) / path for base in bases]
		answer = []
		for candidate in candidates:
			resolved = candidate.resolve(strict=False)
			if resolved not in answer:
				answer.append(resolved)
		return answer
	except (OSError, RuntimeError, ValueError):
		return []
def existing_file(raw, bases):
	candidates = candidate_paths(raw, bases)
	for candidate in candidates:
		try:
			if candidate.is_file():
				return candidate
		except OSError:
			pass
	return None
def locator_present(source):
	for key in ("page", "section", "figure", "record"):
		value = source.get(key)
		if isinstance(value, str) and value.strip():
			return True
		if is_num(value):
			return True
	return False
def is_edit(plan):
	meta = plan.get("meta", {})
	operation = meta.get("operation", "") if isinstance(meta, dict) else ""
	return isinstance(operation, str) and "edit" in operation.strip().lower().replace("-", "_")
def scientific_elements(plan, include_decorative=False):
	result = []
	for collection in COLLECTIONS:
		items = plan.get(collection, [])
		if not isinstance(items, list):
			continue
		for item in items:
			if not isinstance(item, dict) or not isinstance(item.get("id"), str):
				continue
			if include_decorative or item.get("decorative") is not True:
				result.append((collection, item["id"], item))
	return result
class Results:
	def __init__(self):
		self.parts = {name: {"fails": [], "warns": [], "note": ""} for name in CHECK_ORDER}
		self.measured = {}
	@staticmethod
	def _append(items, message):
		if len(items) < 100:
			items.append(str(message))
		elif len(items) == 100:
			items.append("additional issues suppressed")
	def fail(self, check, message):
		self._append(self.parts[check]["fails"], message)
	def warn(self, check, message):
		self._append(self.parts[check]["warns"], message)
	def skip(self, check, message):
		self.parts[check]["status"] = "SKIP"
		self.parts[check]["note"] = str(message)
	def report(self, pp, plan_sha, plan, out_dir):
		checks, fails, warns = [], [], []
		status_counts = {"PASS": 0, "FAIL": 0, "WARN": 0, "SKIP": 0}
		for name in CHECK_ORDER:
			part = self.parts[name]
			if part["fails"]:
				status = "FAIL"
			elif part["warns"]:
				status = "WARN"
			else:
				status = part.get("status", "PASS")
			status_counts[status] += 1
			messages = part["fails"] or part["warns"]
			detail = "; ".join(messages[:5])
			if len(messages) > 5:
				detail += f"; ... {len(messages) - 5} more"
			if not detail:
				detail = part["note"] or ("not requested" if status == "SKIP" else "all checks passed")
			checks.append({"id": name, "status": status, "detail": detail})
			fails.extend(f"{name}: {item}" for item in part["fails"])
			warns.extend(f"{name}: {item}" for item in part["warns"])
		verdict = "FAIL" if fails else "PASS"
		counts = {"fails": len(fails), "warns": len(warns), "checks": len(checks),
				"passed": status_counts["PASS"], "failed_checks": status_counts["FAIL"],
				"warning_checks": status_counts["WARN"], "skipped": status_counts["SKIP"]}
		rep = self.measured.get("reproduction", {})
		meta = plan.get("meta", {})
		return {"verdict": verdict, "case_id": meta.get("case_id") if isinstance(meta, dict) else None,
				"plan": {"path": str(Path(pp).resolve()), "sha256": plan_sha},
				"out_dir": str(out_dir.resolve()), "summary":
				f"{verdict}: {len(fails)} failure(s), {len(warns)} warning(s); "
				f"{status_counts['FAIL']} failed check group(s).",
				"counts": counts, "checks": checks, "fails": fails, "warns": warns,
				"measured": self.measured,
				"reproduction_hash": rep.get("reproduced_svg_sha256")}
def check_plan(plan, r):
	F = lambda m: r.fail("plan", m)
	meta = plan.get("meta")
	if not isinstance(meta, dict):
		F("meta must be an object")
		meta = {}
	for key in ("case_id", "kind", "operation", "canvas_px", "title", "version"):
		if key not in meta or meta[key] is None or (isinstance(meta[key], str) and not meta[key].strip()):
			F(f"missing required meta.{key}")
	for key in ("case_id", "kind", "operation", "title"):
		if key in meta and (not isinstance(meta[key], str) or not meta[key].strip()):
			F(f"meta.{key} must be non-empty text")
	if "version" in meta and not (is_num(meta["version"]) or
								(isinstance(meta["version"], str) and meta["version"].strip())):
		F("meta.version must be text or a finite number")
	canvas = None
	cp = meta.get("canvas_px")
	if not isinstance(cp, list) or len(cp) != 2 or not all(is_num(v) for v in cp):
		F("meta.canvas_px must contain two finite numbers")
	else:
		canvas = [dec(v) for v in cp]
		if min(canvas) <= 0:
			F("meta.canvas_px dimensions must be positive")
			canvas = None
	for key in ("allow_overflow", "require_four_part"):
		if key in meta and not isinstance(meta[key], bool):
			F(f"meta.{key} must be boolean")
	colls = {}
	for name in (*COLLECTIONS, "legend", "uncertainty"):
		value = plan.get(name, [])
		if not isinstance(value, list):
			F(f"{name} must be an array")
			value = []
		colls[name] = value
	seen = {}
	for collection in COLLECTIONS:
		for index, item in enumerate(colls[collection]):
			if not isinstance(item, dict):
				F(f"{collection}[{index}] must be an object")
				continue
			ident = item.get("id")
			if not isinstance(ident, str) or not ident or ident != ident.strip() or len(ident) > 128 or \
					not re.fullmatch(r"[^\s\x00-\x1f\x7f]+", ident):
				F(f"{collection}[{index}] needs a stable non-empty ID without whitespace/control characters")
				continue
			if ident in seen:
				F(f"duplicate global ID {ident!r}: {seen[ident]} and {collection}")
			else:
				seen[ident] = collection
			if "source" in item and not isinstance(item["source"], dict):
				F(f"{collection} {ident}: source must be an object")
			if "uncertain" in item and not isinstance(item["uncertain"], bool):
				F(f"{collection} {ident}: uncertain must be boolean")
			if "decorative" in item and not isinstance(item["decorative"], bool):
				F(f"{collection} {ident}: decorative must be boolean")
	def rectangle(item, collection):
		ident = item.get("id", "?")
		rect = item.get("rect")
		if not isinstance(rect, list) or len(rect) != 4 or not all(is_num(v) for v in rect):
			F(f"{collection} {ident}: rect must be four finite numbers")
			return
		x, y, w, h = [dec(v) for v in rect]
		if w <= 0 or h <= 0:
			F(f"{collection} {ident}: rect width/height must be positive (negative dimensions are invalid)")
		if canvas and (x < 0 or y < 0 or w < 0 or h < 0 or x + w > canvas[0] or y + h > canvas[1]):
			F(f"{collection} {ident}: rect {short(rect)} is outside canvas {short(cp)}")
	panel_ids = {item.get("id") for item in colls["panels"]
				if isinstance(item, dict) and isinstance(item.get("id"), str)}
	for panel in colls["panels"]:
		if not isinstance(panel, dict):
			continue
		rectangle(panel, "panel")
		stage = panel.get("stage", "other")
		if not isinstance(stage, str) or stage not in STAGES:
			F(f"panel {panel.get('id')}: invalid stage {short(stage)}")
		if not isinstance(panel.get("title", ""), str):
			F(f"panel {panel.get('id')}: title must be text")
	entity_ids = set()
	for entity in colls["entities"]:
		if not isinstance(entity, dict):
			continue
		rectangle(entity, "entity")
		if isinstance(entity.get("id"), str):
			entity_ids.add(entity["id"])
		panel = entity.get("panel")
		if not isinstance(panel, str) or panel not in panel_ids:
			F(f"entity {entity.get('id')}: unknown panel {short(panel)}")
		shape = entity.get("shape", "rect")
		if not isinstance(shape, str) or shape not in SHAPES:
			F(f"entity {entity.get('id')}: unsupported shape {short(shape)}")
		if not isinstance(entity.get("label", ""), str):
			F(f"entity {entity.get('id')}: label must be text")
	for relation in colls["relations"]:
		if not isinstance(relation, dict):
			continue
		rid = relation.get("id")
		endpoints = (relation.get("from"), relation.get("to"))
		if any(not isinstance(value, str) or value not in entity_ids for value in endpoints):
			F(f"relation {rid}: from/to must reference existing entity IDs")
		kind = relation.get("kind", "arrow")
		if not isinstance(kind, str) or kind not in RELATION_KINDS:
			F(f"relation {rid}: invalid kind {short(kind)}")
		waypoints = relation.get("waypoints", [])
		if not isinstance(waypoints, list):
			F(f"relation {rid}: waypoints must be an array")
		else:
			for index, point in enumerate(waypoints):
				if not isinstance(point, list) or len(point) != 2 or not all(is_num(v) for v in point):
					F(f"relation {rid}: waypoint {index} must be two finite numbers")
				elif canvas and not (0 <= dec(point[0]) <= canvas[0] and 0 <= dec(point[1]) <= canvas[1]):
					F(f"relation {rid}: waypoint {index} is outside the canvas")
		if "width" in relation and (not is_num(relation["width"]) or dec(relation["width"]) <= 0):
			F(f"relation {rid}: width must be positive and finite")
	for text in colls["texts"]:
		if not isinstance(text, dict):
			continue
		tid = text.get("id")
		xy = text.get("xy")
		if not isinstance(xy, list) or len(xy) != 2 or not all(is_num(v) for v in xy):
			F(f"text {tid}: xy must be two finite numbers")
		elif canvas and not (0 <= dec(xy[0]) <= canvas[0] and 0 <= dec(xy[1]) <= canvas[1]):
			F(f"text {tid}: xy is outside the canvas")
		if not isinstance(text.get("content", ""), str):
			F(f"text {tid}: content must be text")
		role, align = text.get("role", "label"), text.get("align", "left")
		if not isinstance(role, str) or role not in {"title", "takeaway", "caption", "label", "unit"}:
			F(f"text {tid}: unsupported role")
		if not isinstance(align, str) or align not in {"left", "center", "right"}:
			F(f"text {tid}: unsupported alignment")
		for key in ("font_size", "width", "height"):
			if key in text and (not is_num(text[key]) or dec(text[key]) <= 0):
				F(f"text {tid}: {key} must be positive and finite")
		if canvas and "height" in text and is_num(text.get("height")) and dec(text["height"]) > 0 and \
				isinstance(xy, list) and len(xy) == 2 and is_num(xy[1]) and dec(xy[1]) + dec(text["height"]) > canvas[1]:
			F(f"text {tid}: explicit height extends below the canvas")
		if canvas and "width" in text and is_num(text.get("width")) and dec(text["width"]) > 0 and \
				isinstance(xy, list) and len(xy) == 2 and all(is_num(v) for v in xy):
			x, width = dec(xy[0]), dec(text["width"])
			align = text.get("align", "left")
			left = x - width / 2 if align == "center" else x - width if align == "right" else x
			if left < 0 or left + width > canvas[0]:
				F(f"text {tid}: aligned width extends outside the canvas")
	uncertainty = [u for u in colls["uncertainty"] if isinstance(u, dict)]
	for chart in colls["charts"]:
		if not isinstance(chart, dict):
			continue
		cid = chart.get("id")
		rectangle(chart, "chart")
		chart_type = chart.get("type")
		if not isinstance(chart_type, str) or chart_type not in {"bar", "line", "scatter"}:
			F(f"chart {cid}: type must be bar, line, or scatter")
		xs, series = chart.get("x"), chart.get("series")
		if not isinstance(xs, list) or not xs:
			F(f"chart {cid}: x must be a non-empty array")
			xs = []
		if not isinstance(series, list) or not series:
			F(f"chart {cid}: series must be a non-empty array")
			series = []
		for index, value in enumerate(xs):
			if not (is_num(value) or (isinstance(value, str) and value != "")):
				F(f"chart {cid}: unsupported x[{index}] value {short(value)}")
		if chart.get("type") == "scatter" and xs and not all(is_num(v) for v in xs):
			documented = any(isinstance(chart.get(key), str) and chart.get(key).strip()
							for key in ("scatter_adaptation", "adaptation"))
			documented = documented or any(u.get("element") == cid and
										re.search(r"scatter|adapt|转换|适配", str(u), re.I)
										for u in uncertainty)
			if not documented:
				F(f"chart {cid}: nonnumeric scatter x requires documented scatter_adaptation/adaptation or uncertainty")
		for si, serie in enumerate(series):
			if not isinstance(serie, dict):
				F(f"chart {cid}: series[{si}] must be an object")
				continue
			values = serie.get("values")
			if not isinstance(values, list) or len(values) != len(xs):
				F(f"chart {cid}: series[{si}] values length must equal x length {len(xs)}")
				values = values if isinstance(values, list) else []
			for vi, value in enumerate(values):
				if not is_num(value):
					F(f"chart {cid}: series[{si}].values[{vi}] is not a finite number: {short(value)}")
			if not isinstance(serie.get("name", ""), str):
				F(f"chart {cid}: series[{si}].name must be text")
		if "show_values" in chart and not isinstance(chart["show_values"], bool):
			F(f"chart {cid}: show_values must be boolean")
	for index, item in enumerate(colls["legend"]):
		if not isinstance(item, dict):
			F(f"legend[{index}] must be an object")
			continue
		kind = item.get("kind", "swatch")
		if not isinstance(item.get("label", ""), str) or not isinstance(kind, str) or \
				kind not in {"arrow", "inhibition", "dashed", "swatch"}:
			F(f"legend[{index}] needs text label and a supported kind")
	def find_nonfinite(value, path):
		if isinstance(value, float) and not math.isfinite(value):
			F(f"{path} contains non-finite number {value}")
		elif isinstance(value, dict):
			for key, child in value.items():
				find_nonfinite(child, f"{path}.{key}")
		elif isinstance(value, list):
			for index, child in enumerate(value):
				find_nonfinite(child, f"{path}[{index}]")
	find_nonfinite(plan, "plan")
	r.measured["plan_counts"] = {name: len(colls[name]) for name in (*COLLECTIONS, "legend", "uncertainty")}
_TEXT_CACHE = {}
def _normalize(text):
	if not isinstance(text, str):
		return ""
	return "".join(text.lower().split()).replace("\u00ad", "").replace("\u2011", "-")
def _compact(text):
	"""Whitespace- and punctuation-stripped, lowercased text for tolerant matching."""
	if not isinstance(text, str):
		return ""
	return "".join(ch for ch in text.lower() if ch.isalnum())
def extract_text_cached(path):
	"""Extract readable text from a source file (pdftotext for PDFs). Cached per path."""
	path = str(path)
	if path in _TEXT_CACHE:
		return _TEXT_CACHE[path]
	result = None
	lower = path.lower()
	try:
		if lower.endswith(".pdf"):
			import subprocess
			import shutil as _shutil
			if _shutil.which("pdftotext"):
				completed = subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, text=True, timeout=120)
				if completed.returncode == 0:
					result = _normalize(completed.stdout)
		elif lower.endswith((".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".gif")):
			result = None
		else:
			result = _normalize(Path(path).read_text(encoding="utf-8", errors="ignore"))
	except (OSError, UnicodeError):
		result = None
	_TEXT_CACHE[path] = result
	return result

def check_evidence(plan, pp, out_dir, r):
	F = lambda m: r.fail("evidence", m)
	W = lambda m: r.warn("evidence", m)
	bases = (Path(pp).resolve().parent, Path.cwd(), out_dir)
	resolved_sources = set()
	checked = 0
	quote_policy = {"panels": "warn", "entities": "fail", "relations": "fail", "texts": "warn", "charts": "off"}
	def validate_source(owner, source, quote_policy_value):
		nonlocal checked
		checked += 1
		if not isinstance(source, dict):
			F(f"{owner}: missing source object with file and locator")
			return
		problems = []
		raw_file = source.get("file")
		if not isinstance(raw_file, str) or not raw_file.strip():
			problems.append("source.file is missing")
		else:
			actual = existing_file(raw_file, bases)
			if actual is None:
				attempted = candidate_paths(raw_file, bases)
				problems.append(f"source.file does not exist: {raw_file!r} (tried {short(attempted)})")
			else:
				resolved_sources.add(str(actual))
		if not locator_present(source):
			problems.append("one locator (page/section/figure/record) is required")
		if quote_policy_value in ("fail", "warn"):
			quote = source.get("quote")
			ok = isinstance(quote, str) and 4 <= len(quote.strip()) <= 500
			visual_figure = source.get("mode") == "figure" and bool(source.get("figure")) and source.get("page") is not None
			if visual_figure and not (isinstance(quote, str) and quote.strip()):
				observation = source.get("observation")
				if not isinstance(observation, str) or not 4 <= len(observation.strip()) <= 500:
					problems.append("figure-only evidence needs source.observation (4–500 characters), plus figure and page; do not invent a text quote")
			elif not ok:
				message = "a short source.quote of 4–500 characters is recommended for text-derived science"
				if quote_policy_value == "fail":
					problems.append("a short source.quote of 4–500 characters is required for text-derived science; for figure-only evidence use mode=figure, figure, page and observation")
				else:
					W(f"{owner}: " + message)
			elif isinstance(raw_file, str) and raw_file.strip():
				actual2 = existing_file(raw_file, bases)
				if actual2 is not None:
					extracted = extract_text_cached(actual2)
					if extracted is not None:
						norm = _normalize(quote)
						compact = _compact(quote)
						file_compact = _compact(extracted)
						found = (norm and (norm in extracted or norm[:12] in extracted)) or \
							(compact and (compact in file_compact or compact[:12] in file_compact))
						if not found:
							if quote_policy_value == "fail":
								problems.append("source.quote is not verbatim in the cited file (copy quotes from actual pdftotext/file text)")
							else:
								W(f"{owner}: source.quote not found verbatim in the cited file")
		if problems:
			F(f"{owner}: " + "; ".join(problems))
	for collection, ident, item in scientific_elements(plan):
		validate_source(f"{collection}:{ident}", item.get("source"), quote_policy.get(collection, "off"))
	narrative = plan.get("narrative", {})
	if narrative is None:
		narrative = {}
	if not isinstance(narrative, dict):
		F("narrative must be an object with question/method/results/conclusion components")
		narrative = {}
	for component in ("question", "method", "results", "conclusion"):
		if component not in narrative:
			continue
		entry = narrative[component]
		if not isinstance(entry, dict):
			F(f"narrative:{component} must contain text and source")
			continue
		if not isinstance(entry.get("text"), str) or not entry.get("text", "").strip():
			F(f"narrative:{component}.text must be non-empty text")
		validate_source(f"narrative:{component}", entry.get("source"), "fail")
	meta = plan.get("meta", {}) if isinstance(plan.get("meta"), dict) else {}
	kind = str(meta.get("kind", "")).strip().lower().replace("-", "_").replace(" ", "_")
	if kind == "graphical_abstract" and not is_edit(plan) and meta.get("require_four_part") is not False:
		missing_narrative = [key for key in ("question", "method", "results", "conclusion") if key not in narrative]
		if missing_narrative:
			F(f"new graphical_abstract requires narrative components: {', '.join(missing_narrative)}")
		panels = plan.get("panels", [])
		stages = {p.get("stage", "other") for p in panels if isinstance(p, dict)} if isinstance(panels, list) else set()
		missing_stages = [key for key in ("question", "method", "results", "conclusion") if key not in stages]
		if missing_stages:
			F(f"new graphical_abstract requires four panel stages: missing {', '.join(missing_stages)}")
	r.measured["evidence"] = {"scientific_and_narrative_sources_checked": checked,
									"existing_source_files": len(resolved_sources),
									"resolved_source_paths": sorted(resolved_sources)[:50]}
def csv_num(value):
	if not isinstance(value, str) or not value.strip():
		return None
	try:
		result = Decimal(value.strip())
		return result if result.is_finite() else None
	except InvalidOperation:
		return None
def numeric_close(expected, actual):
	a = dec(expected)
	b = csv_num(actual) if isinstance(actual, str) else dec(actual)
	if a is None or b is None:
		return False
	return abs(a - b) <= Decimal("1e-12") * max(abs(a), abs(b))
def check_chart_data(plan, pp, out_dir, r):
	F = lambda m: r.fail("chart_data", m)
	bases = (Path(pp).resolve().parent, Path.cwd(), out_dir)
	bound = compared = 0
	for chart in plan.get("charts", []) if isinstance(plan.get("charts", []), list) else []:
		if not isinstance(chart, dict):
			continue
		cid = chart.get("id", "?")
		series = chart.get("series") if isinstance(chart.get("series"), list) else []
		has_mapping = any(key in chart for key in ("csv", "x_column")) or \
			any(isinstance(s, dict) and "column" in s for s in series)
		if not has_mapping:
			continue
		raw_csv = chart.get("csv")
		if not isinstance(raw_csv, str) or not raw_csv.strip():
			F(f"chart {cid}: CSV mapping is present but chart.csv is missing")
			continue
		path = existing_file(raw_csv, bases)
		if path is None:
			F(f"chart {cid}: required CSV is missing: {raw_csv!r}")
			continue
		bound += 1
		actual_sha = sha256_file(path)
		expected_sha = chart.get("data_sha256")
		if expected_sha is not None and (not isinstance(expected_sha, str) or not HEX256.fullmatch(expected_sha)):
			F(f"chart {cid}: data_sha256 must be 64 hexadecimal characters")
		elif isinstance(expected_sha, str) and actual_sha.lower() != expected_sha.lower():
			F(f"chart {cid}: CSV SHA256 mismatch: expected {expected_sha}, actual {actual_sha}")
		x_column = chart.get("x_column")
		if not isinstance(x_column, str) or not x_column:
			F(f"chart {cid}: chart.x_column is required with chart.csv")
		columns = []
		for si, serie in enumerate(series):
			column = serie.get("column") if isinstance(serie, dict) else None
			columns.append(column)
			if not isinstance(column, str) or not column:
				F(f"chart {cid}: series[{si}].column is required for CSV verification")
		try:
			with path.open("r", encoding="utf-8-sig", newline="") as handle:
				reader = csv.DictReader(handle)
				fields = reader.fieldnames
				if fields is None:
					raise ValueError("CSV has no header row")
				if len(fields) != len(set(fields)):
					raise ValueError("CSV contains duplicate header names")
				rows = list(reader)
		except (OSError, UnicodeError, csv.Error, ValueError) as exc:
			F(f"chart {cid}: cannot read CSV {path}: {exc}")
			continue
		if isinstance(x_column, str) and x_column and x_column not in fields:
			F(f"chart {cid}: missing x column {x_column!r}; headers={fields!r}")
		for si, column in enumerate(columns):
			if isinstance(column, str) and column and column not in fields:
				F(f"chart {cid}: series[{si}] missing CSV column {column!r}; headers={fields!r}")
		xs = chart.get("x") if isinstance(chart.get("x"), list) else []
		if len(rows) != len(xs):
			F(f"chart {cid}: CSV data row count {len(rows)} != chart x length {len(xs)}")
		for ri, row in enumerate(rows[:len(xs)]):
			if None in row:
				F(f"chart {cid}: CSV data row {ri + 1} (line {ri + 2}) has extra unnamed cells")
			if isinstance(x_column, str) and x_column in row:
				actual_x = row[x_column]
				expected_x = xs[ri]
				match = numeric_close(expected_x, actual_x) if is_num(expected_x) else \
					isinstance(expected_x, str) and actual_x == expected_x
				if not match:
					F(f"chart {cid}: exact x mismatch at data row {ri + 1} (CSV line {ri + 2}), cell {x_column!r}: plan={short(expected_x)}, CSV={short(actual_x)}")
				compared += 1
			for si, serie in enumerate(series):
				if not isinstance(serie, dict):
					continue
				column = columns[si]
				values = serie.get("values") if isinstance(serie.get("values"), list) else []
				if ri >= len(values) or not isinstance(column, str) or column not in row:
					continue
				actual_value = row[column]
				if csv_num(actual_value) is None:
					F(f"chart {cid}: nonnumeric CSV cell at data row {ri + 1} (line {ri + 2}), column {column!r}: {short(actual_value)}")
				elif not numeric_close(values[ri], actual_value):
					F(f"chart {cid}: value mismatch at series[{si}] values[{ri}], data row {ri + 1} (CSV line {ri + 2}), cell {column!r}: plan={short(values[ri])}, CSV={short(actual_value)}, relative tolerance=1e-12")
				compared += 1
	r.measured["chart_data"] = {"csv_bound_charts": bound, "exact_cells_compared": compared,
									"relative_tolerance": 1e-12, "absolute_tolerance": 0}
def inspect_png(path):
	data = Path(path).read_bytes()
	if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[8:12] != b"\x00\x00\x00\r" or data[12:16] != b"IHDR":
		raise ValueError("invalid PNG signature or IHDR")
	width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
	if width < 1 or height < 1:
		raise ValueError("PNG dimensions must be positive")
	offset, idat, iend = 8, 0, False
	while offset < len(data):
		if offset + 12 > len(data):
			raise ValueError("truncated PNG chunk")
		length = int.from_bytes(data[offset:offset + 4], "big")
		kind = data[offset + 4:offset + 8]
		end = offset + 12 + length
		if end > len(data):
			raise ValueError("truncated PNG chunk payload")
		payload = data[offset + 8:offset + 8 + length]
		expected_crc = int.from_bytes(data[offset + 8 + length:end], "big")
		if zlib.crc32(kind + payload) & 0xffffffff != expected_crc:
			raise ValueError(f"PNG CRC mismatch in {kind.decode('ascii', 'replace')}")
		idat += kind == b"IDAT"
		offset = end
		if kind == b"IEND":
			iend = length == 0
			break
	if not idat or not iend:
		raise ValueError("PNG lacks IDAT or IEND")
	return {"dimensions_px": [width, height], "bytes": len(data), "idat_chunks": idat}
def inspect_pdf(path, use_fallback=True):
	facts, errors, warns = {}, [], []
	try:
		data = Path(path).read_bytes()
	except OSError as exc:
		return facts, [f"cannot read PDF: {exc}"], warns
	facts["bytes"] = len(data)
	if not data.startswith(b"%PDF-"):
		return facts, ["invalid PDF signature"], warns
	pdfinfo = shutil.which("pdfinfo")
	if pdfinfo:
		try:
			cp = subprocess.run([pdfinfo, str(path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
								text=True, timeout=20, check=False)
			facts["page_count_tool"] = "pdfinfo"
			if cp.returncode != 0:
				errors.append(f"pdfinfo failed ({cp.returncode}): {(cp.stderr or cp.stdout).strip()[:400]}")
			else:
				match = re.search(r"^Pages:\s+(\d+)", cp.stdout, re.M)
				if not match:
					errors.append("pdfinfo did not report a page count")
				else:
					facts["page_count"] = int(match.group(1))
					if facts["page_count"] < 1:
						errors.append("PDF has zero pages")
				size = re.search(r"^Page size:\s+([0-9.]+)\s+x\s+([0-9.]+)\s+pts", cp.stdout, re.M)
				if size:
					facts["page_size_pts"] = [float(size.group(1)), float(size.group(2))]
		except (OSError, subprocess.SubprocessError) as exc:
			errors.append(f"pdfinfo could not inspect PDF: {exc}")
	elif use_fallback:
		count = len(re.findall(rb"/Type\s*/Page(?!s)\b", data))
		facts.update({"page_count_tool": "stdlib-regex-fallback", "page_count": count or None})
		warns.append("pdfinfo unavailable; PDF page count used a structural fallback and was not independently verified")
	else:
		warns.append("pdfinfo unavailable; PDF page count not verified")
	return facts, errors, warns
def inspect_fonts(path):
	tool = shutil.which("pdffonts")
	if not tool:
		return {"status": "unknown", "source": None,
				"limit": "pdffonts unavailable; no font-embedding claim can be made"}, ["pdffonts unavailable; PDF font embedding is unknown, not assumed"]
	try:
		cp = subprocess.run([tool, str(path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
							text=True, timeout=20, check=False)
	except (OSError, subprocess.SubprocessError) as exc:
		return {"status": "unknown", "source": "pdffonts", "error": str(exc)}, [f"pdffonts failed; embedding unknown: {exc}"]
	if cp.returncode != 0:
		return {"status": "unknown", "source": "pdffonts", "error": (cp.stderr or cp.stdout).strip()[:500]}, ["pdffonts returned an error; embedding unknown"]
	fonts = []
	for line in cp.stdout.splitlines()[2:]:
		if not line.strip():
			continue
		match = re.search(r"\s+(yes|no)\s+(yes|no)\s+(yes|no)\s+\d+\s+\d+\s*$", line)
		fonts.append({"name": line.split()[0], "embedded": match.group(1) == "yes" if match else None})
	result = {"status": "measured", "source": "pdffonts", "fonts": fonts}
	if fonts and all(font["embedded"] is True for font in fonts):
		result["all_embedded"] = True
	elif fonts and any(font["embedded"] is False for font in fonts):
		result["all_embedded"] = False
	return result, []
def check_outputs(plan, pp, plan_sha, out_dir, bn, only, r):
	F = lambda m: r.fail("outputs", m)
	W = lambda m: r.warn("outputs", m)
	report_path = out_dir / "render_report.json"
	rr = {}
	try:
		rr = json.loads(report_path.read_text(encoding="utf-8-sig"))
		if not isinstance(rr, dict):
			raise ValueError("render_report root must be an object")
	except FileNotFoundError:
		F(f"missing required {report_path}")
	except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
		F(f"cannot read render_report.json: {exc}")
	if rr:
		meta = plan.get("meta", {})
		if rr.get("case_id") != (meta.get("case_id") if isinstance(meta, dict) else None):
			F("render_report.case_id does not match plan.meta.case_id")
		if rr.get("plan_sha256") != plan_sha:
			F(f"render_report.plan_sha256 mismatch: report={short(rr.get('plan_sha256'))}, actual={plan_sha}")
		r.measured["render_report_status"] = rr.get("status")
	exports = rr.get("exports", {})
	if not isinstance(exports, dict):
		F("render_report.exports must be an object")
		exports = {}
	ae = {}
	svg_root = None
	for kind in sorted(only):
		path = out_dir / f"{bn}.{kind}"
		if not path.is_file():
			F(f"required output is missing: {path}")
			continue
		try:
			actual_sha = sha256_file(path)
			facts = {"path": str(path.resolve()), "sha256": actual_sha, "bytes": path.stat().st_size}
			ae[kind] = facts
		except OSError as exc:
			F(f"cannot read {kind} output {path}: {exc}")
			continue
		entry = exports.get(kind)
		if not isinstance(entry, dict):
			F(f"render_report.exports.{kind} is missing")
		else:
			if entry.get("status") != "written":
				F(f"render_report.exports.{kind}.status is {short(entry.get('status'))}, expected 'written'")
			if not isinstance(entry.get("sha256"), str):
				F(f"render_report.exports.{kind}.sha256 is missing")
			elif entry["sha256"].lower() != actual_sha:
				F(f"{kind} export hash mismatch: report={entry['sha256']}, actual={actual_sha}")
		try:
			if kind == "svg":
				svg_root = ET.parse(path).getroot()
				if svg_root.tag.rsplit("}", 1)[-1] != "svg":
					raise ValueError("root element is not SVG")
				ids = [element.get("id") for element in svg_root.iter() if element.get("id") is not None]
				duplicates = sorted({ident for ident in ids if ids.count(ident) > 1})
				if duplicates:
					F(f"SVG has duplicate IDs: {duplicates[:20]}")
				unstable = [ident for ident in ids if not ident or re.search(r"\s", ident)]
				if unstable:
					F(f"SVG IDs must be non-empty and whitespace-free: {unstable[:20]}")
				id_set = set(ids)
				missing_layers = ["layer-" + layer for layer in LAYERS if "layer-" + layer not in id_set]
				if missing_layers:
					F(f"SVG missing required layer IDs: {missing_layers}")
				editable = sum(element.tag.rsplit("}", 1)[-1] == "text" for element in svg_root.iter())
				if editable <= 0:
					F("SVG contains no editable text elements")
				raster = [element for element in svg_root.iter() if element.tag.rsplit("}", 1)[-1] == "image"]
				embedded = []
				for element in svg_root.iter():
					for key, value in element.attrib.items():
						if re.search(r"(?:data:image|;\s*base64\s*,)", value, re.I):
							embedded.append((element.tag, key))
				if raster or embedded:
					F(f"SVG contains raster/base64 image content: image_elements={len(raster)}, data_attributes={len(embedded)}")
				facts.update({"xml_valid": True, "editable_text_count": editable, "svg_id_count": len(ids),
							"raster_image_count": len(raster) + len(embedded), "required_layers_present": not missing_layers})
			elif kind == "png":
				facts.update(inspect_png(path))
				reported_size = entry.get("dimensions_px") if isinstance(entry, dict) else None
				if reported_size is not None and reported_size != facts["dimensions_px"]:
					F(f"PNG dimensions mismatch: report={reported_size}, actual={facts['dimensions_px']}")
			elif kind == "pdf":
				pdf_facts, errors, warns = inspect_pdf(path)
				facts.update(pdf_facts)
				for message in errors:
					F(f"PDF {path.name}: {message}")
				for message in warns:
					W(message)
				reported_pages = entry.get("page_count") if isinstance(entry, dict) else None
				if reported_pages is not None and facts.get("page_count") is not None and reported_pages != facts["page_count"]:
					F(f"PDF page-count mismatch: report={reported_pages}, actual={facts['page_count']}")
		except (OSError, ET.ParseError, ValueError) as exc:
			F(f"invalid {kind.upper()} output {path}: {exc}")
			if kind == "svg":
				facts["xml_valid"] = False
	r.measured["exports"] = ae
	if "pdf" in only and "pdf" in ae and not any("PDF" in item for item in r.parts["outputs"]["fails"]):
		fonts, font_warnings = inspect_fonts(out_dir / f"{bn}.pdf")
		r.measured["font_embedding"] = fonts
		for warning in font_warnings:
			W(warning)
	elif "pdf" not in only:
		r.measured["font_embedding"] = {"status": "not_inspected", "source": None, "reason": "PDF not requested"}
	overflow = rr.get("overflow", [])
	if not isinstance(overflow, list):
		F("render_report.overflow must be an array")
		overflow = []
	if overflow:
		meta = plan.get("meta", {})
		allow = isinstance(meta, dict) and meta.get("allow_overflow") is True
		if not allow:
			for item in overflow:
				F(f"unresolved render overflow: {short(item, 350)} (set meta.allow_overflow=true only with uncertainty)")
		else:
			targets = {u.get("element") for u in plan.get("uncertainty", [])
					if isinstance(u, dict) and isinstance(u.get("element"), str)} \
				if isinstance(plan.get("uncertainty", []), list) else set()
			uncovered = []
			for item in overflow:
				target = item.get("id", item.get("element")) if isinstance(item, dict) else None
				covered = isinstance(target, str) and (target in targets or target.split(":", 1)[0] in targets or
														target.removeprefix("relation-") in targets)
				if not covered:
					uncovered.append(target)
			if uncovered:
				F(f"meta.allow_overflow=true requires uncertainty registration for overflow IDs: {uncovered}")
			else:
				W(f"{len(overflow)} overflow(s) explicitly allowed and registered in uncertainty; visual limits remain")
	r.measured["overflow_count"] = len(overflow)
def usable_font(value):
	return isinstance(value, str) and bool(value.strip()) and len(value) <= 300 and not re.search(r"[\x00\r\n]", value)
def check_determinism(args, plan_sha, r):
	F = lambda m: r.fail("determinism", m)
	svg_path = args.out_dir / f"{args.basename}.svg"
	renderer = Path(__file__).resolve().with_name("render.py")
	if not renderer.is_file():
		F(f"sibling renderer is missing: {renderer}")
		return
	font_report = {}
	try:
		candidate = json.loads((args.out_dir / "render_report.json").read_text(encoding="utf-8-sig"))
		if isinstance(candidate, dict) and isinstance(candidate.get("font"), dict):
			font_report = candidate["font"]
	except (OSError, UnicodeError, json.JSONDecodeError):
		pass
	font = next((font_report[key] for key in ("resolved", "requested", "selected", "discovered")
				if usable_font(font_report.get(key))), None)
	rep = {"renderer": str(renderer), "font": font, "requested": True,
					"original_svg_sha256": None, "reproduced_svg_sha256": None, "match": False}
	r.measured["reproduction"] = rep
	try:
		if svg_path.is_file():
			rep["original_svg_sha256"] = sha256_file(svg_path)
		with tempfile.TemporaryDirectory(prefix="ga-validate-") as temp:
			command = [sys.executable, str(renderer), str(Path(args.plan).resolve()), "--out-dir", temp,
					"--basename", args.basename, "--only", "svg"]
			if font:
				command.extend(["--font", font])
			env = os.environ.copy()
			env.update({"PYTHONHASHSEED": "0", "PYTHONDONTWRITEBYTECODE": "1", "TZ": "UTC"})
			cp = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
								timeout=120, check=False, env=env)
			rep["renderer_exit_code"] = cp.returncode
			if cp.returncode != 0:
				F(f"re-render exited {cp.returncode}: {(cp.stderr or cp.stdout).strip()[-800:]}")
				return
			reproduced_path = Path(temp) / f"{args.basename}.svg"
			if not reproduced_path.is_file():
				F("re-render returned success but produced no SVG")
				return
			reproduced_sha = sha256_file(reproduced_path)
			rep["reproduced_svg_sha256"] = reproduced_sha
			if rep["original_svg_sha256"] is None:
				F(f"original SVG is missing; reproduced SHA256={reproduced_sha}")
			elif reproduced_sha != rep["original_svg_sha256"]:
				F(f"SVG SHA256 mismatch: original={rep['original_svg_sha256']}, reproduced={reproduced_sha}")
			else:
				rep["match"] = True
	except (OSError, subprocess.SubprocessError) as exc:
		F(f"deterministic re-render could not run: {exc}")
def resolve_supplied(raw, out_dir, extra_base=None):
	bases = [Path.cwd(), out_dir]
	if extra_base is not None:
		bases.append(Path(extra_base))
	return existing_file(raw, bases) or (candidate_paths(raw, [out_dir]) or [Path(raw)])[0]
def check_pptx(args, plan, r):
	F = lambda m: r.fail("pptx", m)
	W = lambda m: r.warn("pptx", m)
	if not args.pptx:
		r.skip("pptx", "PPTX not supplied (optional)")
		return
	path = resolve_supplied(args.pptx, args.out_dir)
	facts = {"path": str(path), "previews": [], "limits":
			"Package/XML/native-shape and preview structure checks do not constitute visual scientific review."}
	r.measured["pptx"] = facts
	if not path.is_file():
		F(f"supplied PPTX does not exist: {path}")
		return
	try:
		with zipfile.ZipFile(path) as archive:
			names = archive.namelist()
			if len(names) != len(set(names)):
				F("PPTX ZIP contains duplicate entry names")
			bad = archive.testzip()
			if bad:
				F(f"PPTX ZIP CRC failure: {bad}")
			required = {"[Content_Types].xml", "_rels/.rels", "ppt/presentation.xml", "ppt/_rels/presentation.xml.rels"}
			missing = sorted(required - set(names))
			if missing:
				F(f"PPTX missing required package parts: {missing}")
			slides = sorted(name for name in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", name))
			notes_parts = sorted(name for name in names if re.fullmatch(r"ppt/notesSlides/notesSlide\d+\.xml", name))
			if not slides:
				F("PPTX has no slide parts")
			if not notes_parts:
				F("PPTX has no notes slide part")
			roots = {}
			for name in names:
				if name.endswith(".xml") or name.endswith(".rels"):
					try:
						roots[name] = ET.fromstring(archive.read(name))
					except (ET.ParseError, KeyError) as exc:
						F(f"invalid XML in {name}: {exc}")
			shape_count = 0
			pictures = 0
			for name in slides:
				root = roots.get(name)
				if root is None:
					continue
				for element in root.iter():
					tag = element.tag.rsplit("}", 1)[-1]
					shape_count += tag in {"sp", "cxnSp", "graphicFrame"}
					pictures += tag == "pic"
			if shape_count < 1:
				F("PPTX has no native shapes/connectors")
			raster_ext = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp"}
			media = [name for name in names if name.startswith("ppt/media/") and Path(name).suffix.lower() in raster_ext]
			if media or pictures:
				F(f"PPTX contains raster/non-native pictures: media={media}, picture_elements={pictures}")
			notes = "\n".join("".join(element.text or "" for element in roots[name].iter()
									if element.tag.rsplit("}", 1)[-1] == "t")
							for name in notes_parts if name in roots)
			meta = plan.get("meta", {})
			case_id = meta.get("case_id", "") if isinstance(meta, dict) else ""
			if not case_id or str(case_id) not in notes:
				F("speaker notes do not contain the plan case_id")
			if not re.search(r"\bEvidence\b", notes, re.I) and "证据" not in notes:
				F("speaker notes lack an Evidence/证据 section")
			missing_ids = []
			for collection, ident, item in scientific_elements(plan):
				prefix = {"panels": "panel", "entities": "entity", "relations": "relation",
						"texts": "text", "charts": "chart"}[collection]
				bare = re.search(r"(?<![\w:.-])" + re.escape(ident) + r"(?![\w:.-])", notes)
				if f"{prefix}:{ident}" not in notes and not bare:
					missing_ids.append(f"{prefix}:{ident}")
			if missing_ids:
				F(f"speaker notes omit scientific element IDs: {missing_ids}")
			facts.update({"slide_count": len(slides), "notes_part_count": len(notes_parts),
						"native_shape_count": shape_count, "raster_media_count": len(media) + pictures,
						"notes_characters": len(notes), "xml_parts_parsed": len(roots),
						"sha256": sha256_file(path)})
	except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
		F(f"invalid PPTX ZIP {path}: {exc}")
		return
	previews = [value for group in (args.pptx_preview or []) for value in group]
	if not previews:
		W("no --pptx-preview supplied; PPTX visual rendering fidelity and font appearance remain uninspected")
	for raw in previews:
		preview = resolve_supplied(raw, args.out_dir, path.parent)
		item = {"path": str(preview)}
		facts["previews"].append(item)
		if not preview.is_file():
			F(f"explicit PPTX preview is missing: {preview}")
			continue
		suffix = preview.suffix.lower()
		try:
			if suffix == ".png":
				item.update(inspect_png(preview))
				item["type"] = "PNG"
			elif suffix == ".pdf":
				pdf_facts, errors, warns = inspect_pdf(preview)
				item.update(pdf_facts)
				item["type"] = "PDF"
				for error in errors:
					F(f"PPTX preview {preview.name}: {error}")
				for warning in warns:
					W(warning)
			else:
				F(f"PPTX preview must be PDF or PNG, not {preview.name}")
				continue
			item["sha256"] = sha256_file(preview)
		except (OSError, ValueError) as exc:
			F(f"invalid PPTX preview {preview}: {exc}")
def nested_value(containers, keys):
	for container in containers:
		if isinstance(container, dict):
			for key in keys:
				if key in container:
					return container[key]
	return None
def check_edit_report(args, r):
	F = lambda m: r.fail("edit_report", m)
	if not args.edit_report:
		r.skip("edit_report", "edit report not supplied (optional)")
		return
	path = Path(args.edit_report)
	if not path.is_absolute() and not path.is_file():
		path = args.out_dir / path
	facts = {"path": str(path)}
	r.measured["edit_report"] = facts
	try:
		report = json.loads(path.read_text(encoding="utf-8-sig"))
		if not isinstance(report, dict):
			raise ValueError("edit report root must be an object")
	except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
		F(f"cannot read supplied edit report {path}: {exc}")
		return
	verification = report.get("verification", {})
	unchanged = report.get("unchanged", {})
	counts = report.get("counts", {})
	containers = (report, verification, unchanged)
	operation = report.get("operation")
	op_status = operation.get("status") if isinstance(operation, dict) else operation
	applied = report.get("applied") is True or report.get("operation_applied") is True or \
		(isinstance(operation, dict) and operation.get("applied") is True) or \
		(isinstance(op_status, str) and op_status.strip().upper() in {"APPLIED", "COMPLETED", "SUCCESS", "PASS"}) or \
		(isinstance(report.get("status"), str) and report["status"].strip().upper() in {"APPLIED", "COMPLETED", "SUCCESS", "PASS"})
	if not applied:
		F("edit operation is not explicitly marked applied/completed")
	status = verification.get("status") if isinstance(verification, dict) else verification
	status = status or report.get("verification_status")
	if not isinstance(status, str) or status.strip().upper() != "PASS":
		F(f"verification status must be PASS, got {short(status)}")
	for role in ("source", "destination"):
		endpoint = report.get(role)
		if not isinstance(endpoint, dict):
			endpoint = {}
		raw_file = endpoint.get("path", endpoint.get("file")) or report.get(role + "_file")
		declared = endpoint.get("sha256", endpoint.get("hash")) or report.get(role + "_sha256")
		if not isinstance(declared, str) or not HEX256.fullmatch(declared):
			F(f"{role} SHA256 is missing or malformed")
			continue
		actual_path = existing_file(raw_file, (path.resolve().parent, Path.cwd(), args.out_dir))
		if actual_path is None:
			F(f"{role} file is missing or not real: {short(raw_file)}")
			continue
		actual = sha256_file(actual_path)
		facts[role] = {"path": str(actual_path), "declared_sha256": declared, "actual_sha256": actual}
		if actual.lower() != declared.lower():
			F(f"{role} hash mismatch: declared={declared}, actual={actual}")
	ids = nested_value(containers, ("unchanged_ids", "unchanged_element_ids"))
	unchanged_hash = nested_value(containers, ("unchanged_hash", "unchanged_sha256", "unchanged_ids_sha256", "unchanged_ids_hash"))
	unchanged_count = nested_value(containers, ("unchanged_count", "unchanged_id_count", "unchanged_hash_count"))
	if unchanged_count is None and isinstance(counts, dict):
		unchanged_count = counts.get("unchanged")
	if not isinstance(ids, list) or not all(isinstance(item, str) and item for item in ids):
		F("unchanged_ids must be an array of non-empty IDs")
	elif len(ids) != len(set(ids)):
		F("unchanged_ids contains duplicates")
	if not isinstance(unchanged_hash, str) or not HEX256.fullmatch(unchanged_hash):
		F("unchanged IDs hash is missing or malformed")
	if isinstance(unchanged_count, bool) or not isinstance(unchanged_count, int) or unchanged_count < 0:
		F("unchanged ID/hash count must be a nonnegative integer")
	elif isinstance(ids, list) and unchanged_count != len(ids):
		F(f"unchanged count {unchanged_count} != unchanged_ids length {len(ids)}")
	facts.update({"verification_status": status, "unchanged_count": unchanged_count,
				"unchanged_ids": ids if isinstance(ids, list) else None,
				"unchanged_hash": unchanged_hash})
def check_uncertainty(plan, r):
	F = lambda m: r.fail("uncertainty", m)
	W = lambda m: r.warn("uncertainty", m)
	items = plan.get("uncertainty", [])
	if not isinstance(items, list):
		F("uncertainty must be an array")
		return
	known = {ident for _, ident, _ in scientific_elements(plan, include_decorative=True)}
	narrative = plan.get("narrative", {})
	if isinstance(narrative, dict):
		known.update("narrative:" + key for key in ("question", "method", "results", "conclusion") if key in narrative)
	registered = set()
	for index, item in enumerate(items):
		if not isinstance(item, dict):
			F(f"uncertainty[{index}] must be an object")
			continue
		target = item.get("element")
		if not isinstance(target, str) or not target.strip():
			F(f"uncertainty[{index}].element must be a non-empty ID")
			continue
		if target in registered:
			W(f"duplicate uncertainty registration for {target}")
		registered.add(target)
		if target not in known:
			W(f"uncertainty target {target!r} does not match a plan element")
		for key in ("issue", "disposition"):
			if not isinstance(item.get(key), str) or not item.get(key, "").strip():
				F(f"uncertainty {target}: {key} must be non-empty text")
	unregistered = []
	for collection, ident, item in scientific_elements(plan, include_decorative=True):
		if item.get("uncertain") is True and ident not in registered:
			unregistered.append(f"{collection}:{ident}")
	if isinstance(narrative, dict):
		for key, entry in narrative.items():
			if isinstance(entry, dict) and entry.get("uncertain") is True and f"narrative:{key}" not in registered:
				unregistered.append(f"narrative:{key}")
	for item in unregistered:
		W(f"uncertain item is not registered in plan.uncertainty: {item}")
	r.measured["uncertainty"] = {"registered_count": len(registered), "unregistered_uncertain_count": len(unregistered),
									"registered_elements": sorted(registered)}
def parse_only(value):
	items = value.split(",")
	if not items or any(item not in {"svg", "png", "pdf"} for item in items):
		raise argparse.ArgumentTypeError("--only accepts a comma-separated subset of svg,png,pdf")
	return set(items)
def write_report(out_dir, report):
	payload = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n"
	destination = out_dir / "check_report.json"
	destination.write_text(payload, encoding="utf-8")
	print(json.dumps(report, ensure_ascii=False, sort_keys=True, default=str))
def main(argv=None):
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("plan")
	parser.add_argument("--out-dir", required=True, type=Path)
	parser.add_argument("--basename", default="graphical_abstract")
	parser.add_argument("--determinism", action="store_true")
	parser.add_argument("--only", type=parse_only, default={"svg", "png", "pdf"},
						help="required exports: comma-separated svg,png,pdf (default: all)")
	parser.add_argument("--pptx", help="optional editable PPTX package to inspect")
	parser.add_argument("--pptx-preview", action="append", nargs="+", metavar="PDF_OR_PNG",
						help="optional real PPTX preview; repeat or supply multiple paths")
	parser.add_argument("--edit-report", help="optional source_edit_report.json")
	args = parser.parse_args(argv)
	try:
		if not re.fullmatch(r"[A-Za-z0-9._-]+", args.basename) or args.basename in {".", ".."}:
			raise InputError("--basename must contain only letters, digits, dot, underscore, or hyphen")
		if args.pptx_preview and not args.pptx:
			raise InputError("--pptx-preview requires --pptx")
		args.out_dir = args.out_dir.expanduser().resolve()
		args.out_dir.mkdir(parents=True, exist_ok=True)
		if not args.out_dir.is_dir():
			raise InputError("--out-dir is not a directory")
		plan, plan_sha = load_plan(args.plan)
	except (InputError, OSError) as exc:
		error = {"verdict": "ERROR", "error": str(exc), "fails": [str(exc)], "warns": [],
				"counts": {"fails": 1, "warns": 0}, "checks": [{"id": "input", "status": "ERROR", "detail": str(exc)}]}
		print(json.dumps(error, ensure_ascii=False, sort_keys=True))
		return 2
	r = Results()
	try:
		check_plan(plan, r)
		check_evidence(plan, args.plan, args.out_dir, r)
		check_chart_data(plan, args.plan, args.out_dir, r)
		check_outputs(plan, args.plan, plan_sha, args.out_dir, args.basename, args.only, r)
		if args.determinism:
			check_determinism(args, plan_sha, r)
		else:
			r.skip("determinism", "not requested; use --determinism for exact SVG reproduction")
		check_pptx(args, plan, r)
		check_edit_report(args, r)
		check_uncertainty(plan, r)
		report = r.report(args.plan, plan_sha, plan, args.out_dir)
		write_report(args.out_dir, report)
		return 1 if report["verdict"] == "FAIL" else 0
	except OSError as exc:
		error = {"verdict": "ERROR", "error": f"cannot write/read validation artifacts: {exc}",
				"fails": [str(exc)], "warns": [], "counts": {"fails": 1, "warns": 0}}
		print(json.dumps(error, ensure_ascii=False, sort_keys=True))
		return 2
if __name__ == "__main__":
	sys.exit(main())
