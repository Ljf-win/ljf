#!/usr/bin/env python3
"""Synthetic integration/adversarial tests; never uses organizer cases or claims benchmark scores."""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import importlib.util
import io
import json
import os
import posixpath
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
from typing import Any
import zipfile
from lxml import etree

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches

SCRIPT_DIR = Path(__file__).resolve().parent
SLIDEFLOW = SCRIPT_DIR / "slideflow.py"
COMPILER = SCRIPT_DIR / "deck_compiler.py"
sys.path.insert(0, str(SCRIPT_DIR))
import deck_compiler as compiler_module
import slideflow as flow_module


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
        diagnostic = ""
        if "--out" in command:
            report_path = Path(command[command.index("--out") + 1])
            if report_path.exists() and report_path.suffix == ".json":
                try:
                    report_value = load(report_path)
                    diagnostic = "\nGEOMETRY:" + json.dumps(report_value.get("geometry", {}), ensure_ascii=False)[-2500:]
                    diagnostic += "\nTITLE_EXPORT:" + json.dumps(report_value.get("render", {}).get("title_text_not_extracted"), ensure_ascii=False)
                    export_file = Path(report_value.get("render", {}).get("pdf", "")).parent / "exported.txt"
                    export_file = Path(report_value.get("render", {}).get("pdf", "")).parent / "exported.txt"
                    if export_file.exists():
                        diagnostic += "\nEXPORTED_TEXT:" + export_file.read_text(encoding="utf-8", errors="replace")[-1800:]
                except Exception:
                    pass
        raise AssertionError(f"{name}: expected rc={expected}, got {completed.returncode}\nSTDOUT:{completed.stdout}\nSTDERR:{completed.stderr}{diagnostic}")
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
        "Under the synthetic condition, the observed value is 12.5 units. Figure 1 shows this illustrative observation.\nSynthetic comparison values are 14.0 units.",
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
    source.slide_width = Inches(13.333333)
    source.slide_height = Inches(7.5)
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


def relocate_root(value: Any, old_root: Path, new_root: Path) -> Any:
    if isinstance(value, str):
        return value.replace(str(old_root), str(new_root))
    if isinstance(value, list):
        return [relocate_root(item, old_root, new_root) for item in value]
    if isinstance(value, dict):
        return {key: relocate_root(item, old_root, new_root) for key, item in value.items()}
    return value


def png_bytes(color: tuple[int, int, int]) -> bytes:
    from PIL import Image
    buffer = io.BytesIO()
    Image.new("RGB", (160, 100), color).save(buffer, format="PNG")
    return buffer.getvalue()


def collision_template(path: Path) -> None:
    """Different layout and source resources intentionally receive the same default OPC names."""
    prs = Presentation()
    prs.slide_width = Inches(13.333333)
    prs.slide_height = Inches(7.5)
    layout = prs.slide_layouts[6]
    slide = prs.slides.add_slide(layout)
    slide.shapes.add_picture(io.BytesIO(png_bytes((255, 0, 0))), Inches(0.1), Inches(0.1), Inches(0.5), Inches(0.5))
    data = CategoryChartData()
    data.categories = ["TARGET"]
    data.add_series("TARGET-series", (7,))
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(11), Inches(5.2), Inches(2), Inches(2), data)
    relationship_ns = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
    for shape in list(slide.shapes):
        element = copy.deepcopy(shape.element)
        for node in element.iter():
            for attribute, old_id in list(node.attrib.items()):
                if attribute.startswith(relationship_ns):
                    rel = slide.part.rels[old_id]
                    node.set(attribute, layout.part.relate_to(rel.target_part, rel.reltype))
        layout.shapes._spTree.insert_element_before(element, "p:extLst")
    prs.save(path)


def check_reference_cleanup() -> dict[str, int]:
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide_id = str(prs.slides._sldIdLst[0].get("id"))
    relationship_id = prs.slides._sldIdLst[0].rId
    presentation_ns = "http://schemas.openxmlformats.org/presentationml/2006/main"
    section_ns = "http://purl.oclc.org/ooxml/presentationml/main"
    relationship_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    root = prs.part._element
    custom_list = etree.SubElement(root, f"{{{presentation_ns}}}custShowLst")
    custom_show = etree.SubElement(custom_list, f"{{{presentation_ns}}}custShow", id="99", name="Synthetic custom show")
    slide_list = etree.SubElement(custom_show, f"{{{presentation_ns}}}sldLst")
    etree.SubElement(slide_list, f"{{{presentation_ns}}}sld", {f"{{{relationship_ns}}}id": relationship_id})
    extension_list = etree.SubElement(root, f"{{{presentation_ns}}}extLst")
    extension = etree.SubElement(extension_list, f"{{{presentation_ns}}}ext", uri="{STANDARD_TEST_SECTION_URI}")
    section_list = etree.SubElement(extension, f"{{{section_ns}}}sectionLst")
    section = etree.SubElement(section_list, f"{{{section_ns}}}section", id="{TEST-SECTION-GUID}", name="Synthetic section")
    section_slides = etree.SubElement(section, f"{{{section_ns}}}sldIdLst")
    etree.SubElement(section_slides, f"{{{section_ns}}}sldId", id=slide_id)
    cleanup = compiler_module.remove_all_slides(prs)
    stale_section = root.xpath(".//*[local-name()='sldId' and namespace-uri()='http://purl.oclc.org/ooxml/presentationml/main']")
    stale_custom = root.xpath(".//*[local-name()='custShow']")
    assert cleanup["removed_custom_show_count"] == 1 and cleanup["removed_section_members"] == 1
    assert not stale_section and not stale_custom
    return {"custom_show": cleanup["removed_custom_show_count"], "section_member": cleanup["removed_section_members"]}


