#!/usr/bin/env python3
"""evidence_check.py — verify that every evidence quote appears VERBATIM in the
source material, so the derivation is genuinely traceable.

- Reads the figure/chart model.
- For each entity/relation (or chart point), takes evidence.quote and the
  locator's path part; opens that source as text (.md/.txt/.csv/...) or the
  extracted PDF text under work/extracted/.
- Normalizes whitespace; quotes containing '...' are split into fragments and
  every fragment must match in order.
- Reports per element: verified | not_found | unreadable_source, plus the
  guessed page marker for PDF extractions.
- Exit code 0 even when quotes fail: the AGENT decides how to repair them
  (replace with an exact substring, or null the quote + record an exception).
  check.py and finalize.py pick the report up for the compliance_checks.

Usage:
  python3 evidence_check.py --model /app/work/figure_model.json \
      --input /input --work /app/work
"""
import argparse
import json
import os
import re
import sys

TEXT_EXT = {".txt", ".md", ".csv", ".tsv", ".yaml", ".yml", ".xml", ".json", ".tex"}


def norm(s):
    if s is None:
        return ""
    return re.sub(r"\s+", " ", s).strip()


def load_source(locator, input_dir, work_dir):
    """Return (text or None, page_anchor_supported or False, note)."""
    if not locator:
        return None, False, "no locator"
    path = locator.split("#", 1)[0].strip()
    if not path:
        return None, False, "empty path in locator"
    candidates = []
    if os.path.isabs(path):
        candidates.append(path)
    else:
        candidates.append(os.path.join(input_dir, path))
        # extracted text for PDF sources
        base = os.path.splitext(os.path.basename(path))[0] + ".txt"
        candidates.append(os.path.join(work_dir, "extracted", base))
    for cand in candidates:
        if os.path.exists(cand) and os.path.isfile(cand):
            try:
                with open(cand, "r", encoding="utf-8-sig", errors="replace") as f:
                    text = f.read(400000)
            except Exception:
                text = None
            if text:
                return text, ("extracted" in cand), cand
    return None, False, "source not readable: " + (path or "?")


def find_quote(text, quote):
    """Check quote (whitespace-normalized) occurs in text. Ellipsis-split."""
    q = norm(quote)
    if not q:
        return None
    t = norm(text)
    fragments = [f for f in re.split(r"\.\.\.|…", q) if f.strip()]
    if not fragments:
        return None
    pos = -1
    for frag in fragments:
        idx = t.find(frag, pos + 1 if pos >= 0 else 0)
        if idx < 0:
            return None
        pos = idx
    return pos


def page_guess(text, pos):
    """Nearest preceding '===== PAGE n =====' marker before pos."""
    if pos is None or pos < 0:
        return None
    markers = [(m.start(), m.group(1)) for m in
               re.finditer(r"===== PAGE (\d+) =====", text) if m.start() <= pos]
    if not markers:
        return None
    return markers[-1][1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    args = ap.parse_args()

    model = json.load(open(args.model, "r", encoding="utf-8-sig"))
    items = []
    for n in model.get("entities", []):
        ev = n.get("evidence") or {}
        items.append({"id": n.get("id"), "kind": "entity",
                      "quote": ev.get("quote"), "locator": ev.get("locator")})
    for r in model.get("relations", []):
        ev = r.get("evidence") or {}
        items.append({"id": r.get("id"), "kind": "relation",
                      "quote": ev.get("quote"), "locator": ev.get("locator")})
    if model.get("chart_type"):
        for s in model.get("series", []):
            for k, p in (s.get("point_evidence") or {}).items():
                items.append({"id": f"{s.get('id')}#{k}", "kind": "datapoint",
                              "quote": None, "locator": p.get("locator"),
                              "value": p.get("value")})
        # chart points verify the VALUE appears in the cited data file
        items = [it for it in items if it["kind"] != "datapoint" or it["locator"]]

    def num_match(text, v):
        if v is None:
            return None
        t = norm(text)
        needle = norm(str(v)).replace(",", ".")
        for pat in (needle, needle + ".0", needle.rstrip("0").rstrip(".")):
            idx = t.find(pat)
            if idx >= 0:
                return idx
        return None

    report = []
    for it in items:
        if it["kind"] == "datapoint":
            text, paged, src_note = load_source(it["locator"], args.input, args.work)
            if text is None:
                report.append({"id": it["id"], "kind": it["kind"],
                               "status": "unreadable_source", "note": src_note})
                continue
            pos = num_match(text, it.get("value"))
            if pos is not None:
                report.append({"id": it["id"], "kind": it["kind"],
                               "status": "verified", "value": it.get("value"),
                               "source": src_note})
            else:
                report.append({"id": it["id"], "kind": it["kind"],
                               "status": "not_found", "value": it.get("value"),
                               "note": "value not found in " + src_note +
                                       "; correct the locator/value from the data file"})
            continue
        if it["quote"] is None:
            report.append({"id": it["id"], "kind": it["kind"],
                           "status": "no_quote", "note": "quote missing"})
            continue
        text, paged, src_note = load_source(it["locator"], args.input, args.work)
        if text is None:
            report.append({"id": it["id"], "kind": it["kind"],
                           "status": "unreadable_source", "note": src_note})
            continue
        pos = find_quote(text, it["quote"])
        if pos is not None:
            pg = page_guess(text, pos) if paged else None
            report.append({"id": it["id"], "kind": it["kind"],
                           "status": "verified", "page": pg,
                           "source": src_note})
        else:
            report.append({"id": it["id"], "kind": it["kind"],
                           "status": "not_found",
                           "quote": it["quote"][:200],
                           "note": "quote does not occur verbatim in " + src_note +
                                   "; replace it with an exact substring or null it"})

    out = os.path.join(args.work, "evidence_report.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    verified = sum(1 for r in report if r["status"] == "verified")
    print(f"evidence_check: {verified}/{len(report)} items verified (verbatim quote "
          f"or data value) -> {out}")
    for r in report:
        if r["status"] not in ("verified", "no_quote"):
            print(f"  [{r['status']}] {r['kind']} {r['id']}: {r.get('note','')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
