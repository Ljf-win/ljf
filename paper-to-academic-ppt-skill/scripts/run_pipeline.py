#!/usr/bin/env python3
"""One-command deterministic pipeline for a paper-to-slides case.

This wraps the individual tools so a budget-limited harness agent runs one command
instead of six and still gets a contract-faithful result.json. It never invents a
complete status: "complete" is only chosen when the deck was built, the real render
succeeded, QA is pass/pass_with_warnings and every contract field is present.

Steps (each is skippable when its prerequisite is absent):
  1. case_io.py bootstrap           (reads /input, writes early partial result.json)
  2. validate_outputs.py --evidence-only   (only when a paper index is supplied)
  3. build_deck.py                  (editable presentation.pptx + evidence map)
  4. render_deck.py                 (real LibreOffice PDF + per-page PNG)
  5. validate_outputs.py full       (quote/numeric/geometry/render/contract QA)
  6. case_io.py finalize            (project into the original output_contract)

All intermediate states are written to --work; a failure at any step still leaves the
earlier partial result recoverable.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def run(step: str, argv: list[str], log: list[dict]) -> dict:
    result = {
        "step": step,
        "command": [str(a) for a in argv],
        "started_at": utc_now(),
    }
    completed = subprocess.run(argv, capture_output=True, text=True)
    result["returncode"] = completed.returncode
    result["stdout_tail"] = (completed.stdout or "")[-2000:]
    result["stderr_tail"] = (completed.stderr or "")[-2000:]
    result["finished_at"] = utc_now()
    log.append(result)
    return result


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--input-dir", default="/input")
    parser.add_argument("--case")
    parser.add_argument("--task")
    parser.add_argument("--paper-index")
    parser.add_argument("--dpi", type=int, default=140)
    parser.add_argument("--finalize", action="store_true", help="Run case_io finalize from the payload draft")
    args = parser.parse_args()

    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    log: list[dict] = []

    py = sys.executable
    results: dict[str, dict] = {}

    def py_run(name, *argv):
        results[name] = run(name, [py, str(HERE / name)] + list(argv), log)
        return results[name]

    # 1. bootstrap: only if there is a real /input to inventory.
    case = Path(args.case).resolve() if args.case else Path(args.input_dir).resolve() / "case.json"
    task = Path(args.task).resolve() if args.task else Path(args.input_dir).resolve() / "task.md"
    if case.is_file() or task.is_file():
        boot_argv = ["case_io.py", "bootstrap", "--input-dir", str(Path(args.input_dir).resolve()),
                     "--work", str(work), "--output", str(output)]
        if args.case:
            boot_argv += ["--case", str(case)]
        if args.task:
            boot_argv += ["--task", str(task)]
        py_run(*boot_argv)
    else:
        log.append({"step": "bootstrap", "skipped": "no /input/case.json or task.md; running with the supplied plan only"})

    # 2. evidence precheck when an index exists.
    if args.paper_index:
        idx = Path(args.paper_index).resolve()
        if idx.is_file():
            py_run("validate_outputs.py", "--plan", str(Path(args.plan).resolve()),
                   "--paper-index", str(idx), "--work", str(work), "--output", str(work / "evidence_precheck"),
                   "--evidence-only")
        else:
            log.append({"step": "evidence_precheck", "skipped": "paper index path does not exist"})

    # 3. build.
    build = py_run("build_deck.py", "--plan", str(Path(args.plan).resolve()),
                   "--work", str(work), "--output", str(output))

    # 4. render (only when the editable deck was produced).
    pptx = output / "presentation.pptx"
    render = None
    if pptx.is_file():
        render = py_run("render_deck.py", "--pptx", str(pptx), "--work", str(work),
                        "--output", str(output), "--dpi", str(args.dpi))

    # 5. full QA.
    qa = None
    if pptx.is_file():
        qa_argv = ["validate_outputs.py", "--plan", str(Path(args.plan).resolve())]
        if args.paper_index and Path(args.paper_index).is_file():
            qa_argv += ["--paper-index", str(Path(args.paper_index).resolve())]
        qa_argv += ["--pptx", str(pptx), "--pdf", str(output / "rendered" / "presentation.pdf"),
                    "--png-dir", str(output / "rendered" / "png"),
                    "--work", str(work), "--output", str(output)]
        qa = py_run(*qa_argv)

    # 6. finalize when requested.
    finalize = None
    if args.finalize:
        draft_path = work / "result_payload.draft.json"
        payload_path = work / "result_payload.json"
        if not draft_path.is_file():
            log.append({"step": "finalize", "skipped": "no result_payload.draft.json (build did not complete)"})
        else:
            payload = read_json(draft_path)
            qa_report = output / "qa_report.json"
            qa_status = read_json(qa_report).get("status") if qa_report.is_file() else None
            render_ok = (output / "rendered" / "render_manifest.json").is_file() and (output / "rendered" / "presentation.pdf").is_file()
            # A complete status is honest only when the deck, render and QA all exist.
            if build["returncode"] == 0 and render_ok and qa_status in {"pass", "pass_with_warnings"}:
                payload["status"] = "complete"
                payload["missing_outputs"] = []
            else:
                payload["status"] = "partial"
                payload["missing_outputs"] = [m for m in payload.get("missing_outputs", [])
                                              if not isinstance(m, str) or "not yet finalized" not in m]
                if qa_status not in {"pass", "pass_with_warnings"}:
                    payload["missing_outputs"].append("QA did not reach pass/pass_with_warnings")
            write_json(payload_path, payload)
            finalize = py_run("case_io.py", "finalize", "--work", str(work), "--output", str(output),
                              "--payload", str(payload_path), "--qa", str(output / "qa_report.json"))

    if finalize is not None:
        finalized = (output / "result.json").is_file() and finalize.get("returncode") == 0
    else:
        finalized = (output / "result.json").is_file()
    summary = {
        "schema_version": "pipeline/v1",
        "finished_at": utc_now(),
        "plan": str(Path(args.plan).resolve()),
        "steps": log,
        "built": pptx.is_file(),
        "rendered": (output / "rendered" / "presentation.pdf").is_file(),
        "qa_report": (output / "qa_report.json").is_file(),
        "finalized": finalized,
        "finalize_returncode": finalize.get("returncode") if finalize else None,
    }
    write_json(work / "pipeline_summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))

    # Exit nonzero only when the build itself failed; render/QA issues keep the partial recoverable.
    if build.get("returncode") not in (0, None):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