def run_extended_checks(root: Path, work: Path, input_dir: Path, plan_path: Path, output: Path,
                        template: Path, case_id: str, skip_render: bool,
                        checks: list[dict[str, Any]]) -> None:
    plan = load(plan_path)
    minimal_case = {"case_id": "SYNTHETIC-STATUS-ONLY", "output_contract": {
        "type": "object", "required": ["case_id", "status"],
        "properties": {"case_id": {"type": "string"}, "status": {"type": "string"}}}}
    minimal_path = work / "minimal-contract.json"
    dump(minimal_path, minimal_case)
    minimum_output = root / "partial-minimum"
    dump(work / "contradictory-status.json", {"status": "complete", "uncertainty": []})
    execute("actual partial status overrides contradictory complete draft", [sys.executable, str(SLIDEFLOW), "finalize",
            "--case", str(minimal_path), "--output-dir", str(minimum_output), "--draft", str(work / "contradictory-status.json"),
            "--status", "partial"], checks)
    minimum_result = load(minimum_output / "result.json")
    minimum_manifest = load(minimum_output / "delivery_manifest.json")
    assert minimum_result["status"] == minimum_manifest["status"] == "partial"
    assert any("PPTX absent" in str(item) for item in minimum_result["uncertainty"])
    unknown_case = copy.deepcopy(minimal_case)
    unknown_case["output_contract"]["required"].extend(["analysis_confidence", "approved", "references"])
    unknown_case["output_contract"]["properties"].update({"analysis_confidence": {"type": "number"},
            "approved": {"type": "boolean"}, "references": {"type": "array"}})
    unknown_case_path = work / "unknown-required-contract.json"
    dump(unknown_case_path, unknown_case)
    unknown_output = root / "unknown-required-output"
    execute("unknown required fields never become scientific zero false or empty evidence", [sys.executable, str(SLIDEFLOW), "finalize",
            "--case", str(unknown_case_path), "--output-dir", str(unknown_output), "--draft", str(work / "contradictory-status.json"),
            "--status", "complete"], checks, expected=2)
    unknown_result = load(unknown_output / "result.json")
    assert unknown_result["status"] == "partial"
    assert all(unknown_result[name] is None for name in ("analysis_confidence", "approved", "references"))
    assert len(load(unknown_output / "delivery_manifest.json")["unresolved_contract_fields"]) >= 3

    assert not flow_module.numeric_in_text("12.5 units", "The observation was 112.5 units.")
    assert not flow_module.numeric_in_text("31", "The protocol uses n=30 measurements.")
    assert flow_module.numeric_in_text("1.2e-3", "The source reports 0.0012 exactly.")
    assert not flow_module.numeric_in_text("1.3e1 units", "The source reports 12.5 units.")
    checks.append({"name": "numeric boundaries integers scientific notation and unit matching", "passed": True})
    assert flow_module.exported_text_contains("alpha beta gamma", "alpha 8 beta 6 gamma")
    assert not flow_module.exported_text_contains("alpha beta gamma", "alpha 8 beta 6")
    bad_title = copy.deepcopy(plan)
    bad_title["slides"][2]["title"] = "Synthetic result is 13.5 units despite the evidence"
    dump(work / "bad-title.json", bad_title)
    execute("reject unsupported numeric action title", [sys.executable, str(SLIDEFLOW), "validate-plan",
            "--plan", str(work / "bad-title.json"), "--inventory", str(work / "inventory.json"),
            "--input-dir", str(input_dir)], checks, expected=2)
    bad_notes = copy.deepcopy(plan)
    bad_notes["slides"][2]["notes"] = "The speaker incorrectly adds 13.5 units."
    dump(work / "bad-notes.json", bad_notes)
    execute("reject unsupported numeric speaker-note claim", [sys.executable, str(SLIDEFLOW), "validate-plan",
            "--plan", str(work / "bad-notes.json"), "--inventory", str(work / "inventory.json"),
            "--input-dir", str(input_dir)], checks, expected=2)
    scatter = copy.deepcopy(plan)
    scatter["slides"][2]["charts"] = [{"kind": "scatter", "categories": ["A"],
        "series": [{"name": "Synthetic", "values": [12.5]}], "evidence_ids": ["E-R"]}]
    scatter["slides"][2]["charts"][0].pop("categories")
    dump(work / "scatter-missing-x.json", scatter)
    scatter_result = execute("scatter requires explicit numeric x_values", [sys.executable, str(SLIDEFLOW), "validate-plan",
            "--plan", str(work / "scatter-missing-x.json"), "--inventory", str(work / "inventory.json"),
            "--input-dir", str(input_dir)], checks, expected=2)
    assert "x_values" in scatter_result.stdout + scatter_result.stderr, scatter_result.stdout + scatter_result.stderr
    scatter_plan = copy.deepcopy(plan)
    scatter_plan.pop("timing_seconds", None)
    scatter_slide = scatter_plan["slides"][2]
    scatter_plan["slides"] = [scatter_slide]
    scatter_slide["visuals"] = []
    scatter_slide["layout"] = {"name": "Title and Content"}
    scatter_slide["notes"] = "Read the synthetic X/Y pairs without interpreting a causal relationship."
    scatter_slide["evidence"] = [evidence("E-R", 3, "Synthetic paired numeric observations",
        "Under the synthetic condition, the observed value is 12.5 units. Figure 1 shows this illustrative observation."),
        evidence("E-XY", 3, "Synthetic comparison sentence", "Synthetic comparison values are 14.0 units.")]
    scatter_slide["charts"] = [{"kind": "scatter", "series": [{"name": "Synthetic paired observations",
        "x_values": [12.5, 14.0], "values": [14.0, 12.5]}], "evidence_ids": ["E-R", "E-XY"],
        "chart_title": "Synthetic independent XY coordinates", "value_axis_title": "Synthetic Y units",
        "category_axis_title": "Synthetic X units",
        "caption": "Synthetic scatter caption preserves paired observations 12.5 and 14.0 units."}]
    scatter_plan_path = work / "scatter-valid.json"
    dump(scatter_plan_path, scatter_plan)
    execute("validate genuine XY scatter evidence including x values", [sys.executable, str(SLIDEFLOW), "validate-plan",
            "--plan", str(scatter_plan_path), "--inventory", str(work / "inventory.json"), "--input-dir", str(input_dir)], checks)
    scatter_deck = work / "scatter-native.pptx"
    execute("build real native scatter chart with editable workbook and caption", [sys.executable, str(COMPILER),
            "--plan", str(scatter_plan_path), "--template", str(template), "--mode", "from_template",
            "--output", str(scatter_deck), "--report", str(work / "scatter-build.json")], checks)
    scatter_presentation = Presentation(str(scatter_deck))
    scatter_frames = [shape for shape in scatter_presentation.slides[0].shapes if getattr(shape, "has_chart", False)]
    assert len(scatter_frames) == 1
    scatter_chart = scatter_frames[0].chart
    assert scatter_chart.chart_type == XL_CHART_TYPE.XY_SCATTER
    xml_series = scatter_chart._chartSpace.xpath(".//*[local-name()='scatterChart']//*[local-name()='ser']")
    assert len(xml_series) == 1
    def numeric_cache(series: Any, axis: str) -> list[float]:
        return [float(pt.xpath("./*[local-name()='v']")[0].text) for pt in series.xpath(f"./*[local-name()='{axis}Val']//*[local-name()='pt']")]
    assert numeric_cache(xml_series[0], "x") == [12.5, 14.0]
    assert numeric_cache(xml_series[0], "y") == [14.0, 12.5]
    workbook = scatter_chart.part.chart_workbook.xlsx_part
    assert workbook is not None and workbook.blob.startswith(b"PK")
    checks.append({"name": "scatter preserves independent X Y points and embedded workbook", "passed": True,
                   "x_values": numeric_cache(xml_series[0], "x"), "y_values": numeric_cache(xml_series[0], "y")})
    if not skip_render:
        execute("render native XY scatter and caption", [sys.executable, str(SLIDEFLOW), "audit",
                "--deck", str(scatter_deck), "--plan", str(scatter_plan_path), "--template", str(template),
                "--render-dir", str(work / "scatter-preview"), "--out", str(work / "scatter-qa.json"), "--min-font-pt", "9"], checks)
        scatter_render = load(work / "scatter-qa.json")
        assert scatter_render["render"]["status"] == "rendered"
        exported = (work / "scatter-preview" / "exported.txt").read_text(encoding="utf-8")
        assert "Synthetic scatter caption preserves paired observations" in exported
        checks.append({"name": "native scatter caption survives real PDF export", "passed": True})

    checks.append({"name": "presentation-level stale references removed", "passed": True, **check_reference_cleanup()})
    source_shape_evidence = [evidence("E-R", 3, "Synthetic result and Figure 1 caption",
        "Under the synthetic condition, the observed value is 12.5 units. Figure 1 shows this illustrative observation.")]
    collision_source = work / "collision-source.pptx"
    make_start_deck(collision_source)
    source_presentation = Presentation(str(collision_source))
    source_picture = source_presentation.slides[0].shapes.add_picture(io.BytesIO(png_bytes((0, 255, 0))),
                                                                      Inches(0.1), Inches(1.45), Inches(1), Inches(0.625))
    source_presentation.save(collision_source)
    collision_template_path = work / "collision-template.pptx"
    collision_template(collision_template_path)
    collision_plan = {"case_id": case_id, "slides": [{"slide_id": "COLLISION", "role": "content",
        "title": "Synthetic cross-package resources remain independently addressable", "title_evidence_ids": ["E-R"],
        "layout": {"name": "Blank"}, "source_slide": 1, "migration": {"copy_diagram_shapes": True},
        "duration_seconds": 60, "notes": "Inspect source and template assets independently.",
        "evidence": source_shape_evidence, "visuals": [{"source_shape": source_picture.name, "evidence_ids": ["E-R"]}]}]}
    collision_plan_path = work / "collision-plan.json"
    dump(collision_plan_path, collision_plan)
    collision_deck = work / "collision-adapted.pptx"
    execute("clone and rename colliding cross-package picture chart workbook parts", [sys.executable, str(COMPILER),
            "--plan", str(collision_plan_path), "--template", str(collision_template_path), "--start-deck", str(collision_source),
            "--mode", "adapt_start_deck", "--output", str(collision_deck), "--report", str(work / "collision-build.json")], checks)
    with zipfile.ZipFile(collision_deck) as archive:
        package_names = archive.namelist()
        assert len(package_names) == len(set(package_names))
        assert archive.testzip() is None
    reopened = Presentation(str(collision_deck))
    layout_picture = next(shape for shape in reopened.slide_layouts[6].shapes if "PICTURE" in str(shape.shape_type).upper())
    migrated_picture = next(shape for shape in reopened.slides[0].shapes if "PICTURE" in str(shape.shape_type).upper())
    assert layout_picture.image.blob == png_bytes((255, 0, 0))
    assert migrated_picture.image.blob == png_bytes((0, 255, 0))
    layout_chart = next(shape.chart for shape in reopened.slide_layouts[6].shapes if getattr(shape, "has_chart", False))
    assert [str(item) for item in layout_chart.plots[0].categories] == ["TARGET"]
    assert list(layout_chart.series[0].values) == [7]
    collision_build = load(work / "collision-build.json")
    assert collision_build["cross_package_renamed_parts"]
    assert all(item["status"] == "verified" for item in collision_build["slides"][0]["post_save_native_verification"])
    checks.append({"name": "template layout media chart and workbook survive source-name collisions", "passed": True,
                   "renamed_parts": collision_build["cross_package_renamed_parts"]})
    for label, source_reference, excluded in (("excluded", source_picture.name, True), ("nonexistent", "NO-SUCH-SHAPE", False)):
        invalid_plan = copy.deepcopy(collision_plan)
        invalid_plan["slides"][0]["visuals"][0]["source_shape"] = source_reference
        if excluded:
            invalid_plan["slides"][0]["migration"]["exclude_shape_ids"] = [int(source_picture.shape_id)]
        invalid_path = work / f"invalid-source-shape-{label}.json"
        dump(invalid_path, invalid_plan)
        execute(f"reject {label} source_shape instead of recording a false expectation", [sys.executable, str(COMPILER),
                "--plan", str(invalid_path), "--template", str(collision_template_path), "--start-deck", str(collision_source),
                "--mode", "adapt_start_deck", "--output", str(work / f"invalid-source-shape-{label}.pptx"),
                "--report", str(work / f"invalid-source-shape-{label}-build.json")], checks, expected=2)

    source_caption_plan = copy.deepcopy(collision_plan)
    source_caption_plan["slides"][0]["visuals"][0]["caption"] = "Synthetic source picture caption: 12.5 units."
    dump(work / "source-caption-missing-placeholder.json", source_caption_plan)
    execute("reject hidden caption on migrated source shape without actual placeholder", [sys.executable, str(COMPILER),
            "--plan", str(work / "source-caption-missing-placeholder.json"), "--template", str(collision_template_path),
            "--start-deck", str(collision_source), "--mode", "adapt_start_deck",
            "--output", str(work / "source-caption-missing-placeholder.pptx"),
            "--report", str(work / "source-caption-missing-placeholder-build.json")], checks, expected=2)

    fallback_plan = {"case_id": case_id, "slides": [{"slide_id": "FALLBACK", "role": "content",
        "title": "Synthetic CJK text fallback keeps a readable role floor", "title_evidence_ids": ["E-R"],
        "layout": {"name": "Title Only"}, "duration_seconds": 60,
        "notes": "Inspect the actual Chinese text box and its role font floor.", "evidence": source_shape_evidence,
        "bullets": [{"text": "这是用于容量估计与可读性检查的中文合成正文。" * 6, "evidence_ids": ["E-R"]}]}]}
    fallback_path = work / "fallback-cjk.json"
    dump(fallback_path, fallback_plan)
    fallback_deck = work / "fallback-cjk.pptx"
    execute("fit CJK text in a disclosed missing-body textbox", [sys.executable, str(COMPILER), "--plan", str(fallback_path),
            "--template", str(template), "--mode", "from_template", "--output", str(fallback_deck),
            "--report", str(work / "fallback-build.json")], checks)
    assert "这是用于容量估计" in Presentation(str(fallback_deck)).slides[0].shapes[-1].text
    low_font_plan = copy.deepcopy(fallback_plan)
    low_font_plan["slides"][0]["bullets"][0]["font_pt"] = 8
    dump(work / "low-font.json", low_font_plan)
    execute("reject explicit font below the declared body floor", [sys.executable, str(COMPILER), "--plan", str(work / "low-font.json"),
            "--template", str(template), "--mode", "from_template", "--output", str(work / "low-font.pptx"),
            "--report", str(work / "low-font-build.json")], checks, expected=2)

    chart_one = {"kind": "column", "categories": ["A", "B"], "series": [{"name": "Synthetic", "values": [12.5, 12.5]}],
                 "evidence_ids": ["E-R"], "chart_title": "Synthetic bounded result",
                 "caption": "Synthetic chart caption: observed value 12.5 units."}
    chart_two = {"kind": "bar", "categories": ["A", "B"], "series": [{"name": "Synthetic second view", "values": [12.5, 12.5]}],
                 "evidence_ids": ["E-R"], "chart_title": "Synthetic second view"}
    native_table = {"columns": ["Condition", "Value"], "rows": [["Synthetic", 12.5]], "evidence_ids": ["E-R"],
                    "caption": "Synthetic table caption: observed value 12.5 units."}
    def native_slide(slide_id: str, title_text: str, include_text: bool, objects: dict[str, Any]) -> dict[str, Any]:
        result = {"slide_id": slide_id, "role": "content", "title": title_text, "title_evidence_ids": ["E-R"],
                  "layout": {"name": "Title and Content"}, "duration_seconds": 60,
                  "notes": "Inspect native object geometry rather than inferring it from build success.", "evidence": source_shape_evidence}
        if include_text:
            result["bullets"] = [{"text": "Keep the synthetic interpretation inside the single supplied condition.", "evidence_ids": ["E-R"]}]
        result.update(objects)
        return result
    grid_plan = {"case_id": case_id, "slides": [native_slide("GRID1", "Synthetic text and native objects have separate regions", True,
                    {"tables": [native_table], "charts": [chart_one]}),
                    native_slide("GRID2", "Two default native charts occupy distinct regions", False,
                    {"charts": [chart_one, chart_two]})]}
    grid_path = work / "shared-regions.json"
    dump(grid_path, grid_plan)
    grid_deck = work / "shared-regions.pptx"
    execute("partition shared body text table chart and two-chart geometry", [sys.executable, str(COMPILER), "--plan", str(grid_path),
            "--template", str(template), "--mode", "from_template", "--output", str(grid_deck),
            "--report", str(work / "shared-regions-build.json")], checks)
    grid_build = load(work / "shared-regions-build.json")
    assert len(grid_build["shared_region_partitions"]) == 2
    grid_presentation = Presentation(str(grid_deck))
    first_text = flow_module.norm(" ".join(shape.text for shape in grid_presentation.slides[0].shapes
                                           if getattr(shape, "has_text_frame", False)))
    second_text = flow_module.norm(" ".join(shape.text for shape in grid_presentation.slides[1].shapes
                                            if getattr(shape, "has_text_frame", False)))
    assert flow_module.norm(chart_one["caption"]) in first_text
    assert flow_module.norm(native_table["caption"]) in first_text
    assert flow_module.norm(chart_one["caption"]) in second_text
    assert len([item for page in grid_build["slides"] for item in page["objects"] if item.get("purpose", "").endswith("_caption")]) == 3
    def overlap_fraction(first: Any, second: Any) -> float:
        width = max(0, min(first.left + first.width, second.left + second.width) - max(first.left, second.left))
        height = max(0, min(first.top + first.height, second.top + second.height) - max(first.top, second.top))
        smaller = min(first.width * first.height, second.width * second.height)
        return width * height / smaller if smaller else 0
    first_slide = grid_presentation.slides[0]
    body = next(shape for shape in first_slide.shapes if getattr(shape, "has_text_frame", False) and "single supplied condition" in shape.text)
    native_shapes = [shape for shape in first_slide.shapes if getattr(shape, "has_table", False) or getattr(shape, "has_chart", False)]
    assert len(native_shapes) == 2 and all(overlap_fraction(body, shape) == 0 for shape in native_shapes)
    second_charts = [shape for shape in grid_presentation.slides[1].shapes if getattr(shape, "has_chart", False)]
    assert len(second_charts) == 2 and overlap_fraction(second_charts[0], second_charts[1]) == 0
    checks.append({"name": "default body and native objects have zero measured geometric overlap", "passed": True})
    if not skip_render:
        execute("render table and chart captions within shared regions", [sys.executable, str(SLIDEFLOW), "audit",
                "--deck", str(grid_deck), "--plan", str(grid_path), "--template", str(template),
                "--render-dir", str(work / "shared-regions-preview"), "--out", str(work / "shared-regions-qa.json"),
                "--min-font-pt", "9"], checks)
        shared_export = flow_module.norm((work / "shared-regions-preview" / "exported.txt").read_text(encoding="utf-8"))
        assert flow_module.norm(native_table["caption"]) in shared_export
        assert flow_module.norm(chart_one["caption"]) in shared_export
        checks.append({"name": "table and chart captions survive real rendering", "passed": True})

    if not skip_render and (output / "qa_report.json").exists():
        evidence_content = load(output / "evidence_map.json")
        visual_claim = next(claim for record in evidence_content["slides"] for claim in record["claims"] if claim["path"] == "visuals[0]")
        assert visual_claim["data"]["caption"]
        visual_record = next(record for record in evidence_content["slides"] if record["slide_id"] == "S03")
        assert visual_record["visual_assets"][0].get("sha256")
        checks.append({"name": "evidence map preserves exact claim data and image hash", "passed": True})
        unreviewed_output = root / "unreviewed-output"
        shutil.copytree(output, unreviewed_output)
        unreviewed_audit = relocate_root(load(output / "qa_report.json"), output, unreviewed_output)
        unreviewed_audit.pop("review", None)
        unreviewed_audit["scientific_review"] = {"status": "required"}
        dump(unreviewed_output / "qa_report.json", unreviewed_audit)
        execute("complete remains blocked without an explicit per-page scientific and visual review", [sys.executable, str(SLIDEFLOW), "finalize",
                "--case", str(input_dir / "case.json"), "--output-dir", str(unreviewed_output),
                "--deck", str(unreviewed_output / "presentation.pptx"), "--audit", str(unreviewed_output / "qa_report.json"),
                "--draft", str(work / "result-draft.json"), "--status", "complete"], checks)
        assert load(unreviewed_output / "result.json")["status"] == "partial"
        assert any("review record" in item for item in load(unreviewed_output / "delivery_manifest.json")["finalization_failures"])
        for mode in ("pdf-tamper", "stale-png"):
            checked_output = root / mode
            shutil.copytree(output, checked_output)
            audit = relocate_root(load(output / "qa_report.json"), output, checked_output)
            if mode == "pdf-tamper":
                (checked_output / "preview" / "presentation.pdf").write_bytes(b"NOT-A-PDF")
            else:
                audit["render"]["status"] = "partial"
                audit["render"]["png_pages"] = []
                audit["render"]["png_sha256"] = {}
                old_dir = checked_output / "old-run"
                old_dir.mkdir()
                shutil.copy2(checked_output / "preview" / "slide-1.png", old_dir / "slide-1.png")
            dump(checked_output / "qa_report.json", audit)
            execute(f"{mode} cannot obtain complete status", [sys.executable, str(SLIDEFLOW), "finalize",
                    "--case", str(input_dir / "case.json"), "--output-dir", str(checked_output),
                    "--deck", str(checked_output / "presentation.pptx"), "--audit", str(checked_output / "qa_report.json"),
                    "--draft", str(work / "result-draft.json"), "--status", "complete"], checks)
            assert load(checked_output / "result.json")["status"] == "partial"
            if mode == "stale-png":
                assert not any("old-run" in item for item in load(checked_output / "result.json")["previews"])
        retry_script = work / "retry-renderer.py"
        retry_state = work / "retry-renderer.state"
        retry_script.write_text("#!/usr/bin/env python3\nimport pathlib, shutil, sys\n"
            f"state = pathlib.Path({str(retry_state)!r})\n"
            "if not state.exists():\n    state.write_text('attempted')\n    sys.exit(1)\n"
            "out = pathlib.Path(sys.argv[sys.argv.index('--outdir') + 1])\n"
            f"shutil.copy2({str(output / 'preview' / 'presentation.pdf')!r}, out / 'presentation.pdf')\n", encoding="utf-8")
        retry_script.chmod(0o700)
        execute("audit retries one fresh LibreOffice profile after a single conversion failure", [sys.executable, str(SLIDEFLOW), "audit",
                "--deck", str(output / "presentation.pptx"), "--plan", str(plan_path), "--renderer", str(retry_script),
                "--render-dir", str(work / "retry-render"), "--out", str(work / "retry-audit.json")], checks)
        retry_report = load(work / "retry-audit.json")
        attempts = retry_report["render"]["conversion_attempts"]
        assert len(attempts) == 2 and attempts[0]["returncode"] == 1 and attempts[1]["returncode"] == 0
        assert retry_report["render"]["status"] == "rendered"
        checks.append({"name": "retry test reuses previously real-rendered PDF only for control-flow verification", "passed": True})
        for label, tested_deck, tested_plan, tested_template in (("cjk", fallback_deck, fallback_path, template),
                ("shared-regions", grid_deck, grid_path, template),
                ("package-collisions", collision_deck, collision_plan_path, collision_template_path)):
            qa_path = work / f"{label}-qa.json"
            variant_audit = [sys.executable, str(SLIDEFLOW), "audit", "--deck", str(tested_deck),
                    "--plan", str(tested_plan), "--template", str(tested_template), "--render-dir", str(work / f"{label}-preview"),
                    "--out", str(qa_path), "--min-font-pt", "9"]
            if label == "package-collisions":
                variant_audit += ["--build-report", str(work / "collision-build.json")]
            execute(f"real render and audit for {label}", variant_audit, checks)
            rendered_report = load(qa_path)
            if label == "package-collisions":
                comparison = rendered_report["structural"]["native_comparison"]
                assert comparison["status"] == "bound"
                assert comparison["verified_source_shape_reference_count"] == comparison["expected_source_shape_reference_count"] == 1
                assert len(comparison["post_save_native_checks"]) == 3
                checks.append({"name": "audit binds native migration and source_shape verification to exact deck and plan", "passed": True})
            assert rendered_report["structural"]["status"] == "passed"
            assert rendered_report["geometry"]["status"] != "failed"
            assert rendered_report["render"]["status"] == "rendered"
            exported_text_path = Path(rendered_report["render"]["pdf"]).parent / "exported.txt"
            assert not rendered_report["render"]["title_text_not_extracted"], (label,
                    rendered_report["render"]["title_text_not_extracted"],
                    exported_text_path.read_text(encoding="utf-8", errors="replace") if exported_text_path.exists() else "no exported text")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", help="Optional real selftest report path outside the Skill directory")
    parser.add_argument("--artifacts", help="Optional new directory for synthetic rendered artifacts; forbidden inside the Skill")
    parser.add_argument("--skip-render", action="store_true", help="Explicitly skip real LibreOffice integration; reported as skipped")
    parser.add_argument("--prepare-fixtures", action="store_true", help="Prepare and retain explicit synthetic fixtures separately, without full verification")
    parser.add_argument("--fixtures-dir", help="New directory outside the Skill for retained fixtures when --prepare-fixtures is used")
    args = parser.parse_args()
    if args.prepare_fixtures:
        if not args.fixtures_dir:
            parser.error("--prepare-fixtures requires --fixtures-dir")
        root = Path(args.fixtures_dir).resolve()
        skill_root = SCRIPT_DIR.parent.resolve()
        if root == Path(root.anchor) or root == skill_root or skill_root in root.parents or root.exists():
            parser.error("Fixture directory must be a new, non-root directory outside the Skill")
        checks = []
        root.mkdir(parents=True)
        input_dir, pdf, template, figure = make_inputs(root)
        work = root / "work"
        dump(work / "plan.json", make_plan("SYNTHETIC-SELFTEST-NOT-A-FORMAL-CASE", figure))
        execute("prepare explicit synthetic inventory", [sys.executable, str(SLIDEFLOW), "probe",
                "--input-dir", str(input_dir), "--work-dir", str(work), "--output-dir", str(root / "partial-output")], checks)
        record = {"status": "prepared", "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                  "scope": "Explicitly synthetic fixture preparation only; not organizer input, execution, peer review or a score.",
                  "input_dir": str(input_dir), "work_dir": str(work), "root": str(root), "checks": checks,
                  "isolated_runner_usage": "python3 -S -I scripts/stdlib_selftest.py --input-dir PREPARED/input --work-dir PREPARED/work --output-dir PREPARED/stdlib-output --report PREPARED/stdlib-report.json"}
        dump(root / "prepared.json", record)
        if args.report:
            dump(Path(args.report), record)
        print(json.dumps(record, ensure_ascii=False, indent=2))
        return 0
    if args.fixtures_dir:
        parser.error("--fixtures-dir is meaningful only with --prepare-fixtures")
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
            exported_text = flow_module.norm((output / "preview" / "exported.txt").read_text(encoding="utf-8"))
            assert flow_module.norm("Synthetic Figure 1: observed value 12.5 units.") in exported_text
            checks.append({"name": "source figure caption is visible in actual PDF without caption placeholder", "passed": True})
            coverage = audit.get("coverage_evidence", {})
            assert coverage.get("paper_narrative", {}).get("slide_count") == 4
            assert coverage.get("figure_citation", {}).get("evidence_record_count") == 3
            assert coverage.get("export_render", {}).get("png_page_count") == 4
            checks.append({"name": "audit emits six-element rubric coverage evidence", "passed": True})
            review_notes = [
                "Synthetic cover: title/subtitle and contact sheet checked; scientific claim not applicable.",
                "E-M quote was checked on synthetic PDF page 2; rendered title and full protocol bullet checked.",
                "E-R quote and 12.5 units were checked on page 3; synthetic Figure 1 and final image rendering checked.",
                "E-L limitation quote was checked on page 4; the closing scope statement and final rendering checked.",
            ]
            review_record = {"deck_sha256": audit["deck_sha256"], "reviewer": "Synthetic deterministic fixture checks; not human peer review",
                             "reviewed_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                             "method": "Exact fixture strings, numbers, native geometry and actual PDF/PNG checks; development contact sheets inspected separately.",
                             "scientific_review": {"status": "reviewed"},
                             "visual_review": {"status": "reviewed"},
                             "pages": [{"slide": index,
                                        "scientific_status": "not_applicable" if slide_spec.get("role") == "cover" else "reviewed",
                                        "visual_status": "reviewed", "note": review_notes[index - 1]}
                                       for index, slide_spec in enumerate(plan.get("slides", []), 1)]}
            dump(work / "synthetic-review.json", review_record)
            execute("audit binds complete synthetic source and render review to deck hash", [sys.executable, str(SLIDEFLOW), "audit",
                    "--deck", str(deck), "--plan", str(plan_path), "--template", str(template), "--render-dir", str(output / "preview"),
                    "--out", str(output / "qa_report.json"), "--min-font-pt", "9", "--review-record", str(work / "synthetic-review.json")], checks)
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
            reproducibility = load(output / "reproducibility.json")
            assert reproducibility["case_id"] == case_id and reproducibility["status"] == "complete"
            assert reproducibility["deck_sha256"] == audit["deck_sha256"]
            assert reproducibility["png_count"] == len(audit["render"]["png_pages"])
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
            public_qa = load(public_output / "qa_report.json")
            def relocate_audit_paths(value: Any) -> Any:
                if isinstance(value, str):
                    return value.replace(str(output), str(public_output))
                if isinstance(value, list):
                    return [relocate_audit_paths(item) for item in value]
                if isinstance(value, dict):
                    return {key: relocate_audit_paths(item) for key, item in value.items()}
                return value
            dump(public_output / "qa_report.json", relocate_audit_paths(public_qa))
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
            assert public_result["export_artifact"] == "preview/presentation.pdf", public_result
            assert isinstance(public_result["content_map"], list) and len(public_result["content_map"]) == 4
            assert isinstance(public_result["compliance_checks"], dict)
            assert public_result["exceptions"] == []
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
        run_extended_checks(root, work, input_dir, plan_path, output, template, case_id, args.skip_render, checks)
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
            for label, deck_name, report_stem in (("cjk", "fallback-cjk.pptx", "cjk"),
                                                  ("shared-regions", "shared-regions.pptx", "shared-regions"),
                                                  ("native-scatter", "scatter-native.pptx", "scatter")):
                shutil.copy2(work / deck_name, artifact_dir / f"{label}.pptx")
                if not args.skip_render:
                    for suffix in ("-qa.json", "-preview/contact-sheet.png"):
                        candidate = work / f"{report_stem}{suffix}"
                        if not candidate.exists():
                            raise FileNotFoundError(f"Required rendered test artifact missing: {candidate}")
                        shutil.copy2(candidate, artifact_dir / f"{label}{suffix.replace('/', '-')}")
            if not args.skip_render:
                shutil.copytree(work / "scatter-preview", artifact_dir / "native-scatter-preview")
            shutil.copy2(work / "collision-adapted.pptx", artifact_dir / "package-collisions.pptx")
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
