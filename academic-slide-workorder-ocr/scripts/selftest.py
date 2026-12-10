#!/usr/bin/env python3
"""Synthetic integration/adversarial tests; never uses organizer cases or claims benchmark scores."""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
from typing import Any

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches

SCRIPT_DIR = Path(__file__).resolve().parent
SLIDEFLOW = SCRIPT_DIR / "slideflow.py"
COMPILER = SCRIPT_DIR / "deck_compiler.py"


def dump(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def execute(name: str, command: list[str], checks: list[dict[str, Any]], expected: int = 0) -> subprocess.CompletedProcess:
    completed = subprocess.run(command, text=True, capture_output=True, timeout=360)
    checks.append({"name": name, "command": command, "expected_returncode": expected,
                   "actual_returncode": completed.returncode,
                   "stdout_tail": completed.stdout[-3000:], "stderr_tail": completed.stderr[-3000:],
                   "passed": completed.returncode == expected})
    if completed.returncode != expected:
        raise AssertionError(f"{name}: expected rc={expected}, got {completed.returncode}\nSTDOUT:{completed.stdout}\nSTDERR:{completed.stderr}")
    return completed


def evidence(evidence_id: str, page: int, locator: str, quote: str) -> dict[str, Any]:
    return {"evidence_id": evidence_id, "source_file": "synthetic.pdf", "page": page,
            "locator": locator, "quote": quote, "verification": "text_checked"}


def make_inputs(root: Path) -> tuple[Path, Path, Path, Path]:
    import fitz
    from PIL import Image, ImageDraw
    input_dir = root / "input"
    input_dir.mkdir()
    pages = [
        "Synthetic study evaluates a single condition.",
        "The synthetic protocol uses two sequential measurements.",
        "Under the synthetic condition, the observed value is 12.5 units. Figure 1 shows this illustrative observation.",
        "No cross-condition inference is supported by the synthetic material.",
    ]
    document = fitz.open()
    for index, content in enumerate(pages, 1):
        page = document.new_page(width=612, height=792)
        page.insert_text((72, 72), f"SYNTHETIC SELFTEST PAGE {index}", fontsize=14)
        page.insert_text((72, 120), content, fontsize=11)
    pdf = input_dir / "synthetic.pdf"
    document.save(pdf)
    document.close()
    template = input_dir / "template.pptx"
    presentation = Presentation()
    presentation.slide_width = Inches(13.333333)
    presentation.slide_height = Inches(7.5)
    presentation.save(template)
    figure = root / "figure.png"
    image = Image.new("RGB", (800, 500), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((60, 50, 740, 440), outline="black", width=3)
    draw.line((100, 380, 700, 380), fill="black", width=3)
    draw.line((100, 100, 100, 380), fill="black", width=3)
    draw.rectangle((300, 180, 430, 380), fill="#4C78A8")
    draw.text((270, 130), "SYNTHETIC 12.5 units", fill="black")
    image.save(figure)
    case = {
        "case_id": "SYNTHETIC-SELFTEST-NOT-A-FORMAL-CASE",
        "output_contract": {
            "type": "object",
            "required": ["case_id", "status", "pptx", "pdf", "evidence_map", "previews", "sources", "uncertainty", "changes", "checks"],
            "properties": {name: {} for name in ["case_id", "status", "pptx", "pdf", "evidence_map", "previews", "sources", "uncertainty", "changes", "checks"]},
        },
    }
    dump(input_dir / "case.json", case)
    (input_dir / "task.md").write_text("Synthetic selftest only. Four slides, Chinese notes permitted, source fidelity required.\n", encoding="utf-8")
    return input_dir, pdf, template, figure


def make_plan(case_id: str, figure: Path) -> dict[str, Any]:
    return {
        "example_only": True, "case_id": case_id, "language": "en", "audience": "synthetic test harness", "timing_seconds": 240,
        "slides": [
            {"slide_id": "S01", "role": "cover", "title": "Synthetic evidence-locked presentation selftest",
             "subtitle": "Synthetic integration fixture; not an organizer case", "layout": {"name": "Title Slide"},
             "duration_seconds": 30, "notes": "Introduce this explicitly synthetic pipeline fixture.", "evidence": [],
             "uncertainty": ["Synthetic fixture only."]},
            {"slide_id": "S02", "role": "content", "title": "Two sequential measurements define the synthetic protocol",
             "title_evidence_ids": ["E-M"], "layout": {"name": "Title and Content"},
             "bullets": [{"text": "The protocol uses two sequential measurements under the stated synthetic design.", "evidence_ids": ["E-M"]}],
             "duration_seconds": 60, "notes": "Explain the two-step protocol without inventing a sample or experimental condition.",
             "evidence": [evidence("E-M", 2, "Synthetic method sentence", "The synthetic protocol uses two sequential measurements.")],
             "uncertainty": ["No other method details are supplied."], "changes": ["Initial synthetic plan."]},
            {"slide_id": "S03", "role": "content", "title": "The single synthetic observation is explicitly bounded",
             "title_evidence_ids": ["E-R"], "layout": {"name": "Title Only"},
             "visuals": [{"kind": "image", "path": str(figure), "left": 1800000, "top": 1600000,
                          "width": 6000000, "height": 3900000, "fit": "contain",
                          "caption": "Synthetic Figure 1: observed value 12.5 units.", "evidence_ids": ["E-R"]}],
             "duration_seconds": 90, "notes": "Read theynthetic axis as a fixture only; report 12.5 units and no other conditions.",
             "evidence": [evidence("E-R", 3, "Synthetic result and Figure 1 caption",
                                   "Under the synthetic condition, the observed value is 12.5 units. Figure 1 shows this illustrative observation.")],
             "uncertainty": ["The bitmap is author-generated synthetic artwork."], "changes": ["Initial synthetic plan."]},
            {"slide_id": "S04", "role": "conclusion", "title": "No cross-condition inference is supported",
             "title_evidence_ids": ["E-L"], "layout": {"name": "Nonexistent Synthetic Layout", "allow_fallback": True},
             "bullets": [{"text": "Keep the conclusion within the single stated condition.", "evidence_ids": ["E-L"]}],
             "duration_seconds": 60, "notes": "Close on the scope boundary rather than a general scientific claim.",
             "evidence": [evidence("E-L", 4, "Synthetic limitation sentence", "No cross-condition inference is supported by the synthetic material.")],
             "uncertainty": ["Only the limitation sentence is available."], "changes": ["Initial synthetic plan."]},
        ],
    }


def make_start_deck(path: Path) -> None:
    source = Presentation()
    slide = source.slides.add_slide(source.slide_layouts[6])
    table_shape = slide.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(4), Inches(2))
    table_shape.table.cell(0, 0).text = "Condition"
    table_shape.table.cell(0, 1).text = "Value"
    table_shape.table.cell(1, 0).text = "Synthetic"
    table_shape.table.cell(1, 1).text = "12.5 units"
    chart_data = CategoryChartData()
    chart_data.categories = ["Category A", "Category B"]
    chart_data.add_series("Synthetic series", (12.5, 14.0))
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(6), Inches(2), Inches(5), Inches(3), chart_data)
    slide.notes_slide.notes_text_frame.text = "Original synthetic source notes retained during adaptation."
    source.save(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", help="Optional real selftest report path outside the Skill directory")
    parser.add_argument("--artifacts", help="Optional new directory for synthetic rendered artifacts; forbidden inside the Skill")
    parser.add_argument("--skip-render", action="store_true", help="Explicitly skip real LibreOffice integration; reported as skipped")
    args = parser.parse_args()
    checks: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="academic-slide-selftest-") as temporary:
        root = Path(temporary)
        input_dir, pdf, template, figure = make_inputs(root)
        case_id = "SYNTHETIC-SELFTEST-NOT-A-FORMAL-CASE"
        work, output = root / "work", root / "output"
        plan_path = work / "plan.json"
        plan = make_plan(case_id, figure)
        dump(plan_path, plan)
        execute("probe actual synthetic inputs", [sys.executable, str(SLIDEFLOW), "probe", "--input-dir", str(input_dir),
                "--work-dir", str(work), "--output-dir", str(output)], checks)
        dump(input_dir / "material.json", {"sources": [{"id": "synthetic.pdf", "path": "synthetic.pdf"}]})
        artifacts_dir = input_dir / "artifacts"
        artifacts_dir.mkdir()
        expected_workorder_ops = [{"op": "replace_text", "slide": 2, "expected": "two sequential",
                                   "replacement": "two guarded sequential"}]
        dump(artifacts_dir / "slide-workorder.json", {"operations": expected_workorder_ops})
        execute("probe inventories material and slide workorder", [sys.executable, str(SLIDEFLOW), "probe", "--input-dir", str(input_dir),
                "--work-dir", str(work), "--output-dir", str(output)], checks)
        inventory = load(work / "inventory.json")
        assert inventory["material_file_present"] and inventory["workorder_file_present"], inventory
        assert inventory["workorder_operations"] == expected_workorder_ops
        roles = {item["relative_path"]: item["role_hint"] for item in inventory["files"]}
        assert roles["material.json"] == "material" and roles["artifacts/slide-workorder.json"] == "workorder", roles
        execute("render selected real PDF source page", [sys.executable, str(SLIDEFLOW), "render-pdf", "--pdf", str(pdf),
                "--pages", "3", "--dpi", "100", "--out-dir", str(work / "source-pages")], checks)
        assert (work / "source-pages" / "page-003.png").exists()
        execute("crop real PDF and write provenance sidecar", [sys.executable, str(SLIDEFLOW), "crop-pdf", "--pdf", str(pdf),
                "--page", "3", "--bbox", "0.05,0.05,0.95,0.30", "--units", "normalized", "--dpi", "120",
                "--output", str(work / "source-crop.png")], checks)
        assert (work / "source-crop.png").exists() and (work / "source-crop.png.json").exists()
        execute("inspect actual template", [sys.executable, str(SLIDEFLOW), "inspect-pptx", "--pptx", str(template),
                "--out", str(work / "template.json")], checks)
        execute("validate sourced plan", [sys.executable, str(SLIDEFLOW), "validate-plan", "--plan", str(plan_path),
                "--inventory", str(work / "inventory.json"), "--input-dir", str(input_dir), "--slide-count", "4",
                "--strict-editorial", "--out", str(work / "validation.json")], checks)
        validation = load(work / "validation.json")
        assert not validation["errors"], validation
        fabricated = copy.deepcopy(plan)
        fabricated["slides"][2]["bullets"] = [{"text": "The observed value was 13.5 units.", "evidence_ids": ["E-R"]}]
        dump(work / "fabricated.json", fabricated)
        wrong_numeric = execute("reject fabricated numeric claim", [sys.executable, str(SLIDEFLOW), "validate-plan", "--plan", str(work / "fabricated.json"),
                "--inventory", str(work / "inventory.json"), "--input-dir", str(input_dir), "--out", str(work / "fabricated-validation.json")], checks, expected=2)
        assert "13.5" in wrong_numeric.stdout and "numeric tokens" in wrong_numeric.stdout
        wrong_page = copy.deepcopy(plan)
        wrong_page["slides"][1]["evidence"][0]["page"] = 1
        dump(work / "wrong-page.json", wrong_page)
        execute("reject quote on wrong source page", [sys.executable, str(SLIDEFLOW), "validate-plan", "--plan", str(work / "wrong-page.json"),
                "--inventory", str(work / "inventory.json"), "--input-dir", str(input_dir)], checks, expected=2)
        overflow = copy.deepcopy(plan)
        overflow["slides"][1]["bullets"][0]["text"] = "Overfull synthetic text. " * 400
        dump(work / "overflow.json", overflow)
        execute("reject illegible overflow instead of infinite shrinking", [sys.executable, str(COMPILER), "--plan", str(work / "overflow.json"),
                "--template", str(template), "--mode", "from_template", "--output", str(work / "overflow.pptx"),
                "--report", str(work / "overflow-build.json")], checks, expected=2)
        deck = output / "presentation.pptx"
        execute("build from genuine template layouts", [sys.executable, str(COMPILER), "--plan", str(plan_path),
                "--template", str(template), "--mode", "from_template", "--output", str(deck),
                "--report", str(work / "build.json")], checks)
        build_report = load(work / "build.json")
        assert any(item["kind"] == "layout_name_missing" for item in build_report["fallbacks"])
        inspection = Presentation(str(deck))
        assert len(inspection.slides) == 4
        assert all(slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip() for slide in inspection.slides)
        assert all(slide.slide_layout.name != "Blank" for slide in inspection.slides)
        if not args.skip_render:
            execute("audit and real LibreOffice PDF PNG render", [sys.executable, str(SLIDEFLOW), "audit", "--deck", str(deck),
                    "--plan", str(plan_path), "--template", str(template), "--render-dir", str(output / "preview"),
                    "--out", str(output / "qa_report.json"), "--min-font-pt", "9"], checks)
            audit = load(output / "qa_report.json")
            assert audit["render"]["status"] == "rendered", audit["render"]
            assert audit["render"]["pdf_page_count"] == 4
            assert len(audit["render"]["png_pages"]) == 4
            assert Path(audit["render"]["contact_sheet"]).exists()
            distorted = work / "distorted.pptx"
            shutil.copy2(deck, distorted)
            distorted_presentation = Presentation(str(distorted))
            distorted_picture = next(shape for shape in distorted_presentation.slides[2].shapes if "PICTURE" in str(shape.shape_type).upper())
            distorted_picture.width = int(distorted_picture.width * 1.25)
            distorted_presentation.save(distorted)
            execute("reject deliberate picture aspect distortion", [sys.executable, str(SLIDEFLOW), "audit", "--deck", str(distorted),
                    "--plan", str(plan_path), "--render-dir", str(work / "distorted-preview"), "--out", str(work / "distorted-qa.json"),
                    "--min-font-pt", "9"], checks, expected=2)
            distorted_qa = load(work / "distorted-qa.json")
            assert any(item["issue"] == "picture_aspect_distortion" for item in distorted_qa["geometry"]["findings"])
            draft = {"sources": [{"path": str(pdf), "role": "synthetic source"}], "uncertainty": ["Synthetic fixture; no scientific external validity."],
                     "changes": ["Built once from the validated synthetic plan; no repair claimed."],
                     "message": "Synthetic selftest complete; this is not a benchmark result."}
            dump(work / "result-draft.json", draft)
            execute("finalize original output contract", [sys.executable, str(SLIDEFLOW), "finalize", "--case", str(input_dir / "case.json"),
                    "--output-dir", str(output), "--deck", str(deck), "--audit", str(output / "qa_report.json"),
                    "--draft", str(work / "result-draft.json"), "--status", "complete"], checks)
            result = load(output / "result.json")
            assert result["case_id"] == case_id and result["status"] == "complete", result
            assert all(name in result for name in case_required())
            timing = load(output / "timing-plan.json")
            assert timing["timing_seconds_total"] == 240 and len(timing["slides"]) == 4, timing
            changes_path = output / "change-records.jsonl"
            assert changes_path.exists() and sum(1 for _ in changes_path.read_text(encoding="utf-8").splitlines()) >= 1
            execute("emit timing and change records", [sys.executable, str(SLIDEFLOW), "finalize", "--case", str(input_dir / "case.json"),
                    "--output-dir", str(output), "--deck", str(deck), "--audit", str(output / "qa_report.json"),
                    "--draft", str(work / "result-draft.json"), "--status", "complete"], checks)
            assert sum(1 for _ in changes_path.read_text(encoding="utf-8").splitlines()) >= 2
            typed_case = load(input_dir / "case.json")
            typed_case["output_contract"]["properties"].update({
                "case_id": {"type": "string"}, "status": {"type": "string"},
                "pptx": {"type": "string"}, "pdf": {"type": "string"}, "evidence_map": {"type": "string"},
                "previews": {"type": "array", "items": {"type": "string"}},
                "sources": {"type": "array"}, "uncertainty": {"type": "array"},
                "changes": {"type": "array"}, "checks": {"type": "object"}})
            typed_case_path = work / "typed-case.json"
            dump(typed_case_path, typed_case)
            typed_output = root / "typed-output"
            shutil.copytree(output, typed_output)
            execute("honor string and array types in original output contract", [sys.executable, str(SLIDEFLOW), "finalize",
                    "--case", str(typed_case_path), "--output-dir", str(typed_output), "--deck", str(typed_output / "presentation.pptx"),
                    "--audit", str(typed_output / "qa_report.json"), "--draft", str(work / "result-draft.json"), "--status", "complete"], checks)
            typed_result = load(typed_output / "result.json")
            assert typed_result["status"] == "complete", typed_result
            assert all(isinstance(typed_result[name], str) for name in ("pptx", "pdf", "evidence_map"))
            assert all(isinstance(item, str) for item in typed_result["previews"])
            public_case = load(input_dir / "case.json")
            public_case["output_contract"] = ["case_id", "status", "editable_source", "export_artifact",
                                               "content_map", "compliance_checks", "exceptions"]
            public_case_path = work / "public-contract-case.json"
            dump(public_case_path, public_case)
            public_output = root / "public-contract-output"
            shutil.copytree(output, public_output)
            public_audit = load(public_output / "qa_report.json")
            for key in ("pdf", "contact_sheet"):
                if public_audit["render"].get(key):
                    public_audit["render"][key] = str(public_audit["render"][key]).replace(str(output), str(public_output))
            public_audit["render"]["png_pages"] = [str(item).replace(str(output), str(public_output))
                                                   for item in public_audit["render"]["png_pages"]]
            dump(public_output / "qa_report.json", public_audit)
            execute("preserve exact public seven-field result contract", [sys.executable, str(SLIDEFLOW), "finalize",
                    "--case", str(public_case_path), "--output-dir", str(public_output),
                    "--deck", str(public_output / "presentation.pptx"), "--audit", str(public_output / "qa_report.json"),
                    "--draft", str(work / "result-draft.json"), "--status", "complete"], checks)
            public_result = load(public_output / "result.json")
            assert public_result["status"] == "complete", public_result
            assert list(public_case["output_contract"]) == ["case_id", "status", "editable_source", "export_artifact",
                                                               "content_map", "compliance_checks", "exceptions"]
            assert all(name in public_result for name in public_case["output_contract"]), public_result
            assert public_result["editable_source"] == "presentation.pptx"
            assert public_result["export_artifact"] == "preview/presentation.pdf"
            assert isinstance(public_result["content_map"], list) and len(public_result["content_map"]) == 4
            assert isinstance(public_result["compliance_checks"], dict)
            assert public_result["exceptions"] == []
            edit_ops = {"case_id": case_id, "operations": [
                {"op": "replace_text", "slide": 2, "expected": "two sequential measurements",
                 "replacement": "two guarded sequential measurements"},
                {"op": "set_notes", "slide": 2, "mode": "append",
                 "text": "Guarded edit note appended by synthetic selftest."}]}
            dump(work / "edit-ops.json", edit_ops)
            edited_deck = work / "edited.pptx"
            execute("guarded local edit preserves untouched slides", [sys.executable, str(SLIDEFLOW), "edit",
                    "--deck", str(deck), "--ops", str(work / "edit-ops.json"), "--output", str(edited_deck),
                    "--report", str(work / "edit-report.json"), "--backup-dir", str(work / "edit-backups")], checks)
            edit_report = load(work / "edit-report.json")
            assert edit_report["untouched_slides_byte_identical"], edit_report
            edited = Presentation(str(edited_deck))
            assert "two guarded sequential measurements" in " ".join(shape.text for slide in edited.slides for shape in slide.shapes if getattr(shape, "has_text_frame", False))
            assert "Guarded edit note appended" in edited.slides[1].notes_slide.notes_text_frame.text
            import hashlib
            original_edit_hash = hashlib.sha256(deck.read_bytes()).hexdigest()
            bad_ops = {"operations": [{"op": "replace_text", "slide": 2,
                                       "expected": "text that does not exist anywhere", "replacement": "x"}]}
            dump(work / "bad-edit-ops.json", bad_ops)
            execute("guarded edit refuses missing expected text", [sys.executable, str(SLIDEFLOW), "edit",
                    "--deck", str(deck), "--ops", str(work / "bad-edit-ops.json"),
                    "--output", str(work / "bad-edited.pptx"), "--report", str(work / "bad-edit-report.json")],
                    checks, expected=2)
            assert hashlib.sha256(deck.read_bytes()).hexdigest() == original_edit_hash
            assert not (work / "bad-edited.pptx").exists()
            delete_src = work / "for-delete.pptx"
            shutil.copy2(deck, delete_src)
            dump(work / "delete-ops.json", {"operations": [{"op": "delete_slide", "slide": 2,
                                                             "expected_title": "sequential measurements"}]})
            deleted_deck = work / "deleted.pptx"
            execute("guarded slide deletion preserves remaining slides", [sys.executable, str(SLIDEFLOW), "edit",
                    "--deck", str(delete_src), "--ops", str(work / "delete-ops.json"), "--output", str(deleted_deck),
                    "--report", str(work / "delete-report.json")], checks)
            delete_report = load(work / "delete-report.json")
            assert delete_report["untouched_slides_byte_identical"], delete_report
            deleted_presentation = Presentation(str(deleted_deck))
            assert len(deleted_presentation.slides) == 3
            assert all("sequential measurements" not in (slide.shapes.title.text if slide.shapes.title else "")
                       for slide in deleted_presentation.slides)
            dump(work / "bad-delete-ops.json", {"operations": [{"op": "delete_slide", "slide": 1,
                                                                 "expected_title": "title that is not present"}]})
            execute("guarded slide deletion refuses wrong title", [sys.executable, str(SLIDEFLOW), "edit",
                    "--deck", str(delete_src), "--ops", str(work / "bad-delete-ops.json"),
                    "--output", str(work / "bad-deleted.pptx"), "--report", str(work / "bad-delete-report.json")],
                    checks, expected=2)
            assert hashlib.sha256(delete_src.read_bytes()).hexdigest() == hashlib.sha256(deck.read_bytes()).hexdigest()
            reorder_src = work / "for-reorder.pptx"
            shutil.copy2(deck, reorder_src)
            dump(work / "reorder-ops.json", {"operations": [{"op": "reorder", "slide": 4, "position": 2,
                                                             "expected_title": "No cross-condition inference"}]})
            reordered_deck = work / "reordered.pptx"
            execute("guarded reorder changes only slide order", [sys.executable, str(SLIDEFLOW), "edit",
                    "--deck", str(reorder_src), "--ops", str(work / "reorder-ops.json"), "--output", str(reordered_deck),
                    "--report", str(work / "reorder-report.json")], checks)
            reorder_report = load(work / "reorder-report.json")
            assert reorder_report["untouched_slides_byte_identical"], reorder_report
            reordered = Presentation(str(reordered_deck))
            assert len(reordered.slides) == 4
            second_title = reordered.slides[1].shapes.title.text if reordered.slides[1].shapes.title else ""
            assert "No cross-condition inference" in second_title
            from PIL import Image
            from io import BytesIO
            source_picture = next(shape for shape in Presentation(str(deck)).slides[2].shapes
                                  if "PICTURE" in str(shape.shape_type))
            replacement_height = max(1, round(400 * source_picture.height / source_picture.width))
            replacement_image = work / "replacement.png"
            Image.new("RGB", (400, replacement_height), "white").save(replacement_image)
            dump(work / "replace-ops.json", {"operations": [{"op": "replace_picture", "slide": 3,
                                                             "image": str(replacement_image)}]})
            replaced_deck = work / "replaced-picture.pptx"
            execute("guarded picture replacement keeps geometry", [sys.executable, str(SLIDEFLOW), "edit",
                    "--deck", str(deck), "--ops", str(work / "replace-ops.json"), "--output", str(replaced_deck),
                    "--report", str(work / "replace-report.json")], checks)
            replace_report = load(work / "replace-report.json")
            assert replace_report["untouched_slides_byte_identical"], replace_report
            assert len(replace_report["media_changed"]) == 1, replace_report
            replaced = Presentation(str(replaced_deck))
            replaced_picture = next(shape for shape in replaced.slides[2].shapes
                                    if "PICTURE" in str(shape.shape_type))
            with Image.open(BytesIO(replaced_picture.image.blob)) as check_image:
                assert check_image.size == (400, replacement_height)
            mismatch_image = work / "mismatch.png"
            Image.new("RGB", (300, 100), "white").save(mismatch_image)
            dump(work / "mismatch-ops.json", {"operations": [{"op": "replace_picture", "slide": 3,
                                                              "image": str(mismatch_image)}]})
            execute("guarded picture replacement refuses aspect distortion", [sys.executable, str(SLIDEFLOW), "edit",
                    "--deck", str(deck), "--ops", str(work / "mismatch-ops.json"),
                    "--output", str(work / "mismatch.pptx"), "--report", str(work / "mismatch-report.json")],
                    checks, expected=2)
            assert not (work / "mismatch.pptx").exists()
            notes_output = work / "speaker-notes.md"
            execute("export ordered speaker notes", [sys.executable, str(SLIDEFLOW), "export-notes",
                    "--deck", str(deck), "--output", str(notes_output), "--report", str(work / "notes-report.json"),
                    "--require-notes"], checks)
            notes_text = notes_output.read_text(encoding="utf-8")
            assert "## Slide 1:" in notes_text and "## Slide 4:" in notes_text
            notes_report = load(work / "notes-report.json")
            assert notes_report["missing_notes_slides"] == [], notes_report
            blank_notes_deck = work / "blank-notes.pptx"
            shutil.copy2(deck, blank_notes_deck)
            blank_presentation = Presentation(str(blank_notes_deck))
            blank_presentation.slides[0].notes_slide.notes_text_frame.text = ""
            blank_presentation.save(blank_notes_deck)
            execute("export-notes --require-notes rejects empty notes", [sys.executable, str(SLIDEFLOW), "export-notes",
                    "--deck", str(blank_notes_deck), "--output", str(work / "blank-notes.md"),
                    "--report", str(work / "blank-notes-report.json"), "--require-notes"], checks, expected=2)
            workorder = {"operations": [
                {"type": "edit_text", "page": 2, "old_text": "two guarded sequential measurements",
                 "new_text": "two fully guarded sequential measurements"},
                {"action": "append_notes", "slide": 2, "note_text": "Translated workorder note."},
                {"type": "move_slide", "slide": 1, "to": 4, "title": "Synthetic evidence-locked"},
                {"type": "unknown_operation", "slide": 1},
                {"type": "edit_text", "page": 2, "old_text": "missing replacement"}]}
            dump(work / "slide-workorder.json", workorder)
            execute("translate workorder with tolerant schema", [sys.executable, str(SLIDEFLOW), "translate-workorder",
                    "--workorder", str(work / "slide-workorder.json"), "--output", str(work / "translated-ops.json"),
                    "--report", str(work / "translate-report.json")], checks)
            translate_report = load(work / "translate-report.json")
            assert translate_report["translated"] == 3 and len(translate_report["blocked"]) == 2, translate_report
            translated_ops = load(work / "translated-ops.json")["operations"]
            assert translated_ops[0]["op"] == "replace_text" and translated_ops[0]["expected"] == "two guarded sequential measurements"
            assert translated_ops[1]["op"] == "set_notes" and translated_ops[1]["mode"] == "append"
            assert translated_ops[2]["op"] == "reorder" and translated_ops[2]["position"] == 4
            execute("translate workorder strict mode rejects blocked ops", [sys.executable, str(SLIDEFLOW), "translate-workorder",
                    "--workorder", str(work / "slide-workorder.json"), "--output", str(work / "translated-strict.json"),
                    "--report", str(work / "translate-strict-report.json"), "--strict"], checks, expected=2)
            execute("ocr-pdf reports text layer or honest unavailability", [sys.executable, str(SLIDEFLOW), "ocr-pdf",
                    "--pdf", str(pdf), "--pages", "1,3", "--out-dir", str(work / "ocr")], checks)
            ocr_manifest = load(work / "ocr" / "ocr_manifest.json")
            assert len(ocr_manifest["results"]) == 2
            assert all(item["status"] in ("text_layer_present", "ocr_ok", "ocr_unavailable")
                       for item in ocr_manifest["results"])
            stale_output = root / "stale-audit-output"
            shutil.copytree(output, stale_output)
            changed_deck = work / "changed-after-audit.pptx"
            shutil.copy2(deck, changed_deck)
            changed_presentation = Presentation(str(changed_deck))
            changed_presentation.core_properties.title = "Changed after audit"
            changed_presentation.save(changed_deck)
            execute("stale deck audit forces partial status", [sys.executable, str(SLIDEFLOW), "finalize", "--case", str(input_dir / "case.json"),
                    "--output-dir", str(stale_output), "--deck", str(changed_deck), "--audit", str(stale_output / "qa_report.json"),
                    "--draft", str(work / "result-draft.json"), "--status", "complete"], checks)
            assert load(stale_output / "result.json")["status"] == "partial"
            tampered_output = root / "tampered-preview-output"
            shutil.copytree(output, tampered_output)
            tampered_audit = load(output / "qa_report.json")
            for key in ("pdf", "contact_sheet"):
                tampered_audit["render"][key] = tampered_audit["render"][key].replace(str(output), str(tampered_output))
            tampered_audit["render"]["png_pages"] = [item.replace(str(output), str(tampered_output)) for item in tampered_audit["render"]["png_pages"]]
            dump(tampered_output / "qa_report.json", tampered_audit)
            from PIL import Image
            tampered_png = tampered_output / "preview" / "slide-1.png"
            with Image.open(tampered_png) as tampered_image:
                altered = tampered_image.convert("RGB")
                altered.putpixel((0, 0), (255, 0, 0) if altered.getpixel((0, 0)) != (255, 0, 0) else (0, 255, 0))
                altered.save(tampered_png)
            execute("tampered preview hash forces partial status", [sys.executable, str(SLIDEFLOW), "finalize", "--case", str(input_dir / "case.json"),
                    "--output-dir", str(tampered_output), "--deck", str(tampered_output / "presentation.pptx"),
                    "--audit", str(tampered_output / "qa_report.json"), "--draft", str(work / "result-draft.json"), "--status", "complete"], checks)
            assert load(tampered_output / "result.json")["status"] == "partial"
            if args.artifacts:
                shutil.copy2(typed_output / "result.json", output / "typed-result.example.json")
            execute("renderer absence degrades honestly", [sys.executable, str(SLIDEFLOW), "audit", "--deck", str(deck),
                    "--plan", str(plan_path), "--render-dir", str(work / "no-render"), "--out", str(work / "qa-no-render.json"),
                    "--renderer", str(root / "missing-renderer")], checks)
            no_render = load(work / "qa-no-render.json")
            assert no_render["render"]["status"] == "unavailable"
        else:
            checks.append({"name": "real render integration", "passed": None, "status": "explicitly_skipped"})
        start = input_dir / "starting-deck.pptx"
        make_start_deck(start)
        adapt_plan = {"case_id": case_id, "slides": [{"slide_id": "A01", "role": "content",
            "title": "Synthetic native chart and table survive adaptation", "title_evidence_ids": ["E-R"],
            "layout": {"name": "Title Only"}, "source_slide": 1, "migration": {"copy_diagram_shapes": True},
            "duration_seconds": 60, "notes": "Inspect the migrated chart category order and editable table.",
            "evidence": [evidence("E-R", 3, "Synthetic result and Figure 1 caption",
                         "Under the synthetic condition, the observed value is 12.5 units. Figure 1 shows this illustrative observation.")],
            "uncertainty": ["Adaptation test uses synthetic native objects only."]}]}
        dump(work / "adapt.json", adapt_plan)
        execute("validate adaptation plan", [sys.executable, str(SLIDEFLOW), "validate-plan", "--plan", str(work / "adapt.json"),
                "--inventory", str(work / "inventory.json"), "--input-dir", str(input_dir)], checks)
        adapted = work / "adapted.pptx"
        execute("migrate native chart table and notes", [sys.executable, str(COMPILER), "--plan", str(work / "adapt.json"),
                "--template", str(template), "--start-deck", str(start), "--mode", "adapt_start_deck",
                "--output", str(adapted), "--report", str(work / "adapt-build.json")], checks)
        migrated = Presentation(str(adapted))
        tables = [shape for shape in migrated.slides[0].shapes if getattr(shape, "has_table", False)]
        charts = [shape for shape in migrated.slides[0].shapes if getattr(shape, "has_chart", False)]
        assert len(tables) == 1 and len(charts) == 1
        categories = [str(item) for item in charts[0].chart.plots[0].categories]
        assert categories == ["Category A", "Category B"], categories
        values = list(charts[0].chart.series[0].values)
        assert values == [12.5, 14.0], values
        assert "Original synthetic source notes" in migrated.slides[0].notes_slide.notes_text_frame.text
        with open(adapted, "rb") as handle:
            assert handle.read(2) == b"PK"
        checks.append({"name": "native chart category series and source notes round-trip", "passed": True,
                       "categories": categories, "series_values": values, "tables": len(tables), "charts": len(charts)})
        adapt_edit_ops = {"operations": [{"op": "replace_text", "slide": 1, "expected": "12.5 units",
                                          "replacement": "12.50 units"}]}
        dump(work / "adapt-edit-ops.json", adapt_edit_ops)
        adapted_edited = work / "adapted-edited.pptx"
        execute("guarded edit preserves native chart and table on adapted deck", [sys.executable, str(SLIDEFLOW), "edit",
                "--deck", str(adapted), "--ops", str(work / "adapt-edit-ops.json"), "--output", str(adapted_edited),
                "--report", str(work / "adapt-edit-report.json")], checks)
        adapted_edit_report = load(work / "adapt-edit-report.json")
        assert adapted_edit_report["untouched_slides_byte_identical"], adapted_edit_report
        edited_migrated = Presentation(str(adapted_edited))
        edited_tables = [shape for shape in edited_migrated.slides[0].shapes if getattr(shape, "has_table", False)]
        edited_charts = [shape for shape in edited_migrated.slides[0].shapes if getattr(shape, "has_chart", False)]
        assert len(edited_tables) == 1 and len(edited_charts) == 1
        assert [str(item) for item in edited_charts[0].chart.plots[0].categories] == ["Category A", "Category B"]
        assert list(edited_charts[0].chart.series[0].values) == [12.5, 14.0]
        assert edited_tables[0].table.cell(1, 1).text == "12.50 units"
        assert "Original synthetic source notes" in edited_migrated.slides[0].notes_slide.notes_text_frame.text
        if args.artifacts:
            artifact_dir = Path(args.artifacts).resolve()
            skill_root = SCRIPT_DIR.parent.resolve()
            if artifact_dir == skill_root or skill_root in artifact_dir.parents:
                raise ValueError("Synthetic binary artifacts must not be written inside the Skill")
            if artifact_dir.exists():
                raise FileExistsError(f"Refusing to overwrite existing artifact directory: {artifact_dir}")
            artifact_dir.mkdir(parents=True)
            shutil.copytree(output, artifact_dir / "from-template")
            shutil.copy2(adapted, artifact_dir / "adapted.pptx")
            shutil.copy2(work / "adapt-build.json", artifact_dir / "adapt-build.json")
            checks.append({"name": "synthetic artifacts exported outside Skill", "passed": True,
                           "path": str(artifact_dir), "formal_case_output": False})
    failed = [item for item in checks if item.get("passed") is False]
    report = {"schema_version": "academic-slide-evidence/synthetic-selftest/v1", "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
              "scope": "Synthetic local pipeline verification only; no organizer cases, base-Agent comparison, benchmark score or official result.",
              "python": sys.version, "platform": platform.platform(), "checks": checks,
              "summary": {"total": len(checks), "failed": len(failed), "skipped": sum(item.get("passed") is None for item in checks)}}
    if args.report:
        report_path = Path(args.report).resolve()
        dump(report_path, report)
    print(json.dumps(report["summary"] | {"report": str(Path(args.report).resolve()) if args.report else None,
                                          "scope": report["scope"]}, ensure_ascii=False, indent=2))
    return 1 if failed else 0


def case_required() -> list[str]:
    return ["case_id", "status", "pptx", "pdf", "evidence_map", "previews", "sources", "uncertainty", "changes", "checks"]


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"SYNTHETIC SELFTEST FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
