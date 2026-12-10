#!/usr/bin/env python3
"""Build an editable, source-mapped PPTX from an Agent-authored slide plan.

The Agent supplies scientific judgments and evidence. This program preserves the
actual supplied master/layouts, writes speaker notes, and emits auditable text
artifacts. It does not contain or generate answers for any fixed benchmark case.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.enum.text import MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

from deck_styles import inherited_font_size_pt
from native_visuals import add_native_visual, validate_native_visual

REQUIRED_EVIDENCE = ("source_path", "pdf_page", "locator", "exact_quote")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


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


def inches(value: float):
    return Inches(float(value))


def shape_box(shape, slide_width: int, slide_height: int) -> dict:
    values = []
    for attr, fallback in (("left", 0), ("top", 0), ("width", 0), ("height", 0)):
        value = getattr(shape, attr, None)
        values.append(int(value if value is not None else fallback))
    return {
        "left": values[0], "top": values[1], "width": values[2], "height": values[3],
        "within_slide": values[0] >= 0 and values[1] >= 0 and values[0] + values[2] <= slide_width and values[1] + values[3] <= slide_height,
    }


def placeholder_records(prs: Presentation) -> list[dict]:
    records = []
    for index, layout in enumerate(prs.slide_layouts):
        placeholders = []
        for shape in layout.placeholders:
            try:
                kind = str(shape.placeholder_format.type)
            except (ValueError, AttributeError):
                kind = "unknown"
            placeholders.append({"index": shape.placeholder_format.idx, "name": shape.name, "type": kind})
        records.append({"layout_index": index, "layout_name": layout.name, "placeholders": placeholders})
    return records


def delete_slide_at(prs: Presentation, index: int) -> None:
    """Remove a slide relationship, retaining all shared masters/layouts."""
    slide_id = prs.slides._sldIdLst[index]
    relationship_id = slide_id.rId
    prs.slides._sldIdLst.remove(slide_id)
    prs.part.drop_rel(relationship_id)


def is_footer(shape) -> bool:
    try:
        return shape.placeholder_format.type in {
            PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.DATE, PP_PLACEHOLDER.SLIDE_NUMBER,
        }
    except (ValueError, AttributeError):
        return False


def is_title(shape) -> bool:
    try:
        return shape.placeholder_format.type in {
            PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE, PP_PLACEHOLDER.SUBTITLE,
        }
    except (ValueError, AttributeError):
        return False


def body_placeholder(slide):
    candidates = []
    for shape in slide.placeholders:
        if is_title(shape) or is_footer(shape) or not getattr(shape, "has_text_frame", False):
            continue
        try:
            if shape.placeholder_format.type == PP_PLACEHOLDER.SUBTITLE:
                continue
        except (ValueError, AttributeError):
            pass
        area = int(shape.width or 0) * int(shape.height or 0)
        candidates.append((area, shape))
    return max(candidates, key=lambda pair: pair[0])[1] if candidates else None


def subtitle_placeholder(slide):
    for shape in slide.placeholders:
        try:
            if shape.placeholder_format.type == PP_PLACEHOLDER.SUBTITLE:
                return shape
        except (ValueError, AttributeError):
            pass
    return None


def apply_bullet(paragraph, enabled: bool = True) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    for tag in ("a:buNone", "a:buChar", "a:buAutoNum"):
        for element in list(ppr.findall(tag, ppr.nsmap)):
            ppr.remove(element)
    element = OxmlElement("a:buChar" if enabled else "a:buNone")
    if enabled:
        element.set("char", "•")
    ppr.append(element)


def set_run_size(paragraph, size_pt: float) -> None:
    for run in paragraph.runs:
        run.font.size = Pt(size_pt)
        # Font family, bold theme colors and master styling remain inherited.


def fill_title(slide, title: str, subtitle: str | None, title_size=None, subtitle_size=None) -> None:
    title_shape = slide.shapes.title
    if title_shape is None:
        title_shape = slide.shapes.add_textbox(inches(0.55), inches(0.3), inches(12.2), inches(0.8))
    title_shape.text = title
    if title_shape.has_text_frame:
        title_shape.text_frame.word_wrap = True
        title_shape.text_frame.auto_size = MSO_AUTO_SIZE.NONE
        resolved_title_size = float(title_size) if title_size is not None else inherited_font_size_pt(slide, title_shape, default=28)
        for paragraph in title_shape.text_frame.paragraphs:
            set_run_size(paragraph, resolved_title_size)
    if subtitle:
        subtitle_shape = subtitle_placeholder(slide)
        if subtitle_shape is None and title_shape.top + title_shape.height < inches(1.6):
            subtitle_shape = slide.shapes.add_textbox(inches(0.6), inches(1.13), inches(12.1), inches(0.42))
        if subtitle_shape is not None:
            subtitle_shape.text = subtitle
            resolved_subtitle_size = float(subtitle_size) if subtitle_size is not None else inherited_font_size_pt(slide, subtitle_shape, default=18)
            for paragraph in subtitle_shape.text_frame.paragraphs:
                set_run_size(paragraph, max(18, resolved_subtitle_size))


def set_bullets(shape, bullets: list[dict], font_size: float) -> None:
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.auto_size = MSO_AUTO_SIZE.NONE
    for index, bullet in enumerate(bullets):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.text = bullet["text"].strip()
        paragraph.level = min(int(bullet.get("level", 0)), 2)
        paragraph.space_after = Pt(7)
        paragraph.line_spacing = 1.1
        set_run_size(paragraph, max(18, font_size - paragraph.level))
        apply_bullet(paragraph, True)


def add_picture_contain(slide, image_path: Path, x, y, w, h) -> dict:
    from PIL import Image
    with Image.open(image_path) as image:
        pixel_width, pixel_height = image.size
    if pixel_width <= 0 or pixel_height <= 0:
        raise ValueError(f"Invalid image dimensions: {image_path}")
    box_ratio = float(w) / float(h)
    image_ratio = pixel_width / pixel_height
    if image_ratio >= box_ratio:
        picture_width = w
        picture_height = int(w / image_ratio)
    else:
        picture_height = h
        picture_width = int(h * image_ratio)
    picture_x = int(x + (w - picture_width) / 2)
    picture_y = int(y + (h - picture_height) / 2)
    picture = slide.shapes.add_picture(str(image_path), picture_x, picture_y, picture_width, picture_height)
    return {
        "path": str(image_path), "sha256": sha256_file(image_path),
        "pixel_width": pixel_width, "pixel_height": pixel_height,
        "aspect_ratio": image_ratio, "placed_aspect_ratio": picture_width / picture_height,
        "box": [int(picture_x), int(picture_y), int(picture_width), int(picture_height)],
        "shape_name": picture.name, "fit": "contain_without_content_crop",
    }


def note_text(slide_spec: dict, slide_number: int, total: int) -> str:
    notes = slide_spec.get("speaker_notes") or {}
    claims = slide_spec.get("claims") or []
    parts = [
        f"[Slide {slide_number}/{total}; planned {slide_spec.get('timing_seconds', 'unspecified')} s]",
        "[Talk track — explain, do not read the bullets]\n" + str(notes.get("talk_track", "")).strip(),
        "[Transition]\n" + str(notes.get("transition", "")).strip(),
        "[Emphasis]\n" + str(notes.get("emphasis", "")).strip(),
        "[Q&A backup]\n" + str(notes.get("qa_backup", "")).strip(),
    ]
    evidence_lines = []
    for claim in claims:
        for evidence in claim.get("evidence", []):
            evidence_lines.append(
                f"{claim.get('claim_id')} | {evidence.get('source_path')} | PDF p.{evidence.get('pdf_page')} | "
                f"{evidence.get('locator')} | exact quote: {evidence.get('exact_quote')}"
            )
    parts.append("[Evidence ledger]\n" + ("\n".join(evidence_lines) if evidence_lines else "No empirical claim on this page; see outline/navigation role."))
    uncertainty = slide_spec.get("uncertainty") or []
    parts.append("[Uncertainty and limits]\n" + ("\n".join(uncertainty) if uncertainty else "No additional page-specific limitation was recorded; this does not remove limitations stated in the source."))
    return "\n\n".join(parts).strip() + "\n"


def write_notes(slide, text: str) -> None:
    notes_frame = slide.notes_slide.notes_text_frame
    if notes_frame is None:
        raise RuntimeError("python-pptx notes_text_frame unavailable; install python-pptx>=1.0")
    notes_frame.text = text


def source_note(slide_spec: dict) -> str:
    if slide_spec.get("source_note"):
        return slide_spec["source_note"].strip()
    citations = []
    for claim in slide_spec.get("claims", []):
        if claim.get("status") not in {None, "supported", "inferred", "uncertain"}:
            continue
        for evidence in claim.get("evidence", []):
            citation = f"PDF p.{evidence.get('pdf_page')}, {evidence.get('locator')}"
            if citation not in citations:
                citations.append(citation)
    if citations:
        return "Sources: " + "; ".join(citations[:3]) + ". Full quotes and claim IDs: speaker notes / evidence_map.json."
    return "Navigation page; empirical sources are listed on the corresponding content slides and in evidence_map.json."


def safe_bottom(slide, prs: Presentation) -> int:
    footer_tops = []
    owners = [slide, slide.slide_layout, slide.slide_layout.slide_master]
    bottom_text_threshold = int(prs.slide_height * 0.87)
    for owner in owners:
        for shape in owner.shapes:
            if not shape.top:
                continue
            if is_footer(shape):
                footer_tops.append(int(shape.top))
            elif getattr(shape, "has_text_frame", False) and shape.text.strip() and int(shape.top) >= bottom_text_threshold:
                footer_tops.append(int(shape.top))
    bottom = min(footer_tops) - inches(0.1) if footer_tops else prs.slide_height - inches(0.28)
    return min(bottom, prs.slide_height - inches(0.15))


def add_source_note(slide, text: str, prs: Presentation, top_override_inches=None):
    bottom = safe_bottom(slide, prs)
    height = inches(0.36)
    top = max(inches(0.8), bottom - height)
    if top_override_inches is not None:
        top = inches(float(top_override_inches))
        if top < 0 or top + height > prs.slide_height:
            raise ValueError("source_note_top_inches places the source note outside the slide")
        bottom = top + height
    shape = slide.shapes.add_textbox(inches(0.5), top, prs.slide_width - inches(1.0), height)
    shape.name = "Evidence_Source_Note"
    shape.text = text
    frame = shape.text_frame
    frame.word_wrap = True
    for paragraph in frame.paragraphs:
        set_run_size(paragraph, 10.5)
    return top - inches(0.1)


def normalize_plan(plan: dict) -> list[str]:
    errors = []
    if not isinstance(plan.get("deck"), dict):
        errors.append("Missing deck object")
        return errors
    slides = plan.get("slides")
    if not isinstance(slides, list) or not slides:
        errors.append("slides must be a nonempty list")
        return errors
    expected = plan["deck"].get("slide_count")
    if not isinstance(expected, int) or expected < 1:
        errors.append("deck.slide_count must be the exact positive integer required by task.md")
    elif len(slides) != expected:
        errors.append(f"Plan contains {len(slides)} slide entries but deck.slide_count={expected}")
    identifiers = set()
    for index, slide in enumerate(slides, 1):
        slide.setdefault("slide_id", f"S{index:02d}")
        slide.setdefault("slide_type", "content")
        slide.setdefault("action", "append")
        if slide["slide_id"] in identifiers:
            errors.append(f"Duplicate slide_id: {slide['slide_id']}")
        identifiers.add(slide["slide_id"])
        if not slide.get("title"):
            errors.append(f"{slide['slide_id']}: title is required")
        for font_key in ("title_font_size", "subtitle_font_size", "body_font_size"):
            if slide.get(font_key) is not None and not 18 <= float(slide[font_key]) <= 60:
                errors.append(f"{slide['slide_id']}: {font_key} must stay between 18 and 60 pt")
        if slide["action"] not in {"append", "update", "retain"}:
            errors.append(f"{slide['slide_id']}: invalid action {slide['action']}")
        if slide["action"] in {"update", "retain"} and not isinstance(slide.get("target_slide"), int):
            errors.append(f"{slide['slide_id']}: target_slide is required for {slide['action']}")
        if not isinstance(slide.get("timing_seconds"), (int, float)) or slide["timing_seconds"] <= 0:
            errors.append(f"{slide['slide_id']}: timing_seconds must be positive")
        claims = slide.get("claims") or []
        claim_ids = set()
        for claim in claims:
            cid = claim.get("claim_id")
            if not cid or cid in claim_ids:
                errors.append(f"{slide['slide_id']}: missing/duplicate claim_id {cid}")
            claim_ids.add(cid)
            if not claim.get("statement"):
                errors.append(f"{slide['slide_id']}/{cid}: statement is required")
            evidence_items = claim.get("evidence") or []
            if slide["slide_type"] == "content" and not evidence_items:
                errors.append(f"{slide['slide_id']}/{cid}: content claim needs evidence")
            for evidence in evidence_items:
                for key in REQUIRED_EVIDENCE:
                    if evidence.get(key) in (None, ""):
                        errors.append(f"{slide['slide_id']}/{cid}: evidence missing {key}")
        if slide["slide_type"] == "content" and not claims and slide["action"] != "retain":
            errors.append(f"{slide['slide_id']}: every empirical/content slide needs at least one claim")
        normalized_bullets = []
        for bullet in slide.get("bullets") or []:
            if isinstance(bullet, str):
                bullet = {"text": bullet, "claim_ids": sorted(claim_ids) if len(claim_ids) == 1 else []}
            if not bullet.get("text"):
                errors.append(f"{slide['slide_id']}: empty bullet")
                continue
            referenced = set(bullet.get("claim_ids") or [])
            if claims and not referenced and slide["action"] != "retain":
                errors.append(f"{slide['slide_id']}: bullet has no claim_ids: {bullet['text'][:50]}")
            unknown = referenced - claim_ids
            if unknown:
                errors.append(f"{slide['slide_id']}: unknown claim_ids {sorted(unknown)}")
            bullet["claim_ids"] = sorted(referenced)
            normalized_bullets.append(bullet)
        slide["bullets"] = normalized_bullets
        notes = slide.get("speaker_notes") or {}
        if slide["action"] != "retain":
            if not str(notes.get("talk_track", "")).strip():
                errors.append(f"{slide['slide_id']}: speaker_notes.talk_track is required")
            if not str(notes.get("transition", "")).strip() and index < len(slides):
                errors.append(f"{slide['slide_id']}: transition to the next page is required")
        visual = slide.get("visual")
        if visual and visual.get("kind", "none") != "none":
            kind = visual.get("kind")
            if kind in {"native_table", "native_chart"}:
                for error in validate_native_visual(visual):
                    errors.append(f"{slide['slide_id']}: {error}")
            elif not visual.get("path"):
                errors.append(f"{slide['slide_id']}: visual.path required; do not emit placeholder visuals")
            if not visual.get("role"):
                errors.append(f"{slide['slide_id']}: visual.role required (experimental_data/schematic/method_diagram/table/photo/other)")
    duration = plan["deck"].get("duration_minutes")
    if duration and slides:
        total_seconds = sum(slide.get("timing_seconds", 0) or 0 for slide in slides)
        if total_seconds > float(duration) * 60 + 5:
            errors.append(f"Planned timings {total_seconds}s exceed allotted {duration} minutes")
        plan["deck"]["planned_seconds"] = total_seconds
    return errors


def prepare_presentation(plan: dict, work: Path) -> tuple[Presentation, str, list[dict]]:
    deck = plan["deck"]
    start = deck.get("starting_deck")
    template = deck.get("template")
    base = start or template
    changes = []
    if base:
        path = Path(base).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Supplied deck/template does not exist: {path}")
        prs = Presentation(str(path))
        source_kind = "starting_deck" if start else "template"
    elif deck.get("allow_no_template"):
        prs = Presentation()
        prs.slide_width = inches(deck.get("slide_width_inches", 13.333333))
        prs.slide_height = inches(deck.get("slide_height_inches", 7.5))
        path = None
        source_kind = "plain_fallback_explicit_example_only"
    else:
        raise ValueError("No usable template/starting deck. Do not silently replace a required template; see references/troubleshooting.md")
    if source_kind == "template" and len(prs.slides):
        if deck.get("discard_template_sample_slides"):
            changes.append({"change": f"Discarded {len(prs.slides)} sample slides from template", "reason": "Explicit plan flag; masters and layouts retained"})
            while len(prs.slides):
                delete_slide_at(prs, len(prs.slides) - 1)
        elif any(slide.get("action", "append") == "append" for slide in plan["slides"]):
            raise ValueError("Template already contains slides. Inspect them: use update/retain, or explicitly set discard_template_sample_slides=true only if task.md identifies them as samples")
    return prs, source_kind, [{"time": now(), "base_path": str(path) if path else None, "base_kind": source_kind, "base_sha256": sha256_file(path) if path else None}] + changes


def choose_layout(prs: Presentation, slide_spec: dict):
    if slide_spec.get("layout_index") is not None:
        index = int(slide_spec["layout_index"])
        if not 0 <= index < len(prs.slide_layouts):
            raise ValueError(f"layout_index {index} outside template layouts")
        return prs.slide_layouts[index]
    preferred = slide_spec.get("layout", "text")
    candidates = []
    for layout in prs.slide_layouts:
        body_count = sum(1 for shape in layout.placeholders if not is_title(shape) and not is_footer(shape))
        name = layout.name.lower()
        score = body_count
        if preferred in {"cover", "section"} and ("title" in name or "section" in name):
            score += 3
        if preferred == "two_column" and ("two" in name or "comparison" in name):
            score += 4
        if preferred == "full_visual" and ("picture" in name or "content" in name):
            score += 3
        candidates.append((score, layout))
    return max(candidates, key=lambda pair: pair[0])[1]


def place_slide_content(prs: Presentation, slide, spec: dict, base_has_body: bool) -> dict:
    deck = prs.core_properties
    del deck  # Core properties are intentionally left unchanged.
    slide_width, slide_height = prs.slide_width, prs.slide_height
    layout_kind = spec.get("layout", "two_column" if spec.get("visual") else "text")
    title = spec["title"].strip()
    takeaway = str(spec.get("takeaway", "")).strip()
    fill_title(slide, title, takeaway if layout_kind in {"cover", "section"} else None,
               spec.get("title_font_size"), spec.get("subtitle_font_size"))
    content_bottom = add_source_note(slide, source_note(spec), prs, spec.get("source_note_top_inches"))
    if layout_kind in {"cover", "section"}:
        y = inches(2.05)
    else:
        title_shape = slide.shapes.title
        title_bottom = int(title_shape.top + title_shape.height) if title_shape is not None else inches(1.1)
        y = max(inches(1.38), title_bottom + inches(0.18))
    height = max(inches(1.0), content_bottom - y)
    body = body_placeholder(slide)
    if body is None:
        body = slide.shapes.add_textbox(inches(0.6), y, inches(6.0), height)
        body.name = "Editable_Body"
    body_size = float(spec["body_font_size"]) if spec.get("body_font_size") is not None else inherited_font_size_pt(slide, body, default=20)
    visual_record = None
    visual = spec.get("visual") or {}
    has_visual = visual.get("kind", "none") != "none"
    if has_visual:
        native = visual.get("kind") in {"native_table", "native_chart"}
        image_path = Path(visual["path"]).expanduser().resolve() if not native else None
        if image_path is not None and not image_path.is_file():
            raise FileNotFoundError(f"Visual is missing: {image_path}; omit it and record the limitation instead")
        if layout_kind == "full_visual" or not spec.get("bullets"):
            x, w = inches(0.7), slide_width - inches(1.4)
            visual_y = y + (inches(0.7) if spec.get("bullets") else 0)
            visual_h = max(inches(1.0), content_bottom - visual_y - inches(0.35))
            body.left, body.top, body.width, body.height = x, y, w, inches(0.62)
        else:
            body.left, body.top, body.width, body.height = inches(0.55), y, int(slide_width * 0.43), height - inches(0.25)
            x = int(slide_width * 0.49)
            w = slide_width - x - inches(0.55)
            visual_y = y
            visual_h = max(inches(1.0), content_bottom - y - inches(0.6))
        if native:
            visual_record = add_native_visual(slide, visual, (int(x), int(visual_y), int(w), int(visual_h)))
        else:
            visual_record = add_picture_contain(slide, image_path, int(x), int(visual_y), int(w), int(visual_h))
            visual_record["kind"] = visual.get("kind")
        visual_record["role"] = visual["role"]
        visual_record["source_id"] = visual.get("source_id")
        visual_record["caption"] = visual.get("caption", "")
        caption_text = visual.get("caption", "").strip()
        if caption_text:
            caption_y = min(content_bottom - inches(0.28), visual_y + visual_h + inches(0.03))
            caption = slide.shapes.add_textbox(int(x), int(caption_y), int(w), inches(0.28))
            caption.name = "Evidence_Visual_Caption"
            caption.text = caption_text
            for paragraph in caption.text_frame.paragraphs:
                set_run_size(paragraph, 11)
    else:
        body.left, body.top, body.width, body.height = inches(0.65), y, slide_width - inches(1.3), height - inches(0.2)
    set_bullets(body, spec.get("bullets") or [], body_size)
    notes = note_text(spec, spec["_final_number"], spec["_total_slides"])
    write_notes(slide, notes)
    return {
        "layout_name": slide.slide_layout.name,
        "body_placeholder_used": bool(base_has_body and body),
        "visual": visual_record,
        "notes_characters": len(notes),
        "source_note": source_note(spec),
    }


def export_text_artifacts(plan: dict, output: Path, slide_records: list[dict]) -> None:
    slide_specs = plan["slides"]
    evidence_rows = []
    gold_pages = []
    outline = [f"# {plan['deck'].get('presentation_title', 'Academic presentation')}", "",
               f"Case: `{plan['deck'].get('case_id')}`", "",
               "Generated from the actual runtime slide plan; see evidence_map.json for exact source quotes.", ""]
    notes_document = ["# Speaker notes", "", "These notes are also embedded in the editable PPTX.", ""]
    for number, (spec, built) in enumerate(zip(slide_specs, slide_records), 1):
        source_rows = []
        for claim in spec.get("claims", []):
            for evidence in claim.get("evidence", []):
                row = {
                    "slide_number": number, "slide_id": spec["slide_id"],
                    "claim_id": claim.get("claim_id"), "statement": claim.get("statement"),
                    "claim_status": claim.get("status", "supported"),
                    "transformation": claim.get("transformation", "verbatim"),
                    "calculation": claim.get("calculation"),
                    "source_id": evidence.get("source_id"), "source_path": evidence.get("source_path"),
                    "source_sha256": evidence.get("source_sha256"), "pdf_page": evidence.get("pdf_page"),
                    "printed_page": evidence.get("printed_page"), "section": evidence.get("section"),
                    "locator": evidence.get("locator"), "evidence_type": evidence.get("evidence_type", "text"),
                    "extraction": evidence.get("extraction", "pdf_text"),
                    "exact_quote": evidence.get("exact_quote"),
                    "support": evidence.get("support", "direct"),
                    "visual_path": (built.get("visual") or {}).get("path"),
                    "native_visual_data": ((built.get("visual") or {}).get("data")
                                           if (built.get("visual") or {}).get("source_id") == evidence.get("source_id") else None),
                }
                evidence_rows.append(row)
                source_rows.append(row)
        gold_pages.append({
            "slide_number": number, "slide_id": spec["slide_id"], "action": spec.get("action"),
            "target_starting_slide": spec.get("target_slide"), "intended_takeaway": spec.get("takeaway") or spec.get("title"),
            "visible_bullets": [bullet["text"] for bullet in spec.get("bullets", [])],
            "required_claims": spec.get("claims", []), "visible_source_note": built.get("source_note"),
            "visual": built.get("visual"), "timing_seconds": spec.get("timing_seconds"),
            "uncertainty": spec.get("uncertainty", []), "evidence": source_rows,
            "rendered_png": f"rendered/png/slide_{number:03d}.png",
        })
        outline += [f"## {number}. {spec['title']}", "",
                    f"Takeaway: {spec.get('takeaway', spec['title'])}", "",
                    f"Source: {built.get('source_note')}", ""]
        outline += [f"- {bullet['text']} ({', '.join(bullet.get('claim_ids') or [])})" for bullet in spec.get("bullets", [])]
        outline += ["", f"Timing: {spec.get('timing_seconds')} s; layout: {built.get('layout_name')}", ""]
        notes_document += [f"## {number}. {spec['title']}", "", note_text(spec, number, len(slide_specs))]
    write_json(output / "evidence_map.json", {
        "schema_version": "slide-evidence-map/v1", "case_id": plan["deck"].get("case_id"),
        "page_number_convention": "pdf_page is 1-based physical PDF page; printed_page is retained separately",
        "evidence": evidence_rows,
    })
    with (output / "evidence_map.csv").open("w", encoding="utf-8", newline="") as handle:
        fieldnames = list(evidence_rows[0]) if evidence_rows else ["slide_number", "slide_id", "claim_id", "statement", "source_path", "pdf_page", "locator", "exact_quote"]
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(evidence_rows)
    write_json(output / "page_gold_standard.json", {
        "schema_version": "runtime-page-verification-standard/v1",
        "meaning": "Per-page intended claim and source support generated during this run; not a prepared benchmark answer",
        "pages": gold_pages,
    })
    (output / "outline.md").write_text("\n".join(outline), encoding="utf-8")
    (output / "speaker_notes.md").write_text("\n".join(notes_document), encoding="utf-8")


def command_build(args: argparse.Namespace) -> int:
    plan_path = Path(args.plan).resolve()
    output = Path(args.output).resolve()
    work = Path(args.work).resolve()
    output.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    try:
        plan = read_json(plan_path)
        errors = normalize_plan(plan)
        if errors:
            write_json(work / "slide_plan_errors.json", {"status": "invalid", "errors": errors})
            print("\n".join(errors), file=sys.stderr)
            return 3
        prs, base_kind, changes = prepare_presentation(plan, work)
        layout_record = placeholder_records(prs)
        original_slides = list(prs.slides)
        if any(slide.get("target_slide", 1) < 1 or slide.get("target_slide", 1) > len(original_slides)
               for slide in plan["slides"] if slide.get("action") in {"update", "retain"}):
            raise ValueError("A target_slide refers to a nonexistent original slide")
        built_records = []
        total = len(plan["slides"])
        for number, spec in enumerate(plan["slides"], 1):
            spec["_final_number"], spec["_total_slides"] = number, total
            action = spec.get("action", "append")
            if action == "append":
                slide = prs.slides.add_slide(choose_layout(prs, spec))
            else:
                slide = original_slides[spec["target_slide"] - 1]
            had_body = body_placeholder(slide) is not None
            if action == "retain":
                if spec.get("speaker_notes"):
                    write_notes(slide, note_text(spec, number, total))
                built = {"layout_name": slide.slide_layout.name, "retained_without_visual_rebuild": True,
                         "notes_characters": len(note_text(spec, number, total)), "source_note": source_note(spec)}
            else:
                if action == "update":
                    # Clear title/body placeholder text only. Master art, footer and non-placeholder geometry are retained.
                    for shape in slide.placeholders:
                        if getattr(shape, "has_text_frame", False) and not is_footer(shape):
                            shape.text_frame.clear()
                    changes.append({"time": now(), "slide": spec["target_slide"], "change": "Updated existing slide using its current master/layout", "slide_id": spec["slide_id"]})
                built = place_slide_content(prs, slide, spec, had_body)
            built_records.append(built)
        for target in sorted(set(plan["deck"].get("remove_slide_numbers") or []), reverse=True):
            if not 1 <= target <= len(original_slides):
                raise ValueError(f"remove_slide_numbers contains invalid original slide {target}")
            slide = original_slides[target - 1]
            index = next(index for index, candidate in enumerate(prs.slides) if candidate == slide)
            delete_slide_at(prs, index)
            changes.append({"time": now(), "change": f"Removed original slide {target}", "reason": (plan["deck"].get("removal_reasons") or {}).get(str(target), "Explicit plan removal; see task constraints")})
        if len(prs.slides) != plan["deck"]["slide_count"]:
            raise ValueError(f"Built {len(prs.slides)} slides, required {plan['deck']['slide_count']}; plan actions/removals are inconsistent")
        output_pptx = output / "presentation.pptx"
        prs.save(str(output_pptx))
        # Reopen the actual zip-based Office artifact before declaring the build successful.
        reopened = Presentation(str(output_pptx))
        if len(reopened.slides) != len(prs.slides):
            raise RuntimeError("Saved PPTX slide count changed after reopen")
        export_text_artifacts(plan, output, built_records)
        base_path = plan["deck"].get("starting_deck") or plan["deck"].get("template")
        template_record = {
            "base_kind": base_kind, "base_path": base_path,
            "base_sha256": sha256_file(Path(base_path)) if base_path else None,
            "output_pptx": str(output_pptx), "output_sha256": sha256_file(output_pptx),
            "slide_width_emu": prs.slide_width, "slide_height_emu": prs.slide_height,
            "slide_count": len(prs.slides), "layouts_available": layout_record,
            "layouts_used": [record.get("layout_name") for record in built_records],
            "presentation_library": "python-pptx",
            "notes": "Master/layout/theme files are inherited from the supplied base; per-slide text and picture objects remain editable",
        }
        write_json(output / "template_version_record.json", template_record)
        changes.append({"time": now(), "change": "Built and reopened editable presentation", "sha256": template_record["output_sha256"]})
        write_json(output / "change_records.json", {"records": changes})
        sources = {}
        for spec in plan["slides"]:
            for claim in spec.get("claims", []):
                for evidence in claim.get("evidence", []):
                    source = evidence["source_path"]
                    if source not in sources:
                        path = Path(source)
                        sources[source] = {
                            "path": source, "sha256": evidence.get("source_sha256") or (sha256_file(path) if path.is_file() else None),
                            "role": "original_runtime_source",
                        }
        payload = {
            "case_id": plan["deck"].get("case_id"), "status": "partial",
            "summary": plan["deck"].get("presentation_title"),
            "presentation": "presentation.pptx", "editable_presentation": "presentation.pptx",
            "evidence_map": "evidence_map.json", "page_gold_standard": "page_gold_standard.json",
            "speaker_notes": "speaker_notes.md", "outline": "outline.md",
            "rendered_pdf": "rendered/presentation.pdf",
            "rendered_previews": [f"rendered/png/slide_{number:03d}.png" for number in range(1, len(prs.slides) + 1)],
            "sources": list(sources.values()),
            "uncertainty": list(plan["deck"].get("uncertainty") or []),
            "change_records": changes,
            "missing_outputs": ["Real render QA and original output_contract projection are not yet finalized"],
        }
        write_json(work / "result_payload.draft.json", payload)
        print(json.dumps({
            "status": "built_pending_render_qa", "pptx": str(output_pptx),
            "slides": len(prs.slides), "evidence_claim_rows": sum(len(c.get("evidence", [])) for s in plan["slides"] for c in s.get("claims", [])),
            "payload_draft": str(work / "result_payload.draft.json"),
        }, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        write_json(work / "build_error.json", {"status": "failed", "error": type(exc).__name__, "detail": str(exc), "time": now()})
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 4


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True, help="Agent-authored slide_plan.json following assets/slide_plan.schema.json")
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--work", default="/app/work")
    args = parser.parse_args()
    return command_build(args)


if __name__ == "__main__":
    raise SystemExit(main())
