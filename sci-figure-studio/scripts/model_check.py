#!/usr/bin/env python3
"""model_check.py - pre-render validation of a figure model (model.json).

Errors refuse the model (the renderer refuses them too). Warnings are honest
scientific states (entity without quote, unknown direction, layout cycle) and
must be carried into result.json, never "fixed" by inventing evidence.

Usage:
  python model_check.py model.json [--skill-root /skills/weekly-skill]

Exit: 0 = no errors (warnings allowed); 1 = errors present.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fig_lib import check_model  # noqa: E402
from normalize import normalize_model  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("--skill-root", default=None)
    args = ap.parse_args()

    try:
        with open(args.model, "r", encoding="utf-8-sig") as fh:
            model = json.load(fh)
    except Exception as e:
        print(json.dumps({"errors": ["cannot_read_model:%s" % e], "warns": []}))
        return 1

    repairs = normalize_model(model)
    findings = check_model(model)
    if repairs:
        findings = dict(findings)
        findings["normalized"] = repairs
    print(json.dumps(findings, indent=1))
    return 0 if not findings["errors"] else 1


if __name__ == "__main__":
    sys.exit(main())
