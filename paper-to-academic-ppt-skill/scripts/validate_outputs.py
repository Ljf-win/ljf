#!/usr/bin/env python3
"""Validate actual deck/evidence/render/result artifacts without certifying unreviewed science."""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import math
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.enum.text import MSO_AUTO_SIZE

from paper_index import normalize_for_match, compact_for_match
from deck_styles import inherited_font_size_pt
from native_visuals import native_value_audit_text, validate_native_visual

NUMBER_RE = re.compile(
    # Final look-ahead accepts units such as '%' where \b would fail after a symbol.
    r"(?<![A-Za-z_])(?P<value>[+\-−]?\d+(?:\.\d+)?(?:[eE][+\-]?\d+)?)(?P<unit>\s*(?:%|ppm|ppb|k?Pa|MPa|GPa|m?eV|keV|MeV|GeV|K|°C|nm|µm|μm|mm|cm|km|ms|ns|ps|s|min|h|Hz|kHz|MHz|GHz|mA|kV|mV|V|W|kW|MW|J|kJ|mol|mmol|M|mM|µM|μM))?(?![A-Za-z0-9_])",
    re.UNICODE,
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class Checks:
    def __init__(self):
        self.rows = []

    def add(self, check_id: str, status: str, detail, blocking: bool = True):
        assert status in {"pass", "warning", "fail", "not_run"}
        self.rows.append({"check_id": check_id, "status": status, "detail": detail, "blocking_if_failed": blocking})

    @property
    def failed(self):
        return [row["check_id"] for row in self.rows if row["status"] == "fail" and row["blocking_if_failed"]]

    @property
    def warnings(self):
        return [row["check_id"] for row in self.rows if row["status"] == "warning"]


def numeric_tokens(text: str) -> list[str]:
    values = []
    for match in NUMBER_RE.finditer(unicodedata.normalize("NFKC", text or "")):
        values.append((match.group("value") + (match.group("unit") or "")).replace("−", "-").replace(" ", ""))
    return values


def context_value(token: str) -> str:
    match = NUMBER_RE.search(token)
    return match.group("value").replace("−", "-") if match else token


def normalize_numeric_text(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").replace("−", "-").replace(" ", "")


def load_paper_indices(paths: list[str]) -> list[dict]:
    records = []
    for raw in paths or []:
        path = Path(raw).resolve()
        if path.is_dir():
            path = path / "index.json"
        if path.is_file():
            records.append({"path": path, "data": read_json(path)})
    return records


def evidence_page_text(evidence: dict, indices: list[dict]) -> tuple[str | None, str]:
    source = str(Path(evidence.get("source_path", "")).resolve())
    for record in indices:
        data = record["data"]
        indexed_source = str(Path(data.get("source", {}).get("path", "")).resolve())
        evidence_hash = evidence.get("source_sha256")
        index_hash = data.get("source", {}).get("sha256")
        if source != indexed_source and not (evidence_hash and index_hash and evidence_hash == index_hash):
            continue
        page = next((p for p in data.get("pages", []) if p.get("page_number") == evidence.get("pdf_page")), None)
        if not page:
            return None, "indexed source found but PDF page not found"
        text_path = Path(page.get("text_path", ""))
        if not text_path.is_file():
            text_path = record["path"].parent / "text" / f"page_{evidence['pdf_page']:04d}.txt"
        if not text_path.is_file():
            return None, "indexed page text missing"
        return text_path.read_text(encoding="utf-8"), "matched_index"
    path = Path(source)
    if path.is_file() and path.suffix.lower() != ".pdf":
        return path.read_text(encoding="utf-8"), "plain_text_source_no_pdf_index"
    if path.suffix.lower() == ".pdf":
        return None, "no matching paper index supplied"
    return None, "source file missing"


def record_numeric_audits(text: str, claims: list[dict], slide_number: int, object_kind: str,
                          audits: list[dict], warnings: list[str]) -> None:
    """Audit visible text as well as the canonical claim statement."""
    if not text or not claims:
        return
    claim_ids = [claim.get("claim_id") for claim in claims]
    for token in numeric_tokens(text):
        value = context_value(token)
        parsed = NUMBER_RE.search(token)
        explicit_unit = (parsed.group("unit") or "").replace(" ", "") if parsed else ""
        required_source_token = value + explicit_unit
        found = any(required_source_token in normalize_numeric_text(" ".join(str(e.get("exact_quote", "")) for e in claim.get("evidence", []))) for claim in claims)
        derived = any(claim.get("transformation") in {"calculated", "interpretation"} for claim in claims)
        status = "matched_source_quote" if found else ("declared_derived_value" if derived else "requires_manual_numeric_check")
        calculations = [claim.get("calculation") for claim in claims if claim.get("calculation")]
        audits.append({
            "slide_number": slide_number, "claim_ids": claim_ids, "visible_object": object_kind,
            "statement": text, "token": token, "status": status,
            "transformation": claims[0].get("transformation", "verbatim") if len(claims) == 1 else "multiple",
            "calculation": calculations[0] if len(calculations) == 1 else calculations,
        })
        if not found and not derived:
            warnings.append(f"S{slide_number:02d}/{'+'.join(filter(None, claim_ids))}/{object_kind}: numeric token {token!r} not visible in attached quote; verify value, sign, precision, unit and condition")


FIGTAB_REF_RE = re.compile(r"\b(figs?\.?|figures?|tables?)\s*(\d+(?:\s*[,&]\s*\d+)*)", re.IGNORECASE)


def _referenced_figtab(text: str) -> set[tuple[str, str]]:
    """Return {(kind, number)} referenced in visible text, kind in {'figure','table'}."""
    out = set()
    for match in FIGTAB_REF_RE.finditer(text or ""):
        word = match.group(1).lower()
        kind = "table" if word.startswith("tab") else "figure"
        for number in re.split(r"[,&]", match.group(2)):
            number = number.strip()
            if number:
                out.add((kind, number))
    return out


def _indexed_figtab(indices: list[dict]) -> set[tuple[str, str]]:
    """Return every figure/table number the paper index actually located."""
    out = set()
    for index in indices:
        data = index.get("data", index) if isinstance(index, dict) else index
        for page in (data.get("pages", []) or []):
            for caption in page.get("caption_candidates", []):
                kind = str(caption.get("kind", "")).lower()
                if "table" in kind:
                    kind = "table"
                elif "figure" in kind or "fig" in kind:
                    kind = "figure"
                else:
                    continue
                number = str(caption.get("number", "")).strip()
                if number:
                    out.add((kind, number))
    return out


def validate_evidence(plan: dict, indices: list[dict], checks: Checks) -> list[dict]:
    errors = []
    warnings = []
    audits = []
    seen_claims = Counter()
    seen_evidence_ids = Counter()
    for number, slide in enumerate(plan["slides"], 1):
        visual = slide.get("visual") or {}
        visual_source_id = visual.get("source_id") if visual.get("kind", "none") != "none" else None
        evidence_ids_on_slide = set()
        for claim in slide.get("claims", []):
            claim_id = claim.get("claim_id")
            seen_claims[claim_id] += 1
            statement = claim.get("statement", "")
            evidence_items = claim.get("evidence", [])
            record_numeric_audits(statement, [claim], number, "claim_statement", audits, warnings)
            for evidence in evidence_items:
                evidence_id = evidence.get("source_id")
                if evidence_id:
                    seen_evidence_ids[evidence_id] += 1
                    evidence_ids_on_slide.add(evidence_id)
                for key in ("source_path", "pdf_page", "locator", "exact_quote"):
                    if evidence.get(key) in (None, ""):
                        errors.append(f"S{number:02d}/{claim_id}: evidence missing {key}")
                source_path = Path(str(evidence.get("source_path", "")))
                if source_path and not source_path.is_file():
                    errors.append(f"S{number:02d}/{claim_id}: source file not found: {source_path}")
                    continue
                if evidence.get("source_sha256") and source_path.is_file():
                    actual = sha256_file(source_path)
                    if evidence["source_sha256"] != actual:
                        errors.append(f"S{number:02d}/{claim_id}: source_sha256 does not match original file")
                page_text, origin = evidence_page_text(evidence, indices)
                quote = str(evidence.get("exact_quote", ""))
                if page_text is None:
                    warnings.append(f"S{number:02d}/{claim_id}: {origin}; exact quote could not be mechanically replayed")
                elif compact_for_match(quote) not in compact_for_match(page_text):
                    errors.append(f"S{number:02d}/{claim_id}: exact_quote is not a substring of the cited source page after whitespace/ligature normalization")
                if origin == "matched_index" and evidence.get("extraction", "pdf_text") not in {"pdf_text", "pdftotext", "ocr"}:
                    warnings.append(f"S{number:02d}/{claim_id}: extraction={evidence.get('extraction')}; visually transcribed labels require image review")
                if claim.get("status") in {"inferred", "uncertain"} and not slide.get("uncertainty"):
                    warnings.append(f"S{number:02d}/{claim_id}: inferred/uncertain claim has no page-specific limitation")
                locator = str(evidence.get("locator", ""))
                if evidence.get("support") == "caption_only" and claim.get("transformation", "verbatim") == "verbatim":
                    warnings.append(f"S{number:02d}/{claim_id}: caption-only support at {locator}; do not generalize beyond the caption")
        claim_lookup = {claim.get("claim_id"): claim for claim in slide.get("claims", [])}
        if slide.get("claims"):
            # Titles/takeaways are visible claims too, but source footers are intentionally excluded.
            record_numeric_audits(slide.get("title", ""), slide["claims"], number, "title", audits, warnings)
            record_numeric_audits(slide.get("takeaway", ""), slide["claims"], number, "takeaway", audits, warnings)
        for bullet in slide.get("bullets", []):
            bound_claims = [claim_lookup[cid] for cid in bullet.get("claim_ids", []) if cid in claim_lookup]
            record_numeric_audits(bullet.get("text", ""), bound_claims, number, "bullet", audits, warnings)
        if visual_source_id and visual_source_id not in evidence_ids_on_slide:
            errors.append(f"S{number:02d}: visual.source_id {visual_source_id!r} is not attached to a claim on the same slide")
        if visual.get("kind", "none") != "none":
            kind = visual.get("kind")
            if kind in {"native_table", "native_chart"}:
                for error in validate_native_visual(visual):
                    errors.append(f"S{number:02d}: {error}")
                bound_claims = [claim for claim in slide.get("claims", [])
                                if any(e.get("source_id") == visual_source_id for e in claim.get("evidence", []))]
                audit_start = len(audits)
                record_numeric_audits(native_value_audit_text(visual), bound_claims, number, kind, audits, warnings)
                native_audits = audits[audit_start:]
                unresolved_native = [row for row in native_audits if row["status"] == "requires_manual_numeric_check"]
                if unresolved_native:
                    errors.append(f"S{number:02d}: {kind} contains numeric value(s) absent from its bound source quote(s): "
                                  + ", ".join(row["token"] for row in unresolved_native))
                for row in native_audits:
                    if row["status"] == "declared_derived_value":
                        valid_derivation = any(claim.get("transformation") == "calculated" and str(claim.get("calculation") or "").strip()
                                               for claim in bound_claims)
                        if not valid_derivation:
                            errors.append(f"S{number:02d}: {kind} derived value {row['token']!r} needs a calculated claim with an explicit calculation")
                        else:
                            warnings.append(f"S{number:02d}: independently recompute native derived value {row['token']!r} from the declared calculation before delivery")
            else:
                image_path = Path(visual.get("path", ""))
                if not image_path.is_file():
                    errors.append(f"S{number:02d}: visual file missing: {image_path}")
            if not visual.get("role"):
                errors.append(f"S{number:02d}: visual role is missing; schematic/data distinction is required")
        for bullet in slide.get("bullets", []):
            if not bullet.get("claim_ids") and slide.get("claims") and slide.get("action") != "retain":
                errors.append(f"S{number:02d}: unbound bullet: {bullet.get('text', '')[:60]}")
    duplicate_claims = [key for key, value in seen_claims.items() if key and value > 1]
    if duplicate_claims:
        warnings.append(f"claim_id values are reused across slides; use slide-qualified IDs for unambiguous linkage: {duplicate_claims}")
    if indices:
        indexed = _indexed_figtab(indices)
        referenced = set()
        for slide in plan["slides"]:
            for text in (slide.get("title", ""), slide.get("takeaway", "")):
                referenced |= _referenced_figtab(text)
            for bullet in slide.get("bullets", []):
                referenced |= _referenced_figtab(bullet.get("text", ""))
            for claim in slide.get("claims", []):
                referenced |= _referenced_figtab(claim.get("statement", ""))
        unmatched = sorted(referenced - indexed)
        if unmatched:
            warnings.append(f"figure/table references not located in the paper index; verify the number or bind the actual caption: {unmatched}")
    if errors:
        checks.add("evidence_integrity", "fail", errors)
    else:
        checks.add("evidence_integrity", "pass", "Every claim has required locators and all replayable exact quotes match")
    if warnings:
        checks.add("evidence_manual_review", "warning", warnings)
    else:
        checks.add("evidence_manual_review", "pass", "No automated evidence warnings; this does not replace scientific reading")
    if audits:
        unresolved = [row for row in audits if row["status"] == "requires_manual_numeric_check"]
        checks.add("numeric_unit_audit", "warning" if unresolved else "pass", {
            "total_tokens": len(audits), "manual_checks_required": len(unresolved), "audit": audits,
        })
    else:
        checks.add("numeric_unit_audit", "pass", "No numeric claim tokens detected by the audit")
    return audits


def text_width_units(text: str) -> float:
    units = 0.0
    for char in text:
        if char == "\t":
            units += 2.0
        elif char.isspace():
            units += 0.28
        elif unicodedata.east_asian_width(char) in {"W", "F"}:
            units += 1.0
        elif char.isupper():
            units += 0.62
        elif char.isdigit():
            units += 0.55
        else:
            units += 0.51
    return units


def estimated_text_height(slide, shape) -> tuple[float, float, float]:
    frame = shape.text_frame
    width_points = max(12.0, (shape.width - frame.margin_left - frame.margin_right) / 12700.0)
    required_points = (frame.margin_top + frame.margin_bottom) / 12700.0
    max_font = 0.0
    for paragraph in frame.paragraphs:
        size = next((run.font.size.pt for run in paragraph.runs if run.font.size is not None), None)
        if size is None:
            size = inherited_font_size_pt(slide, shape, paragraph, default=18.0)
        max_font = max(max_font, size)
        text_lines = paragraph.text.splitlines() or [""]
        line_count = 0
        for text in text_lines:
            line_count += max(1, math.ceil(text_width_units(text) * size / width_points))
        line_spacing = paragraph.line_spacing if isinstance(paragraph.line_spacing, float) else 1.15
        required_points += line_count * size * max(1.1, line_spacing)
        if paragraph.space_after is not None:
            required_points += paragraph.space_after.pt
        if paragraph.space_before is not None:
            required_points += paragraph.space_before.pt
    available_points = shape.height / 12700.0
    return required_points, available_points, max_font


def visible_text(slide) -> str:
    return "\n".join(shape.text for shape in slide.shapes if getattr(shape, "has_text_frame", False) and shape.text).strip()


def validate_pptx(plan: dict, pptx_path: Path, checks: Checks) -> dict:
    prs = Presentation(str(pptx_path))
    expected = plan["deck"]["slide_count"]
    if len(prs.slides) != expected:
        checks.add("slide_count", "fail", {"actual": len(prs.slides), "required": expected})
    else:
        checks.add("slide_count", "pass", expected)
    base = plan["deck"].get("starting_deck") or plan["deck"].get("template")
    if base:
        base_prs = Presentation(base)
        checks.add("master_layout_preservation", "pass" if len(base_prs.slide_masters) == len(prs.slide_masters) and len(base_prs.slide_layouts) == len(prs.slide_layouts) else "fail",
                   {"base_masters": len(base_prs.slide_masters), "output_masters": len(prs.slide_masters),
                    "base_layouts": len(base_prs.slide_layouts), "output_layouts": len(prs.slide_layouts)})
    else:
        checks.add("master_layout_preservation", "warning", "Explicit no-template example; not valid when task.md mandates a template")
    note_issues = []
    native_issues = []
    native_expected = 0
    annotation_overlaps = []
    geometry = []
    layout_warnings = []
    for number, slide in enumerate(prs.slides, 1):
        plan_slide = plan["slides"][number - 1]
        visual_spec = plan_slide.get("visual") or {}
        if visual_spec.get("kind") in {"native_table", "native_chart"}:
            native_expected += 1
            expected_name = "Evidence_Native_Table" if visual_spec["kind"] == "native_table" else "Evidence_Native_Chart"
            shape = next((item for item in slide.shapes if item.name == expected_name), None)
            if shape is None:
                native_issues.append({"slide": number, "issue": "native object missing after save/reopen"})
            elif visual_spec["kind"] == "native_table":
                if not getattr(shape, "has_table", False):
                    native_issues.append({"slide": number, "issue": "expected native table is not a table"})
                else:
                    expected_cells = list(visual_spec.get("columns") or []) + [str(v) for row in visual_spec.get("rows") or [] for v in row]
                    actual_cells = [cell.text for row in shape.table.rows for cell in row.cells]
                    if actual_cells != expected_cells:
                        native_issues.append({"slide": number, "issue": "native table cells differ from plan", "expected": expected_cells, "actual": actual_cells})
            else:
                if not getattr(shape, "has_chart", False):
                    native_issues.append({"slide": number, "issue": "expected native chart is not a chart"})
                else:
                    actual_series = [list(series.values) for series in shape.chart.series]
                    expected_series = [item["values"] for item in visual_spec.get("series") or []]
                    if len(actual_series) != len(expected_series) or any(len(a) != len(e) or any(not math.isclose(float(x), float(y), rel_tol=0, abs_tol=1e-12) for x, y in zip(a, e)) for a, e in zip(actual_series, expected_series)):
                        native_issues.append({"slide": number, "issue": "native chart series differ from plan", "expected": expected_series, "actual": actual_series})
        notes = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide and slide.notes_slide.notes_text_frame else ""
        page_text = visible_text(slide)
        if len(notes.strip()) < 40 or "[Talk track" not in notes:
            note_issues.append(f"S{number:02d}: notes absent/too short or missing structured talk track")
        else:
            plan_slide = plan["slides"][number - 1]
            talk = str((plan_slide.get("speaker_notes") or {}).get("talk_track", ""))
            bullets = " ".join(b["text"] for b in plan_slide.get("bullets", []))
            if talk.strip() and bullets.strip():
                ratio = difflib.SequenceMatcher(None, normalize_for_match(talk), normalize_for_match(bullets)).ratio()
                if ratio > 0.88:
                    note_issues.append(f"S{number:02d}: talk track appears to repeat visible bullets (similarity={ratio:.2f})")
        for shape in slide.shapes:
            left, top, width, height = (int(getattr(shape, attr, 0) or 0) for attr in ("left", "top", "width", "height"))
            has_content = ((getattr(shape, "has_text_frame", False) and bool(shape.text.strip()))
                           or shape.shape_type == MSO_SHAPE_TYPE.PICTURE
                           or getattr(shape, "has_chart", False) or getattr(shape, "has_table", False))
            if has_content and (left < -12700 or top < -12700 or left + width > prs.slide_width + 12700 or top + height > prs.slide_height + 12700):
                geometry.append({"slide": number, "shape": shape.name, "issue": "out_of_bounds", "box_emu": [left, top, width, height]})
            if getattr(shape, "has_text_frame", False) and shape.text.strip():
                required, available, max_font = estimated_text_height(slide, shape)
                if required > available + 8:
                    geometry.append({"slide": number, "shape": shape.name, "issue": "possible_text_overflow_estimate",
                                     "estimated_required_points": round(required, 1), "available_points": round(available, 1)})
                if shape.name.startswith("Evidence_Source_Note") and text_width_units(shape.text) * max_font > (shape.width / 12700.0) * 1.05:
                    geometry.append({"slide": number, "shape": shape.name, "issue": "source_note_exceeds_single_line_estimate"})
                if shape.name in {"Editable_Body"} and max_font and max_font < 18:
                    geometry.append({"slide": number, "shape": shape.name, "issue": "body_font_below_18pt", "font_pt": max_font})
        # Check only content-bearing slide shapes; decorative/background groups are not flagged.
        content_shapes = [shape for shape in slide.shapes if ((getattr(shape, "has_text_frame", False) and shape.text.strip())
                          or shape.shape_type == MSO_SHAPE_TYPE.PICTURE
                          or getattr(shape, "has_chart", False) or getattr(shape, "has_table", False))]
        for i, first in enumerate(content_shapes):
            for second in content_shapes[i + 1:]:
                if first == slide.shapes.title or second == slide.shapes.title:
                    continue
                ax0, ay0, ax1, ay1 = first.left, first.top, first.left + first.width, first.top + first.height
                bx0, by0, bx1, by1 = second.left, second.top, second.left + second.width, second.top + second.height
                overlap = max(0, min(ax1, bx1) - max(ax0, bx0)) * max(0, min(ay1, by1) - max(ay0, by0))
                smaller = max(1, min(first.width * first.height, second.width * second.height))
                if overlap / smaller > 0.35:
                    layout_warnings.append({"slide": number, "first": first.name, "second": second.name,
                                            "overlap_fraction_of_smaller": round(overlap / smaller, 2)})
        caption = next((shape for shape in slide.shapes if shape.name == "Evidence_Visual_Caption"), None)
        source_note = next((shape for shape in slide.shapes if shape.name == "Evidence_Source_Note"), None)
        if caption is not None and source_note is not None:
            overlap_width = max(0, min(caption.left + caption.width, source_note.left + source_note.width) - max(caption.left, source_note.left))
            overlap_height = max(0, min(caption.top + caption.height, source_note.top + source_note.height) - max(caption.top, source_note.top))
            if overlap_width and overlap_height:
                annotation_overlaps.append({"slide": number, "caption_box": [caption.left, caption.top, caption.width, caption.height],
                                            "source_note_box": [source_note.left, source_note.top, source_note.width, source_note.height]})
    if native_expected:
        checks.add("native_visual_data_round_trip", "fail" if native_issues else "pass",
                   native_issues or f"{native_expected} native table/chart object(s) retained their planned cells/series after save/reopen")
    if annotation_overlaps:
        checks.add("evidence_annotation_overlap", "fail", annotation_overlaps)
    else:
        checks.add("evidence_annotation_overlap", "pass", "Visual captions and source notes occupy disjoint boxes")
    if note_issues:
        checks.add("speaker_notes", "fail", note_issues)
    else:
        checks.add("speaker_notes", "pass", "Every slide has structured notes; talk tracks are not detected as bullet duplicates")
    if geometry:
        checks.add("object_geometry_text_fit", "warning", geometry)
    else:
        checks.add("object_geometry_text_fit", "pass", "No out-of-bounds content or estimated text overflow")
    if layout_warnings:
        checks.add("possible_shape_overlap", "warning", layout_warnings)
    else:
        checks.add("possible_shape_overlap", "pass", "No content-shape overlap above heuristic threshold")
    return {"slide_count": len(prs.slides), "notes_characters": [len(slide.notes_slide.notes_text_frame.text) for slide in prs.slides]}


def validate_render(pptx_path: Path, pdf_path: Path, png_dir: Path, output: Path, expected_pages: int, checks: Checks) -> dict:
    manifest_path = output / "rendered" / "render_manifest.json"
    if not manifest_path.is_file():
        checks.add("real_render_manifest", "fail", f"Missing {manifest_path}")
        return {}
    manifest = read_json(manifest_path)
    current_hash = sha256_file(pptx_path)
    if manifest.get("status") != "rendered" or manifest.get("source_pptx_sha256") != current_hash:
        checks.add("real_render_manifest", "fail", "Render manifest is failed or belongs to a different PPTX")
    else:
        checks.add("real_render_manifest", "pass", "PDF/PNG were generated from the current PPTX")
    if not pdf_path.is_file() or sha256_file(pdf_path) != manifest.get("pdf_sha256"):
        checks.add("rendered_pdf", "fail", "PDF missing or hash differs from render manifest")
    else:
        page_count = None
        verifier = None
        parser_error = None
        try:
            import fitz
            doc = fitz.open(pdf_path)
            page_count = doc.page_count
            doc.close()
            verifier = "PyMuPDF"
        except Exception as exc:
            parser_error = f"{type(exc).__name__}: {exc}"
            if isinstance(manifest.get("pdfinfo_page_count"), int):
                page_count = manifest["pdfinfo_page_count"]
                verifier = "pdfinfo_in_render_manifest"
        if page_count is not None:
            checks.add("rendered_pdf_page_count", "pass" if page_count == expected_pages else "fail",
                       {"actual": page_count, "expected": expected_pages, "verifier": verifier, "primary_parser": parser_error})
        else:
            checks.add("rendered_pdf_page_count", "warning",
                       {"reason": "No PyMuPDF or pdfinfo page count available; PDF hash and PNG count remain separately checked", "primary_parser": parser_error})
    images = sorted(png_dir.glob("slide_[0-9][0-9][0-9].png"))
    if len(images) != expected_pages:
        checks.add("rendered_png_count", "fail", {"actual": len(images), "expected": expected_pages})
    else:
        checks.add("rendered_png_count", "pass", len(images))
    blank = []
    dimensions = []
    try:
        from PIL import Image, ImageStat
        for number, path in enumerate(images, 1):
            with Image.open(path) as image:
                gray = image.convert("L")
                stat = ImageStat.Stat(gray)
                dimensions.append(image.size)
                if stat.stddev[0] < 0.8:
                    blank.append({"slide": number, "stddev": stat.stddev[0]})
        if blank:
            checks.add("nonblank_previews", "fail", blank)
        else:
            checks.add("nonblank_previews", "pass", "All rendered PNGs contain nontrivial pixels")
        if len(set(dimensions)) > 1:
            checks.add("preview_dimensions", "warning", "PNG dimensions differ across slides; inspect page geometry")
        else:
            checks.add("preview_dimensions", "pass", dimensions[0] if dimensions else None)
    except ImportError:
        checks.add("nonblank_previews", "not_run", "Pillow unavailable")
    substitutions = manifest.get("font_substitution_candidates") or []
    if substitutions:
        checks.add("font_resolution_visual_check", "warning", {"candidates": substitutions, "details": manifest.get("font_discovery")})
    else:
        checks.add("font_resolution_visual_check", "pass", "No fontconfig substitution candidate detected; glyph appearance still needs preview inspection")
    return manifest


def validate_visual_review(output: Path, expected: int, deck_sha256: str, checks: Checks) -> None:
    path = output / "visual_review.json"
    if not path.is_file():
        checks.add("rendered_visual_review", "warning", "visual_review.json absent; actual PNGs exist but no image-level review was recorded")
        return
    review = read_json(path)
    pages = review.get("reviewed_pages") or []
    observations = review.get("page_observations") or []
    observed_slides = [row.get("slide") for row in observations if isinstance(row, dict)]
    observations_complete = (len(observations) == expected and set(observed_slides) == set(range(1, expected + 1))
                             and all(str(row.get("observation", "")).strip() for row in observations if isinstance(row, dict)))
    hash_matches = review.get("deck_sha256") == deck_sha256
    complete = (review.get("actually_viewed") is True and sorted(pages) == list(range(1, expected + 1))
                and bool(review.get("method")) and observations_complete and hash_matches)
    if complete:
        checks.add("rendered_visual_review", "pass", {"pages": pages, "method": review["method"], "issues": review.get("issues", []),
                                                       "deck_sha256": deck_sha256, "page_observations": len(observations)})
    else:
        status = "fail" if review.get("deck_sha256") and not hash_matches else "warning"
        checks.add("rendered_visual_review", status, {
            "reason": "Review must cover every page, include one observation per page, and bind the current deck hash",
            "pages": pages, "expected_pages": list(range(1, expected + 1)),
            "page_observations_complete": observations_complete, "deck_hash_matches": hash_matches,
        })


def validate_result_contract(result_path: Path, work: Path, checks: Checks) -> None:
    result = read_json(result_path)
    manifest = read_json(work / "input_manifest.json")
    expected = set(manifest.get("contract_field_names") or []) | {"case_id", "status", "sources", "uncertainty", "change_records"}
    missing = sorted(expected - set(result))
    wrong_case = result.get("case_id") != manifest.get("case_id")
    checks.add("result_original_contract", "fail" if missing or wrong_case else "pass", {
        "missing_fields": missing, "case_id_matches": not wrong_case,
        "status": result.get("status"), "contract_field_extraction": manifest.get("contract_field_extraction"),
    })


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", default="/app/work/slide_plan.json")
    parser.add_argument("--paper-index", action="append", default=[], help="index.json or directory; repeat for multiple sources")
    parser.add_argument("--pptx", default="/app/output/presentation.pptx")
    parser.add_argument("--pdf", default="/app/output/rendered/presentation.pdf")
    parser.add_argument("--png-dir", default="/app/output/rendered/png")
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--result")
    parser.add_argument("--require-result", action="store_true")
    parser.add_argument("--evidence-only", action="store_true", help="Run before deck construction; writes evidence_precheck.json only")
    args = parser.parse_args()
    output = Path(args.output).resolve()
    work = Path(args.work).resolve()
    checks = Checks()
    try:
        plan = read_json(Path(args.plan).resolve())
        indices = load_paper_indices(args.paper_index)
        pptx = Path(args.pptx).resolve()
        pdf = Path(args.pdf).resolve()
        if args.paper_index and not indices:
            checks.add("paper_indices", "fail", "Supplied index paths could not be read")
        audits = validate_evidence(plan, indices, checks)
        if args.evidence_only:
            failed = checks.failed
            warnings = checks.warnings
            status = "failed" if failed else ("pass_with_warnings" if warnings else "pass")
            report = {
                "schema_version": "evidence-precheck/v1", "status": status,
                "case_id": plan["deck"].get("case_id"), "failed_checks": failed,
                "warning_checks": warnings, "checks": checks.rows, "numeric_audit": audits,
                "scope": "Plan/source checks only; no editable deck, render, or final scientific certification",
            }
            write_json(output / "evidence_precheck.json", report)
            write_json(output / "numeric_audit.json", {"case_id": plan["deck"].get("case_id"), "audit": audits})
            print(json.dumps({"status": status, "failed_checks": failed, "warning_checks": warnings,
                              "report": str(output / "evidence_precheck.json")}, ensure_ascii=False, indent=2))
            return 1 if failed else 0
        deck_summary = validate_pptx(plan, pptx, checks) if pptx.is_file() else {}
        if not pptx.is_file():
            checks.add("editable_pptx", "fail", f"Missing {pptx}")
        else:
            checks.add("editable_pptx", "pass", "PPTX reopened by python-pptx and remains an editable Office package")
        render_manifest = validate_render(pptx, pdf, Path(args.png_dir).resolve(), output, plan["deck"]["slide_count"], checks)
        validate_visual_review(output, plan["deck"]["slide_count"], sha256_file(pptx) if pptx.is_file() else "", checks)
        result_path = Path(args.result).resolve() if args.result else output / "result.json"
        if args.require_result:
            if result_path.is_file():
                validate_result_contract(result_path, work, checks)
            else:
                checks.add("result_original_contract", "fail", f"Missing {result_path}")
        failed = checks.failed
        warnings = checks.warnings
        status = "failed" if failed else ("pass_with_warnings" if warnings else "pass")
        report = {
            "schema_version": "deck-output-qa/v1", "status": status,
            "case_id": plan["deck"].get("case_id"), "failed_checks": failed, "warning_checks": warnings,
            "checks": checks.rows, "deck": deck_summary, "numeric_audit": audits,
            "render_manifest_status": render_manifest.get("status") if render_manifest else None,
            "scope": "Mechanical and recorded visual checks; automated checks alone do not certify scientific correctness or presentation quality",
        }
        write_json(output / "qa_report.json", report)
        write_json(output / "numeric_audit.json", {"case_id": plan["deck"].get("case_id"), "audit": audits})
        print(json.dumps({"status": status, "failed_checks": failed, "warning_checks": warnings, "report": str(output / "qa_report.json")}, ensure_ascii=False, indent=2))
        return 1 if failed else 0
    except Exception as exc:
        failure = {"schema_version": "deck-output-qa/v1", "status": "failed", "error": f"{type(exc).__name__}: {exc}"}
        write_json(output / "qa_report.json", failure)
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
