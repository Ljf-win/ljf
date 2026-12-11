#!/usr/bin/env python3
"""Run the real workflow with third-party Python site packages isolated.

This runner never imports python-pptx, Pillow, PyMuPDF or jsonschema. Fixtures are
prepared separately by scripts/selftest.py; preparation and runtime verification
are deliberately separated. Use explicitly synthetic fixtures, not organizer cases.
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
PREFIX = [sys.executable, "-S", "-I"]


def dump(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    value_text = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    temporary = path.with_name(path.name + f".tmp-{os.getpid()}")
    temporary.write_text(value_text, encoding="utf-8")
    os.replace(temporary, path)


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def run(checks: list[dict[str, Any]], name: str, command: list[str], expected: int = 0) -> dict[str, Any]:
    started = time.monotonic()
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    completed = subprocess.run(command, text=True, capture_output=True, timeout=300, env=env)
    record = {"name": name, "passed": completed.returncode == expected,
              "expected_returncode": expected, "actual_returncode": completed.returncode,
              "seconds": round(time.monotonic() - started, 3), "command": command,
              "stdout": completed.stdout[-8000:], "stderr": completed.stderr[-8000:]}
    checks.append(record)
    if completed.returncode != expected:
        raise RuntimeError(name + ": " + completed.stdout[-2500:] + "\n" + completed.stderr[-2500:])
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", required=True, help="Synthetic fixture input directory, not organizer cases")
    parser.add_argument("--work-dir", required=True, help="Synthetic work dir containing inventory.json and plan.json")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--review-record", help="Actual Agent-authored four-page review of this exact fixture/deck")
    parser.add_argument("--artifacts", help="Optional new directory for retained synthetic deliverables")
    parser.add_argument("--skip-render", action="store_true", help="Explicitly skips real rendering and complete finalization")
    args = parser.parse_args()
    input_dir, work, output = Path(args.input_dir).resolve(), Path(args.work_dir).resolve(), Path(args.output_dir).resolve()
    plan, inventory = work / "plan.json", work / "inventory.json"
    case = input_dir / "case.json"
    template = input_dir / "template.pptx"
    for required in (plan, inventory, case, template, input_dir / "synthetic.pdf"):
        if not required.is_file():
            parser.error("Missing synthetic fixture: " + str(required))
    if input_dir == Path("/input").resolve():  # never mistake organizer inputs for this isolated test
        raise ValueError("Use explicitly synthetic fixtures outside /input")
    if output == Path(output.anchor) or output in SCRIPT_DIR.parents or SCRIPT_DIR.parent == output:
        raise ValueError("Refusing unsafe output within the Skill or filesystem root")
    output.mkdir(parents=True, exist_ok=True)
    scope = "Explicitly synthetic, dependency-isolated local verification only; no official fixed-case execution or score."
    checks: list[dict[str, Any]] = []
    try:
        # -I removes environment/user site paths; -S avoids importing third-party site packages.
        for dependency in ("pptx", "PIL", "jsonschema"):
            specification = importlib.util.find_spec(dependency)
            if specification is not None:
                raise RuntimeError("Isolation failed; test would not exercise stdlib-only runtime: " + dependency)
        flow, compiler = SCRIPT_DIR / "slideflow.py", SCRIPT_DIR / "deck_compiler.py"
        run(checks, "inspect real template with python-pptx isolated",
            PREFIX + [str(flow), "inspect-pptx", "--pptx", str(template), "--out", str(work / "stdlib-template.json")])
        inspected = load(work / "stdlib-template.json")
        assert inspected["inspection_backend"] == "stdlib_ooxml" and inspected["package_test"] == "ok"
        run(checks, "validate real synthetic PDF quotes and numeric claims",
            PREFIX + [str(flow), "validate-plan", "--plan", str(plan), "--inventory", str(inventory),
                      "--input-dir", str(input_dir), "--slide-count", "4", "--strict-editorial",
                      "--out", str(work / "stdlib-validation.json")])
        deck, build = output / "presentation.pptx", work / "stdlib-build.json"
        run(checks, "build from real master/layout template using stdlib OOXML",
            PREFIX + [str(compiler), "--plan", str(plan), "--template", str(template), "--mode", "from_template",
                      "--output", str(deck), "--report", str(build)])
        build_record = load(build)
        assert build_record["backend"] == "stdlib_ooxml" and build_record["roundtrip_validation"]["status"] == "passed"
        negative = load(plan)
        negative["slides"][2]["charts"] = [{"kind": "column", "categories": ["Synthetic"],
            "series": [{"name": "Observed", "values": [12.5]}], "evidence_ids": ["E-R"]}]
        bad_plan = work / "stdlib-unsupported-chart-plan.json"
        dump(bad_plan, negative)
        previous = output / "unsupported-chart.pptx"
        run(checks, "unsupported new native chart fails explicitly instead of raster masquerade",
            PREFIX + [str(compiler), "--plan", str(bad_plan), "--template", str(template), "--mode", "from_template",
                      "--output", str(previous), "--report", str(work / "stdlib-unsupported-chart.json")], expected=2)
        assert not previous.exists() and load(work / "stdlib-unsupported-chart.json")["error"].startswith("DeckError: feature_not_available")
        qa_path, preview = output / "qa_report.json", output / "preview"
        audit_command = PREFIX + [str(flow), "audit", "--deck", str(deck), "--plan", str(plan), "--template", str(template),
                                  "--build-report", str(build), "--render-dir", str(preview), "--out", str(qa_path), "--min-font-pt", "9"]
        if args.skip_render:
            audit_command += ["--renderer", str(work / "intentionally-unavailable-renderer")]
        if args.review_record:
            audit_command += ["--review-record", str(Path(args.review_record).resolve())]
        run(checks, "audit final stdlib PPTX and inspect real Office export" if not args.skip_render else "honest skipped-render path",
            audit_command)
        qa = load(qa_path)
        assert qa["structural"]["inspection"]["inspection_backend"] == "stdlib_ooxml"
        assert qa["structural"]["status"] == "passed"
        assert qa["structural"]["inspection"]["slide_count"] == 4
        assert all(slide["notes_nonempty"] and slide["layout_partname"] and slide["master_partname"]
                   for slide in qa["structural"]["inspection"]["slides"])
        if not args.skip_render:
            assert qa["render"]["status"] == "rendered", qa["render"]
            assert qa["render"]["pdf_page_count"] == 4 and len(qa["render"]["png_pages"]) == 4
            assert qa["render"]["backend"] == "stdlib_png", qa["render"].get("backend")
            assert not qa["render"].get("title_text_not_extracted"), qa["render"].get("title_text_not_extracted")
            checks.append({"name": "real LibreOffice PDF/per-page PNG/stdlib contact sheet verified; Agent visual review is separate", "passed": True})
        else:
            checks.append({"name": "real rendering and complete delivery", "passed": None, "status": "explicitly_skipped"})
        draft = work / "stdlib-result-draft.json"
        original = load(plan)
        dump(draft, {"sources": [{"path": "synthetic.pdf", "role": "explicitly synthetic source"}],
                     "uncertainty": ["Local synthetic fixture only; no external scientific validity or competition score."],
                     "changes": [f"Built {len(original['slides'])} slides through the stdlib backend; source plan was not edited by the compiler."]})
        requested_status = "complete" if args.review_record and not args.skip_render else "partial"
        run(checks, "finalize actual output contract without claiming unverified completion",
            PREFIX + [str(flow), "finalize", "--case", str(case), "--output-dir", str(output), "--deck", str(deck),
                      "--audit", str(qa_path), "--draft", str(draft), "--status", requested_status])
        result = load(output / "result.json")
        assert result["status"] == requested_status, result
        if args.artifacts:
            destination = Path(args.artifacts).resolve()
            if destination.exists():
                raise FileExistsError("Refusing to overwrite artifact directory: " + str(destination))
            if destination == SCRIPT_DIR.parent or SCRIPT_DIR.parent in destination.parents:
                raise ValueError("Runtime artifacts must remain outside the Skill")
            shutil.copytree(output, destination)
        checks.append({"name": "all structural/runtime assertions", "passed": True,
                       "details": "Master/layout/theme hashes, notes, editable source, chart failure and output contract observed via actual tool outputs."})
        summary = {"status": "passed", "scope": scope,
                   "isolated_python_arguments": ["-S", "-I"], "third_party_packages_absent": ["pptx", "PIL", "jsonschema"],
                   "deck_sha256": qa["deck_sha256"], "review_record_supplied": bool(args.review_record),
                   "result_status": result["status"], "checks": checks,
                   "summary": {"total": len(checks), "failed": 0, "skipped": sum(item.get("passed") is None for item in checks)}}
        if args.artifacts:
            summary["artifacts"] = str(Path(args.artifacts).resolve())
        dump(Path(args.report), summary)
        print(json.dumps(summary["summary"] | {"report": str(Path(args.report).resolve()), "scope": scope}, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        failure = {"status": "failed", "scope": scope, "error": f"{type(exc).__name__}: {exc}",
                   "checks": checks, "summary": {"total": len(checks), "failed": sum(item.get("passed") is False for item in checks)}}
        dump(Path(args.report), failure)
        print(json.dumps(failure, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
