#!/usr/bin/env python3
"""selftest.py — one-call environment probe for the executing agent.

Renders a minimal schematic and a minimal chart through the real CLI scripts,
verifies them, exports PNG/PDF and reports which optional backends exist.
Run this FIRST in a new container to learn what is available before relying
on any optional tool:

  python /skills/weekly-skill/scripts/selftest.py --work /app/work/selftest

Exit: 0 = core chain (parse-free render + verify) works; 1 = core failure.
Optional-backend absence is reported, never an error.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(HERE)

MODEL = {
    "title": "selftest", "figure_label": "selftest (illustrative)",
    "canvas_width": 640,
    "entities": [
        {"id": "A", "label": "Kinase A", "type": "enzyme",
         "evidence": {"quote": "selftest", "locator": "selftest", "source": "selftest"}},
        {"id": "B", "label": "Substrate B", "type": "substrate",
         "evidence": {"quote": "selftest", "locator": "selftest", "source": "selftest"}},
    ],
    "relations": [
        {"id": "r1", "from": "A", "to": "B", "type": "phosphorylates",
         "direction": "A_to_B",
         "evidence": {"quote": "selftest", "locator": "selftest", "source": "selftest"}},
    ],
}
DATA = {
    "chart_type": "bar", "title": "selftest", "figure_label": "selftest (illustrative)",
    "x": {"label": "cond", "categories": ["c1", "c2"],
          "evidence": {"quote": "selftest", "locator": "selftest", "source": "selftest"}},
    "y": {"label": "value", "min": 0, "max": None,
          "evidence": {"quote": "selftest", "locator": "selftest", "source": "selftest"}},
    "series": [{"name": "s", "values": [1.0, 2.0],
                "evidence": {"quote": "selftest", "locator": "selftest", "source": "selftest"}}],
}


def run(cmd, timeout=120):
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return p.returncode, p.stdout.decode("utf-8", "replace")
    except Exception as e:
        return 127, str(e)


def probe_tools():
    tools = {}
    for exe in ("pdftotext", "pdftoppm", "mutool", "rsvg-convert", "inkscape",
                "chromium", "chromium-browser", "google-chrome", "libreoffice"):
        tools[exe] = bool(shutil.which(exe))
    for mod in ("PIL", "matplotlib", "cairosvg", "pypdf", "fitz"):
        tools["py:" + mod] = importlib.util.find_spec(mod) is not None
    return tools


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/tmp/sci-figure-studio-selftest")
    args = ap.parse_args()
    os.makedirs(args.work, exist_ok=True)

    model_p = os.path.join(args.work, "selftest-model.json")
    data_p = os.path.join(args.work, "selftest-data.json")
    with open(model_p, "w", encoding="utf-8") as fh:
        json.dump(MODEL, fh, ensure_ascii=False)
    with open(data_p, "w", encoding="utf-8") as fh:
        json.dump(DATA, fh, ensure_ascii=False)

    py = sys.executable
    steps = {}

    code, out = run([py, os.path.join(HERE, "model_check.py"), model_p])
    steps["model_check"] = {"exit": code}
    code, out = run([py, os.path.join(HERE, "make_schematic.py"), model_p,
                     "-o", os.path.join(args.work, "fig.svg"),
                     "--skill-root", SKILL_ROOT])
    steps["make_schematic"] = {"exit": code}
    code, out = run([py, os.path.join(HERE, "verify_svg.py"), model_p,
                     os.path.join(args.work, "fig.svg"),
                     "--out", os.path.join(args.work, "verify.json"),
                     "--skill-root", SKILL_ROOT])
    try:
        v = json.loads(out)
        steps["verify_svg"] = {"exit": code, "pass": v.get("pass"),
                               "fail": v.get("fail"), "warn": v.get("warn")}
    except Exception:
        steps["verify_svg"] = {"exit": code, "raw": out[:200]}
    code, out = run([py, os.path.join(HERE, "make_chart.py"), data_p,
                     "-o", os.path.join(args.work, "chart.svg"),
                     "--skill-root", SKILL_ROOT])
    steps["make_chart"] = {"exit": code}
    code, out = run([py, os.path.join(HERE, "verify_svg.py"), data_p,
                     os.path.join(args.work, "chart.svg"),
                     "--out", os.path.join(args.work, "chart-verify.json"),
                     "--skill-root", SKILL_ROOT])
    steps["verify_chart"] = {"exit": code}
    code, out = run([py, os.path.join(HERE, "export_svg.py"),
                     os.path.join(args.work, "fig.svg"),
                     "-o", args.work, "--pdf", "--dpi", "300",
                     "--model", model_p, "--skill-root", SKILL_ROOT])
    export_backend = None
    try:
        rep = json.load(open(os.path.join(args.work, "export_report.json"),
                             encoding="utf-8"))
        export_backend = [a.get("backend") for a in rep.get("artifacts", [])]
    except Exception:
        pass
    steps["export_svg"] = {"exit": code, "artifact_backends": export_backend}

    tools = probe_tools()
    core_ok = all(steps[k]["exit"] == 0 for k in
                  ("model_check", "make_schematic", "verify_svg",
                   "make_chart", "verify_chart"))
    summary = {"core_chain_ok": core_ok, "steps": steps, "tools": tools,
               "work": args.work}
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0 if core_ok else 1


if __name__ == "__main__":
    sys.exit(main())
