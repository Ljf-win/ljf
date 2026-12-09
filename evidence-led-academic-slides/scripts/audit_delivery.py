#!/usr/bin/env python3
"""Audit contract, evidence, edit preservation, editability and real rendering."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import unicodedata
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from lxml import etree
from PIL import Image
from pptx import Presentation

from inspect_case import contract_fields, sha256

NUMBER = re.compile(r"(?<![\w])[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?%?")
EMU_PER_INCH = 914400


def load_json(path: Path, required: bool = True) -> Any:
    if not path.is_file():
        if required:
            raise FileNotFoundError(f"Missing JSON: {path}")
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def normalized(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).replace("\u00ad", "").split())


def pdf_pages(pdf: Path) -> tuple[int, list[str]]:
    info = subprocess.run(["pdfinfo", str(pdf)], text=True, encoding="utf-8", errors="replace",
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if info.returncode != 0:
        raise RuntimeError(f"pdfinfo failed: {info.stderr.strip()}")
    match = re.search(r"^Pages:\s+(\d+)", info.stdout, re.MULTILINE)
    if not match:
        raise RuntimeError("No PDF page count")
    text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], text=True,
                          encoding="utf-8", errors="replace", stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE)
    if text.returncode != 0:
        raise RuntimeError(f"pdftotext on export failed: {text.stderr.strip()}")
    pages = text.stdout.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    return int(match.group(1)), pages


def extracted_source_text(path: Path) -> str | None:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        result = subprocess.run(["pdftotext", "-layout", str(path), "-"], text=True,
                                encoding="utf-8", errors="replace", stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip())
        return result.stdout
    if suffix == ".pptx":
        presentation = Presentation(str(path))
        chunks = []
        for slide in presentation.slides:
            chunks.extend(shape.text for shape in slide.shapes
                          if getattr(shape, "has_text_frame", False))
            if slide.has_notes_slide:
                chunks.append(slide.notes_slide.notes_text_frame.text)
        return "\n".join(chunks)
    if suffix == ".docx":
        with zipfile.ZipFile(path) as archive:
            root = etree.fromstring(archive.read("word/document.xml"))
        return "".join(root.itertext())
    if suffix in {".md", ".txt", ".tex", ".csv", ".tsv", ".json", ".jsonl",
                  ".yaml", ".yml", ".xml", ".html", ".htm", ".py", ".r", ".m"}:
        return path.read_text(encoding="utf-8")
    return None


def visible_strings(record: dict[str, Any]) -> list[str]:
    values = [str(record.get("title", "")), str(record.get("claim", "")),
              str(record.get("notes", ""))]
    values.extend(str(value) for value in record.get("bullets", []))
    visual = record.get("visual")
    if isinstance(visual, dict):
        def walk(value: Any, parent: str = "") -> None:
            if isinstance(value, dict):
                for key, child in value.items():
                    walk(child, key)
            elif isinstance(value, list):
                for child in value:
                    walk(child, parent)
            elif isinstance(value, (str, int, float)) and parent not in {
                    "path", "kind", "chart_type", "bounds", "placeholder_idx", "alt_text"}:
                values.append(str(value))
        walk(visual)
    return values


def canonical_parts(path: Path, prefixes: tuple[str, ...]) -> dict[str, bytes]:
    result = {}
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            if name.startswith(prefixes) and name.endswith(".xml"):
                try:
                    root = etree.fromstring(archive.read(name))
                    result[name] = etree.tostring(root, method="c14n")
                except etree.XMLSyntaxError:
                    result[name] = archive.read(name)
    return result


def font_matches(deck: Path) -> list[dict[str, Any]]:
    typefaces: set[str] = set()
    with zipfile.ZipFile(deck) as archive:
        for name in archive.namelist():
            if not name.startswith("ppt/") or not name.endswith(".xml"):
                continue
            try:
                root = etree.fromstring(archive.read(name))
            except etree.XMLSyntaxError:
                continue
            for element in root.iter():
                local_name = etree.QName(element).localname
                if local_name not in {"rPr", "defRPr", "endParaRPr", "latin", "ea", "cs", "sym"}:
                    continue
                typeface = element.attrib.get("typeface", "").strip()
                if typeface and not typeface.startswith("+"):
                    typefaces.add(typeface)
    records = []
    for typeface in sorted(typefaces):
        result = subprocess.run(["fc-match", "-f", "%{family}", typeface], text=True,
                                encoding="utf-8", errors="replace", stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE)
        if result.returncode != 0:
            raise RuntimeError(f"fc-match failed for {typeface}: {result.stderr.strip()}")
        matched = result.stdout.strip().split(",")[0]
        exact = normalized(matched).casefold() == normalized(typeface).casefold()
        records.append({"requested": typeface, "matched_family": matched,
                        "exact_family_match": exact})
    return records


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--workorder", type=Path)
    parser.add_argument("--content-map", type=Path, required=True)
    parser.add_argument("--deck", type=Path, required=True)
    parser.add_argument("--pdf", type=Path, required=True)
    parser.add_argument("--render-dir", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--template", type=Path)
    parser.add_argument("--edit-report", type=Path)
    parser.add_argument("--visual-review", type=Path)
    parser.add_argument("--render-log", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--require-complete", action="store_true",
                        help="Also require result.status=complete and no open exceptions")
    args = parser.parse_args()
    errors: list[str] = []
    warnings: list[str] = []
    checks: list[dict[str, Any]] = []

    def check(name: str, passed: bool | None, details: Any) -> None:
        checks.append({"check": name, "status": "pass" if passed is True else "fail" if passed is False else "unknown",
                       "details": details})

    try:
        case_path = args.case.resolve()
        case = load_json(case_path)
        workorder = load_json(args.workorder.resolve(), required=False) if args.workorder else None
        content = load_json(args.content_map.resolve())
        result = load_json(args.result.resolve())
        slides = content.get("slides", [])
        route = content.get("route", result.get("route", "generate"))
        deck, pdf = args.deck.resolve(), args.pdf.resolve()
        expected = content.get("constraints", {}).get("total_slides")
        if expected is None and isinstance(workorder, dict):
            candidates = []
            def find_count(value: Any) -> None:
                if isinstance(value, dict):
                    for key, child in value.items():
                        if key in {"total_slides", "slide_count", "target_slide_count", "num_slides"} and isinstance(child, int):
                            candidates.append(child)
                        else:
                            find_count(child)
                elif isinstance(value, list):
                    for child in value:
                        find_count(child)
            find_count(workorder)
            if candidates and len(set(candidates)) == 1:
                expected = candidates[0]
                content.setdefault("constraints", {})["total_slides"] = expected
        if expected is None:
            errors.append("No authoritative total slide count in content map or work order")
        if not slides:
            errors.append("Content map contains no slides")
        if [record.get("slide") for record in slides] != list(range(1, len(slides) + 1)):
            errors.append("Content-map slide numbers are not one-based and contiguous")

        for record in slides:
            number = record.get("slide")
            for key in ("role", "title", "claim", "notes", "time_seconds"):
                if record.get(key) in (None, ""):
                    errors.append(f"Slide {number}: missing {key}")
            evidence = record.get("evidence", [])
            if not evidence:
                errors.append(f"Slide {number}: no evidence")
                continue
            excerpts = []
            for index, item in enumerate(evidence, 1):
                for key in ("source_id", "locator", "excerpt", "kind"):
                    if item.get(key) in (None, ""):
                        errors.append(f"Slide {number} evidence {index}: missing {key}")
                excerpts.append(str(item.get("excerpt", "")))
            evidence_text = normalized("\n".join(excerpts))
            missing_numbers = []
            for text in visible_strings(record):
                for token in NUMBER.findall(text):
                    if normalized(token) not in evidence_text:
                        missing_numbers.append(token)
            for token in sorted(set(missing_numbers)):
                errors.append(f"Slide {number}: displayed numeric token {token!r} absent verbatim from its evidence excerpts")
        check("page_claim_source_time_fields", not any("Slide " in error for error in errors),
              {"slides": len(slides)})

        # Re-open actual sources and check verbatim evidence, not just schema shape.
        source_errors: list[str] = []
        source_catalog_data = load_json(args.result.parent / "sources.json", required=False)
        if not source_catalog_data:
            source_catalog_data = {"sources": content.get("sources", [])}
        catalog = {item.get("source_id"): dict(item) for item in source_catalog_data.get("sources", [])}
        text_cache: dict[str, str | None] = {}
        for source_id, source in catalog.items():
            path = Path(source.get("path", ""))
            if not path.is_absolute():
                path = args.result.parent / path
            source["resolved_path"] = path
            if not path.is_file():
                source_errors.append(f"Source {source_id} file is missing: {path}")
                continue
            actual_hash = sha256(path)
            if source.get("sha256") and source["sha256"] != actual_hash:
                source_errors.append(f"Source {source_id} hash mismatch: {path}")
            try:
                text_cache[source_id] = extracted_source_text(path)
            except Exception as exc:
                source_errors.append(f"Source {source_id} extraction failed: {type(exc).__name__}: {exc}")
                text_cache[source_id] = None
        for record in slides:
            for index, item in enumerate(record.get("evidence", []), 1):
                source_id = item.get("source_id")
                if source_id not in catalog:
                    source_errors.append(f"Slide {record.get('slide')} evidence {index}: unknown source_id {source_id!r}")
                    continue
                source_text = text_cache.get(source_id)
                excerpt = str(item.get("excerpt", ""))
                verified = source_text is not None and normalized(excerpt) in normalized(source_text)
                if verified:
                    continue
                alternative = item.get("verification") in {"visual", "ocr", "manual"}
                if alternative and item.get("verification_note"):
                    warnings.append(f"Slide {record.get('slide')} evidence {index}: text match unavailable; recorded {item['verification']} verification")
                else:
                    source_errors.append(f"Slide {record.get('slide')} evidence {index}: excerpt not found verbatim in {source_id}; use actual source text or explicit visual/OCR verification")
        if source_errors:
            errors.extend(source_errors)
        check("evidence_source_alignment", not source_errors,
              {"catalog_sources": len(catalog), "errors": source_errors})

        total_seconds = sum(float(record.get("time_seconds", 0)) for record in slides)
        duration = content.get("constraints", {}).get("duration_seconds")
        timing_pass = duration is not None and total_seconds == float(duration)
        if not timing_pass:
            errors.append(f"Timing total {total_seconds} does not exactly match requested {duration}")
        check("timing", timing_pass, {"expected_seconds": duration, "actual_seconds": total_seconds})

        try:
            prs = Presentation(str(deck))
            actual_count = len(prs.slides)
            if expected is not None and actual_count != int(expected):
                errors.append(f"PPTX slide count {actual_count} != requested {expected}")
            if actual_count != len(slides):
                errors.append(f"PPTX slide count {actual_count} != content-map records {len(slides)}")
            deck_hash = sha256(deck)
            shape_issues = []
            title_issues = []
            notes_issues = []
            tolerance = int(0.02 * EMU_PER_INCH)
            for number, slide in enumerate(prs.slides, 1):
                text_shapes = [shape.text for shape in slide.shapes if getattr(shape, "has_text_frame", False)]
                if number <= len(slides) and normalized(slides[number - 1]["title"]) not in normalized("\n".join(text_shapes)):
                    title_issues.append(number)
            # Notes and geometry are audited in a second pass to keep failures explicit.
        except Exception as exc:
            errors.append(f"PPTX open/audit failed: {type(exc).__name__}: {exc}")
            prs = None
            deck_hash = None
            actual_count = 0
            shape_issues, title_issues, notes_issues = [], [], []

        if prs is not None:
            for number, slide in enumerate(prs.slides, 1):
                notes = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
                if number <= len(slides) and normalized(slides[number - 1]["notes"]) not in normalized(notes):
                    notes_issues.append(number)
                for shape in slide.shapes:
                    if (shape.left < -tolerance or shape.top < -tolerance or
                            shape.left + shape.width > prs.slide_width + tolerance or
                            shape.top + shape.height > prs.slide_height + tolerance):
                        shape_issues.append({"slide": number, "shape": shape.name})
                    if (getattr(shape, "has_text_frame", False) and
                            any(marker in shape.text for marker in ("CLICK TO ADD", "单击此处", "Double-click to edit"))):
                        warnings.append(f"Slide {number}: possible empty placeholder text remains")
            if title_issues:
                errors.append(f"Actual PPTX title mismatch on slides: {title_issues}")
            if notes_issues:
                errors.append(f"Embedded notes missing/mismatched on slides: {notes_issues}")
            if shape_issues:
                errors.append(f"Shapes outside slide bounds: {shape_issues}")
            check("editable_pptx_structure", not (title_issues or notes_issues or shape_issues),
                  {"slide_count": actual_count, "title_issues": title_issues,
                   "notes_issues": notes_issues, "out_of_bounds_shapes": shape_issues,
                   "sha256": deck_hash})

        if args.template:
            template = args.template.resolve()
            if not template.is_file():
                errors.append(f"Required template missing: {template}")
            else:
                prefixes = ("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/")
                before = canonical_parts(template, prefixes)
                after = canonical_parts(deck, prefixes)
                changed = [name for name in before if name not in after or before[name] != after[name]]
                missing = sorted(set(before) - set(after))
                if changed:
                    errors.append(f"Template master/layout/theme semantically changed: {changed}")
                check("template_inheritance", not changed,
                      {"template": str(template), "changed_parts": changed, "missing_parts": missing})
        elif not case.get("example_only"):
            errors.append("Formal delivery audit requires --template (use the starting deck for an edit-only case)")
            check("template_inheritance", False, "Template argument missing")

        try:
            fonts = font_matches(deck)
            substitutions = [item for item in fonts if not item["exact_family_match"]]
            if substitutions:
                warnings.append(f"Fontconfig reports substituted families; rendered visual review must cover their layout impact: {substitutions}")
            check("font_discovery", True, {"fonts": fonts, "substitutions": substitutions,
                                           "interpretation": "Family match is not proof of identical metrics; inspect rendered pages."})
        except Exception as exc:
            warnings.append(f"Font discovery unavailable: {type(exc).__name__}: {exc}")
            check("font_discovery", None, str(exc))

        if route in {"edit", "adapt"}:
            edit_report = load_json(args.edit_report.resolve()) if args.edit_report else None
            preservation = bool(edit_report and edit_report.get("preservation_pass") is True)
            if not preservation:
                errors.append("Edit/adapt route lacks a passing package-preservation report")
            check("local_edit_preservation", preservation,
                  {"report": str(args.edit_report) if args.edit_report else None})

        render_log_path = args.render_log or (args.result.parent / "validation" / "render-log.json")
        render_log = load_json(render_log_path, required=False)
        render_hash_ok = bool(render_log and render_log.get("status") == "rendered" and
                              deck_hash and render_log.get("pptx_sha256") == deck_hash and
                              Path(render_log.get("pdf", "")).resolve() == pdf and
                              render_log.get("pdf_sha256") == sha256(pdf) if pdf.is_file() else False)
        if not render_hash_ok:
            errors.append("Render log absent, failed, or not bound to the current PPTX/PDF hashes")
        check("render_provenance", render_hash_ok,
              {"render_log": str(render_log_path), "deck_sha256": deck_hash})

        try:
            if not pdf.is_file() or not pdf.read_bytes().startswith(b"%PDF-"):
                raise RuntimeError("Missing or invalid PDF export")
            pdf_count, pdf_text = pdf_pages(pdf)
            if expected is not None and pdf_count != int(expected):
                errors.append(f"PDF page count {pdf_count} != requested {expected}")
            missing_pdf_titles = []
            for index, record in enumerate(slides):
                if index >= len(pdf_text) or normalized(record["title"]) not in normalized(pdf_text[index]):
                    missing_pdf_titles.append(record.get("slide"))
            if missing_pdf_titles:
                errors.append(f"Exported PDF lacks matching page titles on slides: {missing_pdf_titles}")
            check("pdf_export", not missing_pdf_titles and pdf_count == len(slides),
                  {"page_count": pdf_count, "missing_title_pages": missing_pdf_titles,
                   "sha256": sha256(pdf)})
        except Exception as exc:
            errors.append(f"PDF audit failed: {type(exc).__name__}: {exc}")
            pdf_count = 0
            check("pdf_export", False, str(exc))

        pngs = []
        for number in range(1, len(slides) + 1):
            path = args.render_dir / f"slide-{number:03d}.png"
            if not path.is_file():
                errors.append(f"Missing rendered PNG: {path}")
                continue
            try:
                with Image.open(path) as image:
                    image.verify()
                pngs.append(str(path))
            except Exception as exc:
                errors.append(f"Invalid rendered PNG {path}: {exc}")
        check("png_previews", len(pngs) == len(slides), {"expected": len(slides), "actual": len(pngs)})

        visual_path = args.visual_review or (args.result.parent / "validation" / "visual-review.json")
        visual = load_json(visual_path, required=False)
        visual_issues = []
        if not visual:
            visual_issues.append("Missing visual-review.json")
        else:
            if visual.get("deck_sha256") != deck_hash:
                visual_issues.append("Visual review is not bound to current deck hash")
            reviewed = visual.get("slides", [])
            by_number = {item.get("slide"): item for item in reviewed}
            for number in range(1, len(slides) + 1):
                item = by_number.get(number)
                if not item or item.get("status") != "pass":
                    visual_issues.append(f"Slide {number} not marked pass after real image inspection")
                if item and item.get("issues"):
                    visual_issues.append(f"Slide {number} has unresolved visual issues: {item['issues']}")
        if visual_issues:
            errors.extend(visual_issues)
        check("rendered_visual_review", not visual_issues,
              {"path": str(visual_path), "issues": visual_issues})

        try:
            fields = contract_fields(case.get("output_contract"))
            missing = [field for field in fields if field not in result]
            empty = [field for field in fields if field != "exceptions" and result.get(field) in (None, "", [], {})]
            if missing:
                errors.append(f"result.json missing original contract fields: {missing}")
            if result.get("status") == "complete" and empty:
                errors.append(f"Complete result has empty contract fields: {empty}")
            if result.get("case_id") != case.get("case_id", case.get("id")):
                errors.append("result.json case_id mismatch")
            if content.get("case_id") != case.get("case_id", case.get("id")):
                errors.append("content-map case_id mismatch")
            if result.get("status") == "complete":
                if Path(result.get("editable_source", "")).resolve() != deck:
                    errors.append("result.editable_source does not point to delivered PPTX")
                if Path(result.get("export_artifact", "")).resolve() != pdf:
                    errors.append("result.export_artifact does not point to delivered PDF")
                if not isinstance(result.get("content_map"), list) or len(result["content_map"]) != len(slides):
                    errors.append("result.content_map is not a complete slide list")
                open_exceptions = [item for item in result.get("exceptions", [])
                                   if isinstance(item, dict) and item.get("status", "open") == "open"]
                if open_exceptions:
                    errors.append(f"Complete result contains open exceptions: {open_exceptions}")
            check("result_contract", not (missing or (result.get("status") == "complete" and empty)),
                  {"required_fields": fields, "missing": missing, "empty_when_complete": empty,
                   "status": result.get("status")})
        except Exception as exc:
            errors.append(f"Result contract audit failed: {type(exc).__name__}: {exc}")

        if errors:
            status = "fail"
        else:
            status = "pass"
            if args.require_complete and result.get("status") != "complete":
                errors.append("Audit checks pass but result.status is not complete")
                status = "fail"
        payload = {"schema_version": "academic-slide-delivery-audit/v1",
                   "audited_at": datetime.now(timezone.utc).isoformat(),
                   "status": status, "deck": str(deck), "deck_sha256": deck_hash,
                   "pdf": str(pdf), "checks": checks, "errors": errors, "warnings": warnings,
                   "visual_review_required_statement": "Passing technical checks do not certify scientific or presentation quality."}
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"status": status, "errors": errors, "warnings": warnings,
                          "audit": str(args.out)}, ensure_ascii=False, indent=2))
        return 0 if status == "pass" else 1
    except Exception as exc:
        payload = {"status": "fail", "error": f"{type(exc).__name__}: {exc}",
                   "audited_at": datetime.now(timezone.utc).isoformat(),
                   "partial_checks": checks, "errors": errors}
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(payload, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
