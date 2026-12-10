#!/usr/bin/env python3
"""One-command source-bound build, export, preview, verify and delivery.

Pipeline (all steps real, no fabricated outputs):
  1. layout.py  — deterministic geometry + CSV value autofill
  2. render.py  — editable SVG + real PNG/PDF
  3. pptx_export.py — editable PPTX (+ speaker notes) with real preview
  4. validate.py — mechanical checks incl. determinism
  5. finalize.py — result.json with output_contract fields (when --case given)

Usage: python3 run_all.py PLAN --out-dir OUT [--case CASE.json]
            [--basename graphical_abstract] [--dpi 300] [--mode deck|single]
            [--change-log change_log.jsonl] [--task-summary TEXT]
Exit codes: 0 = PASS; 1 = validation FAIL or degraded status; 2 = usage/error.
"""
from __future__ import annotations
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SELF = Path(__file__).resolve()
SCRIPTS = SELF.parent


def run(cmd, timeout=240):
    completed = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return completed


def parse_json(text, default=None):
    if not text:
        return default
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return default


def make_previews(pptx_path, out_dir):
    """Real PPTX rendering via LibreOffice/soffice and pdftoppm. Returns (pdf, png) or Nones."""
    office = shutil.which("libreoffice") or shutil.which("soffice")
    if not office:
        return None, None
    with tempfile.TemporaryDirectory(prefix="ga-pptx-", dir=out_dir) as tmp:
        completed = run([office, "--headless", "--convert-to", "pdf",
                         "--outdir", tmp, str(pptx_path)], timeout=180)
        if completed.returncode != 0:
            return None, None
        generated = Path(tmp) / (pptx_path.stem + ".pdf")
        if not generated.is_file():
            return None, None
        target_pdf = out_dir / "slides.pdf"
        target_pdf.write_bytes(generated.read_bytes())
        png_prefix = out_dir / "slides"
        if shutil.which("pdftoppm"):
            completed = run(["pdftoppm", "-png", "-r", "150", "-singlefile",
                             str(target_pdf), str(png_prefix)], timeout=120)
            target_png = out_dir / "slides.png"
            if completed.returncode == 0 and target_png.is_file():
                return target_pdf, target_png
        return target_pdf, None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan")
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--case")
    parser.add_argument("--basename", default="graphical_abstract")
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--mode", choices=("single", "deck"), default="deck")
    parser.add_argument("--change-log")
    parser.add_argument("--edit-source", help="existing SVG for source-preserving edit; bypasses redraw and PPTX")
    parser.add_argument("--edit-operations", help="JSON operations file; required with --edit-source")
    parser.add_argument("--task-summary", default="Source-bound editable graphical abstract and rendered previews")
    args = parser.parse_args(argv)
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    plan = Path(args.plan).resolve()
    report = {"plan": str(plan), "steps": {}}
    try:
        if not re.fullmatch(r"[A-Za-z0-9._-]+", args.basename):
            raise ValueError("invalid --basename")
        editing = bool(args.edit_source)
        if editing != bool(args.edit_operations):
            raise ValueError("--edit-source and --edit-operations must be supplied together")
        layout_plan = out_dir / "plan.json"
        if editing:
            # Edit mode preserves geometry/text/science; only source paths become absolute.
            completed = run([sys.executable, str(SCRIPTS / "layout.py"), str(plan),
                             "--out", str(layout_plan), "--paths-only"])
            if completed.returncode != 0:
                raise RuntimeError(f"layout.py --paths-only failed: {completed.stderr.strip()}")
            completed = run([sys.executable, str(SCRIPTS / "edit_svg.py"),
                             str(Path(args.edit_source).resolve()), str(Path(args.edit_operations).resolve()),
                             "--plan", str(layout_plan), "--out-dir", str(out_dir),
                             "--basename", args.basename, "--dpi", str(args.dpi)])
            if completed.returncode != 0:
                raise RuntimeError(f"edit_svg.py failed: {completed.stderr.strip()}")
            report["steps"]["source_edit"] = parse_json(completed.stdout, {"status": "ok"})
            cmd = [sys.executable, str(SCRIPTS / "validate.py"), str(layout_plan),
                   "--out-dir", str(out_dir), "--basename", args.basename,
                   "--edit-report", str(out_dir / "source_edit_report.json")]
        else:
            # 1. deterministic layout and real CSV values
            completed = run([sys.executable, str(SCRIPTS / "layout.py"), str(plan),
                             "--out", str(layout_plan)])
            if completed.returncode != 0:
                raise RuntimeError(f"layout.py failed: {completed.stderr.strip()}")
            report["steps"]["layout"] = parse_json(completed.stdout, {"status": "ok"})
            # 2. render SVG + real PNG/PDF
            completed = run([sys.executable, str(SCRIPTS / "render.py"), str(layout_plan),
                             "--out-dir", str(out_dir), "--basename", args.basename,
                             "--dpi", str(args.dpi)])
            if completed.returncode != 0:
                raise RuntimeError(f"render.py failed: {completed.stderr.strip()}")
            report["steps"]["render"] = {"status": "ok"}
            # 3. editable PPTX + notes
            pptx_path = out_dir / f"{args.basename}.pptx"
            completed = run([sys.executable, str(SCRIPTS / "pptx_export.py"), str(layout_plan),
                             "--out", str(pptx_path), "--notes", str(out_dir / "speaker_notes.md"),
                             "--mode", args.mode])
            if completed.returncode != 0:
                raise RuntimeError(f"pptx_export.py failed: {completed.stderr.strip()}")
            report["steps"]["pptx"] = parse_json(completed.stdout, {"status": "ok"})
            # 4. real PPTX previews
            slides_pdf, slides_png = make_previews(pptx_path, out_dir)
            report["steps"]["pptx_preview"] = {"pdf": bool(slides_pdf), "png": bool(slides_png)}
            cmd = [sys.executable, str(SCRIPTS / "validate.py"), str(layout_plan),
                   "--out-dir", str(out_dir), "--basename", args.basename,
                   "--determinism", "--pptx", str(pptx_path)]
            if slides_pdf and slides_png:
                cmd += ["--pptx-preview", str(slides_pdf), str(slides_png)]
        # 5. validate either the redraw or the actual source-preserving edit
        completed = run(cmd, timeout=420)
        check = parse_json(completed.stdout, {})
        report["steps"]["validate"] = {"exit": completed.returncode,
                                       "verdict": check.get("verdict"),
                                       "counts": check.get("counts")}
        if completed.returncode not in (0, 1):
            raise RuntimeError(f"validate.py crashed: {completed.stderr.strip()}")
        # 6. finalize
        if args.case:
            status = "success" if check.get("verdict") == "PASS" else "partial"
            cmd = [sys.executable, str(SCRIPTS / "finalize.py"),
                   "--case", str(Path(args.case).resolve()),
                   "--plan", str(layout_plan), "--out-dir", str(out_dir),
                   "--basename", args.basename, "--status", status,
                   "--mode", args.mode, "--task-summary", args.task_summary]
            if args.change_log and Path(args.change_log).is_file():
                cmd += ["--change-log", args.change_log]
            completed = run(cmd, timeout=120)
            finalize = parse_json(completed.stdout, {})
            report["steps"]["finalize"] = finalize
            if completed.returncode not in (0, 1):
                raise RuntimeError(f"finalize.py crashed: {completed.stderr.strip()}")
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        report["status"] = "error"
        report["error"] = str(exc)
        (out_dir / "run_all_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False))
        return 2
    verdict = report["steps"]["validate"].get("verdict")
    report["status"] = "success" if verdict == "PASS" else "partial"
    (out_dir / "run_all_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
