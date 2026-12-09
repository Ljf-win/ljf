#!/usr/bin/env python3
"""Populate result.json only from actual artifacts, maps and execution logs."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from inspect_case import sha256
from build_deck import write_json


def read_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def non_empty_file(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--content-map", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("/app/output"))
    parser.add_argument("--status", choices=["partial", "complete", "failed"], default="partial")
    parser.add_argument("--audit", type=Path)
    parser.add_argument("--edit-report", type=Path)
    parser.add_argument("--exceptions", type=Path,
                        help="JSON list replacing exceptions only after deliberate review")
    args = parser.parse_args()
    try:
        output = args.output.resolve()
        case = read_json(args.case.resolve())
        content = read_json(args.content_map.resolve())
        if not isinstance(case, dict) or not isinstance(content, dict):
            raise ValueError("Case and content map must be JSON objects")
        result_path = output / "result.json"
        result = read_json(result_path, {})
        fields = list(result)
        # Inspect-created results retain all contract fields. If absent, derive them here.
        from inspect_case import contract_fields
        for field in contract_fields(case.get("output_contract")):
            result.setdefault(field, None)
            fields.append(field)
        deck, pdf = output / "presentation.pptx", output / "presentation.pdf"
        slides = content.get("slides", [])
        render_log = read_json(output / "validation" / "render-log.json", {})
        visual = read_json(output / "validation" / "visual-review.json", {})
        edit_report = read_json(args.edit_report.resolve(), {}) if args.edit_report else {}
        audit = read_json(args.audit.resolve(), {}) if args.audit else {}
        if args.status == "complete" and audit.get("status") != "pass":
            raise ValueError("Complete status requires a passing pre-final delivery audit")
        if not non_empty_file(deck):
            raise FileNotFoundError(f"Cannot finalize without actual PPTX: {deck}")
        deck_hash = sha256(deck)
        pdf_hash = sha256(pdf) if non_empty_file(pdf) else None
        content["delivery_deck"] = str(deck)
        content["delivery_deck_sha256"] = deck_hash
        write_json(args.content_map.resolve(), content)
        expected = content.get("constraints", {}).get("total_slides")
        duration = content.get("constraints", {}).get("duration_seconds")
        total_seconds = sum(float(slide.get("time_seconds", 0)) for slide in slides)
        if args.exceptions:
            exceptions = read_json(args.exceptions.resolve())
            if isinstance(exceptions, dict):
                exceptions = exceptions.get("exceptions")
            if not isinstance(exceptions, list):
                raise ValueError("Exceptions file must contain a list or an exceptions list")
        else:
            exceptions = result.get("exceptions", [])
        if args.status == "complete":
            exceptions = [item for item in exceptions
                          if not (isinstance(item, dict) and item.get("code") == "not_started")]
            open_exceptions = [item for item in exceptions if isinstance(item, dict) and
                               item.get("status", "open") == "open"]
            if open_exceptions:
                raise ValueError(f"Cannot mark complete with open exceptions: {open_exceptions}")
        result.update({
            "case_id": case.get("case_id", case.get("id")),
            "status": args.status,
            "editable_source": str(deck) if non_empty_file(deck) else None,
            "export_artifact": str(pdf) if non_empty_file(pdf) else None,
            "content_map": slides,
            "exceptions": exceptions,
            "route": content.get("route", result.get("route")),
        })
        render_pass = bool(render_log and render_log.get("status") == "rendered" and
                           render_log.get("pptx_sha256") == deck_hash and
                           (not pdf_hash or render_log.get("pdf_sha256") == pdf_hash))
        visual_pass = bool(visual and visual.get("deck_sha256") == deck_hash and
                           len(visual.get("slides", [])) == len(slides) and
                           all(item.get("status") == "pass" and not item.get("issues")
                               for item in visual.get("slides", [])))
        compliance = {
            "slide_count": {"expected": expected, "actual": len(slides),
                            "pass": expected is not None and len(slides) == int(expected)},
            "timing": {"expected_seconds": duration, "actual_seconds": total_seconds,
                       "pass": duration is not None and total_seconds == float(duration)},
            "editable_pptx": {"path": str(deck), "sha256": deck_hash, "present": True},
            "render_provenance": {"pass": render_pass, "log": str(output / "validation" / "render-log.json"),
                                  "pdf_sha256": pdf_hash},
            "visual_review": {"pass": visual_pass,
                              "path": str(output / "validation" / "visual-review.json")},
            "edit_preservation": ({"pass": edit_report.get("preservation_pass") is True,
                                   "path": str(args.edit_report)} if args.edit_report else
                                  {"status": "not_applicable", "pass": True}),
            "delivery_audit": {"status": audit.get("status", "pending"),
                               "path": str(args.audit) if args.audit else None,
                               "pass": audit.get("status") == "pass" if audit else None},
        }
        result["compliance_checks"] = compliance
        source_records = []
        for item in content.get("sources", []):
            source = dict(item)
            path = Path(source["path"])
            if not path.is_absolute():
                path = args.content_map.resolve().parent / path
            if path.is_file():
                source["path"] = str(path.resolve())
                source["sha256"] = sha256(path)
            else:
                source["sha256"] = None
            source_records.append(source)
        # Prefer the parser's richer actual-source index when it exists.
        output_sources = read_json(output / "sources.json", {})
        if output_sources.get("sources"):
            source_records = output_sources["sources"]
        result["sources"] = source_records
        result["uncertainty"] = [
            {"slide": slide.get("slide"), "statement": value}
            for slide in slides for value in slide.get("uncertainty", [])
        ]
        # Export notes from the delivered deck, not from an earlier outline.
        from pptx import Presentation
        delivered = Presentation(str(deck))
        notes_lines = ["# Speaker notes — exported from delivered PPTX", ""]
        for number, slide in enumerate(delivered.slides, 1):
            title = slide.shapes.title.text if slide.shapes.title else ""
            if not title and number <= len(slides):
                title = slides[number - 1].get("title", "")
            notes = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
            notes_lines.extend([f"## Slide {number}: {title}", "", notes, ""])
        (output / "speaker-notes.md").write_text("\n".join(notes_lines), encoding="utf-8")
        write_json(output / "timing-plan.json", {
            "case_id": content.get("case_id"), "constraints": content.get("constraints", {}),
            "total_seconds": total_seconds,
            "slides": [{"slide": slide.get("slide"), "seconds": slide.get("time_seconds")}
                       for slide in slides],
        })
        changes = []
        changes_path = output / "change-records.jsonl"
        if changes_path.is_file():
            for line_number, line in enumerate(changes_path.read_text(encoding="utf-8").splitlines(), 1):
                if line.strip():
                    try:
                        changes.append(json.loads(line))
                    except json.JSONDecodeError as exc:
                        raise ValueError(f"Invalid change-records.jsonl line {line_number}: {exc}") from exc
        result["change_records"] = changes
        paths = {
            "content_map": output / "content-map.json",
            "speaker_notes": output / "speaker-notes.md",
            "timing_plan": output / "timing-plan.json",
            "sources": output / "sources.json",
            "change_records": changes_path,
            "render_contact_sheet": output / "rendered" / "contact-sheet.png",
            "render_log": output / "validation" / "render-log.json",
            "visual_review": output / "validation" / "visual-review.json",
            "delivery_audit": args.audit.resolve() if args.audit else output / "validation" / "delivery-audit.json",
        }
        if args.edit_report:
            paths["edit_report"] = args.edit_report.resolve()
        result["deliverables"] = {
            key: {"path": str(path), "present": non_empty_file(path),
                  "sha256": sha256(path) if non_empty_file(path) else None}
            for key, path in paths.items()
        }
        write_json(result_path, result)
        print(json.dumps({"status": args.status, "result": str(result_path),
                          "render_pass": render_pass, "visual_pass": visual_pass,
                          "audit": compliance["delivery_audit"]}, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"status": "failed", "error": f"{type(exc).__name__}: {exc}"},
                         ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
