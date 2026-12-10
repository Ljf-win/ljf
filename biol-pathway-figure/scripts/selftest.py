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
    # real flow: S0 ingest writes the early partial result.json first
    r = run([sys.executable, os.path.join(SKILL, "scripts", "ingest.py"),
             "--input", inp, "--output", out, "--work", work])
    assert r.returncode == 0, r.stderr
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
    # deterministic: rebuild -> byte-identical
    r2 = run([sys.executable, os.path.join(SKILL, "scripts",
              "build_chart_svg.py" if chart else "build_svg.py"),
              "--model", model, "--out", os.path.join(out, "figure2.svg")])
    assert r2.returncode == 0
    a = open(os.path.join(out, "figure.svg"), "rb").read()
    b = open(os.path.join(out, "figure2.svg"), "rb").read()
    assert a == b, "SVG build not deterministic"
    # evidence_check: quotes must verify verbatim against the source text
    r = run([sys.executable, os.path.join(SKILL, "scripts", "evidence_check.py"),
             "--model", model, "--input", inp, "--work", work])
    assert r.returncode == 0, r.stderr
    if not chart:
        rep = json.load(open(os.path.join(work, "evidence_report.json")))
        assert all(x["status"] == "verified" for x in rep), \
            f"demo quotes not verbatim: {[x for x in rep if x['status'] != 'verified']}"
    # check.py runs clean
    r = run([sys.executable, os.path.join(SKILL, "scripts", "check.py"),
             "--output", out, "--model", model, "--work", work])
    assert r.returncode == 0, f"check.py failed: {r.stdout} {r.stderr}"
    # finalize assembles the contract
    with open(os.path.join(out, "edit_record.json"), "w") as f:
        json.dump({"case_id": "SYN-DEMO", "edits": []}, f)
    r = run([sys.executable, os.path.join(SKILL, "scripts", "finalize.py"),
             "--input", inp, "--output", out, "--work", work, "--model", model,
             "--pipeline", "render_mpl"])
    assert r.returncode == 0, f"finalize failed: {r.stderr}"
    res = json.load(open(os.path.join(out, "result.json")))
    for k in ("case_id", "status", "editable_source", "export_artifact",
              "content_map", "compliance_checks", "exceptions"):
        assert k in res, f"missing contract field {k}"
    assert res["status"] in ("complete", "partial")
    return f"{'chart' if chart else 'mechanism'} pipeline: model->SVG->PNG+PDF->check->finalize OK, deterministic"


def case_autolayout(tmp):
    """Model WITHOUT coordinates: builder auto-layouts per compartment."""
    inp = stage_inputs(tmp, "normal")
    out, work = os.path.join(tmp, "out"), os.path.join(tmp, "work")
    os.makedirs(out); os.makedirs(work)
    r = run([sys.executable, os.path.join(SKILL, "scripts", "ingest.py"),
             "--input", inp, "--output", out, "--work", work])
    assert r.returncode == 0, r.stderr
    model = json.load(open(os.path.join(DEMO, "demo_model.json")))
    for n in model["entities"]:
        n.pop("x", None); n.pop("y", None)
        n["compartment"] = {
            "BMP2": "comp-ec", "BMPR1A": "comp-pm", "SMAD158": "comp-cy",
            "SMAD7": "comp-cy", "SMAD4": "comp-cy", "SMAD158-SMAD4": "comp-nu",
            "ID1": "comp-nu"}[n["id"]]
    auto_model = os.path.join(work, "auto_model.json")
    json.dump(model, open(auto_model, "w"))
    r = run([sys.executable, os.path.join(SKILL, "scripts", "model_validate.py"),
             "--model", auto_model])
    assert r.returncode == 0, f"auto model invalid: {r.stdout} {r.stderr}"
    r = run([sys.executable, os.path.join(SKILL, "scripts", "build_svg.py"),
             "--model", auto_model, "--out", os.path.join(out, "figure.svg")])
    assert r.returncode == 0, r.stderr
    r = run([sys.executable, os.path.join(SKILL, "scripts", "render_mpl.py"),
             "--model", auto_model, "--outdir", out, "--type", "mechanism"])
    assert r.returncode == 0, r.stderr
    r = run([sys.executable, os.path.join(SKILL, "scripts", "check.py"),
             "--output", out, "--model", auto_model, "--work", work])
    assert r.returncode == 0, f"check.py failed: {r.stdout} {r.stderr}"
    # every entity got coordinates within the canvas
    svg = open(os.path.join(out, "figure.svg")).read()
    for n in model["entities"]:
        assert f'id="node-{n["id"]}"' in svg, f"{n['id']} missing from SVG"
    return "auto-layout: coordinate-free model -> positioned SVG + exports + check OK"


def case_bad_quote(tmp):
    """A paraphrased (non-verbatim) quote must be flagged by evidence_check and
    drive finalize to status=partial. The pipeline itself must not crash."""
    inp = stage_inputs(tmp, "normal")
    out, work = os.path.join(tmp, "out"), os.path.join(tmp, "work")
    os.makedirs(out); os.makedirs(work)
    r = run([sys.executable, os.path.join(SKILL, "scripts", "ingest.py"),
             "--input", inp, "--output", out, "--work", work])
    assert r.returncode == 0, r.stderr
    model = json.load(open(os.path.join(DEMO, "demo_model.json")))
    model["entities"][0]["evidence"]["quote"] = \
        "BMP2 sticks to the receptor (paraphrased, NOT verbatim)"
    bad_model = os.path.join(work, "figure_model.json")
    json.dump(model, open(bad_model, "w"))
    r = run([sys.executable, os.path.join(SKILL, "scripts", "evidence_check.py"),
             "--model", bad_model, "--input", inp, "--work", work])
    assert r.returncode == 0, r.stderr
    rep = json.load(open(os.path.join(work, "evidence_report.json")))
    flagged = [x for x in rep if x["status"] == "not_found"]
    assert flagged, "paraphrased quote was not flagged"
    # pipeline continues; finalize degrades honestly to partial
    for args in (["build_svg.py", "--model", bad_model, "--out",
                  os.path.join(out, "figure.svg")],
                 ["render_mpl.py", "--model", bad_model, "--outdir", out,
                  "--type", "mechanism"]):
        r = run([sys.executable, os.path.join(SKILL, "scripts", args[0])] + args[1:])
        assert r.returncode == 0, r.stderr
    r = run([sys.executable, os.path.join(SKILL, "scripts", "check.py"),
             "--output", out, "--model", bad_model, "--work", work])
    r = run([sys.executable, os.path.join(SKILL, "scripts", "finalize.py"),
             "--input", inp, "--output", out, "--work", work, "--model", bad_model,
             "--pipeline", "render_mpl"])
    assert r.returncode == 0, r.stderr
    res = json.load(open(os.path.join(out, "result.json")))
    assert res["status"] == "partial", f"expected partial, got {res['status']}"
    verb = [c for c in res["compliance_checks"] if c["id"] == "CC-evidence-verbatim"]
    assert verb and verb[0]["status"] == "fail"
    return f"bad-quote: paraphrased quote flagged; finalize degraded to partial ({len(flagged)} flagged)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()
    results = []
    tmp_root = os.path.join(tempfile.gettempdir(), "biol-pathway-selftest")
    shutil.rmtree(tmp_root, ignore_errors=True)
    for name, fn in [("normal", case_pipeline), ("chart", case_pipeline),
                     ("autolayout", case_autolayout),
                     ("empty", case_empty), ("bad-json", case_bad),
                     ("missing-material", case_missing), ("oversize-file", case_oversize),
                     ("bad-quote", case_bad_quote)]:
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
