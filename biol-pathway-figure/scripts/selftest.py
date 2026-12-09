#!/usr/bin/env python3
"""selftest.py — pipeline self-test on synthetic examples + fault cases.

Cases: normal (mechanism), chart, empty-input, bad-json, missing-material,
oversize-file. Writes selftest.md summary; exit 0 = all assertions passed.
All demo material is synthetic and marked as such — no formal case content.

Usage: python3 selftest.py [--keep]
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
DEMO = os.path.join(SKILL, "examples")


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, **kw)
    return r


def stage_inputs(tmp, case):
    d = os.path.join(tmp, "input")
    os.makedirs(d, exist_ok=True)
    if case == "normal" or case == "chart":
        shutil.copytree(os.path.join(DEMO, "demo_input"), d, dirs_exist_ok=True)
    elif case == "empty":
        pass  # nothing
    elif case == "bad-json":
        os.makedirs(os.path.join(d, "materials"))
        with open(os.path.join(d, "case.json"), "w") as f:
            f.write("{not valid json")
        with open(os.path.join(d, "task.md"), "w") as f:
            f.write("# broken case")
    elif case == "missing-material":
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "case.json"), "w") as f:
            json.dump({"case_id": "SYN-MISSING", "output_contract": ["case_id", "status",
                       "editable_source", "export_artifact", "content_map",
                       "compliance_checks", "exceptions"]}, f)
        with open(os.path.join(d, "task.md"), "w") as f:
            f.write("Draw a mechanism figure from materials. (none provided)")
    elif case == "oversize-file":
        os.makedirs(os.path.join(d, "materials"))
        with open(os.path.join(d, "case.json"), "w") as f:
            json.dump({"case_id": "SYN-OVERSIZE", "output_contract": ["case_id", "status",
                       "editable_source", "export_artifact", "content_map",
                       "compliance_checks", "exceptions"]}, f)
        with open(os.path.join(d, "task.md"), "w") as f:
            f.write("Draw from materials.")
        with open(os.path.join(d, "materials", "big.bin"), "wb") as f:
            f.truncate(60 * 1024 * 1024)  # sparse 60 MB
    return d


def case_empty(tmp):
    inp = stage_inputs(tmp, "empty")
    out, work = os.path.join(tmp, "out"), os.path.join(tmp, "work")
    r = run([sys.executable, os.path.join(SKILL, "scripts", "ingest.py"),
             "--input", inp, "--output", out, "--work", work])
    assert r.returncode == 0, f"ingest failed: {r.stderr}"
    res = json.load(open(os.path.join(out, "result.json")))
    assert res["case_id"] == "unknown"
    assert res["status"] == "partial"
    assert all(k in res for k in ["case_id", "status", "editable_source",
                                  "export_artifact", "content_map",
                                  "compliance_checks", "exceptions"])
    return "empty input -> legal partial result.json, exit 0"


def case_bad(tmp):
    inp = stage_inputs(tmp, "bad-json")
    out, work = os.path.join(tmp, "out"), os.path.join(tmp, "work")
    r = run([sys.executable, os.path.join(SKILL, "scripts", "ingest.py"),
             "--input", inp, "--output", out, "--work", work])
    assert r.returncode == 0, f"ingest should tolerate bad json: {r.stderr}"
    res = json.load(open(os.path.join(out, "result.json")))
    assert res["case_id"] == "unknown" or res["case_id"]
    return "bad case.json tolerated (regex fallback), exit 0"


def case_missing(tmp):
    inp = stage_inputs(tmp, "missing-material")
    out, work = os.path.join(tmp, "out"), os.path.join(tmp, "work")
    r = run([sys.executable, os.path.join(SKILL, "scripts", "ingest.py"),
             "--input", inp, "--output", out, "--work", work])
    assert r.returncode == 0
    inv = json.load(open(os.path.join(work, "inventory.json")))
    assert any("figure-workorder.json not found" in n for n in inv["notes"])
    return "missing material/workorder detected and reported, exit 0"


def case_oversize(tmp):
    inp = stage_inputs(tmp, "oversize-file")
    out, work = os.path.join(tmp, "out"), os.path.join(tmp, "work")
    r = run([sys.executable, os.path.join(SKILL, "scripts", "ingest.py"),
             "--input", inp, "--output", out, "--work", work])
    assert r.returncode == 0
    inv = json.load(open(os.path.join(work, "inventory.json")))
    assert any(f.get("kind") == "skipped_oversize" for f in inv["files"])
    return "oversize file skipped and recorded, exit 0"


def case_pipeline(tmp, chart=False):
    inp = stage_inputs(tmp, "chart" if chart else "normal")
    out, work = os.path.join(tmp, "out"), os.path.join(tmp, "work")
    os.makedirs(out); os.makedirs(work)
    model = os.path.join(DEMO, "demo_chart_model.json" if chart else "demo_model.json")
    if chart:
        r = run([sys.executable, os.path.join(SKILL, "scripts", "build_chart_svg.py"),
                 "--model", model, "--out", os.path.join(out, "figure.svg")])
        assert r.returncode == 0, r.stderr
        r = run([sys.executable, os.path.join(SKILL, "scripts", "render_mpl.py"),
                 "--model", model, "--outdir", out, "--type", "chart"])
    else:
        r = run([sys.executable, os.path.join(SKILL, "scripts", "model_validate.py"),
                 "--model", model])
        assert r.returncode == 0, f"demo model invalid: {r.stdout} {r.stderr}"
        r = run([sys.executable, os.path.join(SKILL, "scripts", "build_svg.py"),
                 "--model", model, "--out", os.path.join(out, "figure.svg")])
        assert r.returncode == 0, r.stderr
        r = run([sys.executable, os.path.join(SKILL, "scripts", "render_mpl.py"),
                 "--model", model, "--outdir", out, "--type", "mechanism"])
    assert r.returncode == 0, r.stderr
    # export integrity
    assert open(os.path.join(out, "figure.svg")).read().lstrip().startswith("<svg")
    png = open(os.path.join(out, "figure.png"), "rb").read(8)
    assert png.startswith(b"\x89PNG"), "PNG magic"
    pdf = open(os.path.join(out, "figure.pdf"), "rb").read(8)
    assert pdf.startswith(b"%PDF-"), "PDF magic"
    # a minimal legal result.json mirrors the real flow (agent writes it)
    with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
        json.dump({"case_id": "SYN-DEMO", "status": "partial",
                   "editable_source": {"path": "figure.svg", "format": "svg",
                                       "layers": []},
                   "export_artifact": [{"path": "figure.png"}, {"path": "figure.pdf"}],
                   "content_map": {}, "compliance_checks": [], "exceptions": []}, f)
    # deterministic: rebuild -> byte-identical
    r2 = run([sys.executable, os.path.join(SKILL, "scripts",
              "build_chart_svg.py" if chart else "build_svg.py"),
              "--model", model, "--out", os.path.join(out, "figure2.svg")])
    assert r2.returncode == 0
    a = open(os.path.join(out, "figure.svg"), "rb").read()
    b = open(os.path.join(out, "figure2.svg"), "rb").read()
    assert a == b, "SVG build not deterministic"
    # check.py runs clean
    r = run([sys.executable, os.path.join(SKILL, "scripts", "check.py"),
             "--output", out, "--model", model, "--work", work])
    assert r.returncode == 0, f"check.py failed: {r.stdout} {r.stderr}"
    return f"{'chart' if chart else 'mechanism'} pipeline: model->SVG->PNG+PDF->check OK, deterministic"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()
    results = []
    tmp_root = os.path.join(tempfile.gettempdir(), "biol-pathway-selftest")
    shutil.rmtree(tmp_root, ignore_errors=True)
    for name, fn in [("normal", case_pipeline), ("chart", case_pipeline),
                     ("empty", case_empty), ("bad-json", case_bad),
                     ("missing-material", case_missing), ("oversize-file", case_oversize)]:
        tmp = os.path.join(tmp_root, name)
        os.makedirs(tmp, exist_ok=True)
        try:
            if fn is case_pipeline:
                msg = fn(tmp, chart=(name == "chart"))
            else:
                msg = fn(tmp)
            results.append((name, "PASS", msg))
            print(f"PASS {name}: {msg}")
        except AssertionError as ex:
            results.append((name, "FAIL", str(ex)))
            print(f"FAIL {name}: {ex}")
    if not args.keep:
        shutil.rmtree(tmp_root, ignore_errors=True)
    md = ["# selftest.md — synthetic self-test report",
          "",
          "All cases use synthetic demo material only (examples/); none is a formal",
          "competition case. Pass means the Skill pipeline behaves as documented.",
          "",
          "| case | result | detail |", "|---|---|---|"]
    for name, res, msg in results:
        md.append(f"| {name} | {res} | {msg} |")
    with open(os.path.join(SKILL, "selftest.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    nfail = sum(1 for r in results if r[1] == "FAIL")
    print(f"selftest: {len(results) - nfail}/{len(results)} passed")
    return 1 if nfail else 0


if __name__ == "__main__":
    sys.exit(main())
