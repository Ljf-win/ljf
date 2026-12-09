#!/usr/bin/env python3
"""model_template.py — scaffold figure_model.json / chart_model.json skeletons.

The agent FILLS this skeleton instead of writing the model from scratch, which
saves requests and prevents schema drift. Every placeholder carries a hint on
what to put there. Coordinates are optional: omit x/y and the builder places
nodes by compartment automatically (see build_svg.py auto_layout).

Usage:
  python3 model_template.py --kind mechanism --out /app/work/figure_model.json
  python3 model_template.py --kind chart --out /app/work/chart_model.json
"""
import argparse
import json
import sys

MECHANISM = {
    "meta": {
        "title": "<figure title: what mechanism this figure states>",
        "note": "<workorder source: figure id / panel from task.md or figure-workorder.json>",
        "schema_version": "figure-model/v1",
    },
    "compartments": [
        {"id": "comp-ec", "name": "Extracellular", "band_y0": 40, "band_y1": 200,
         "evidence": {"locator": "<material path>#<page/para>", "quote": "<verbatim quote placing the compartment>"}},
        {"id": "comp-pm", "name": "Plasma membrane", "band_y0": 200, "band_y1": 260},
        {"id": "comp-cy", "name": "Cytoplasm", "band_y0": 260, "band_y1": 640},
        {"id": "comp-nu", "name": "Nucleus", "band_y0": 640, "band_y1": 950},
    ],
    "entities": [
        {"id": "E1", "type": "<gene|protein|complex|small_molecule|cell_type|organelle|receptor|other>",
         "label": "<name exactly as in source>", "compartment": "comp-ec",
         "evidence": {"locator": "<material path>#<page/para>", "quote": "<verbatim quote naming the entity>"}},
        {"id": "E2", "type": "protein", "label": "", "compartment": "comp-cy",
         "evidence": {"locator": "", "quote": ""}},
    ],
    "relations": [
        {"id": "R1", "source": "E1", "target": "E2",
         "semantics": "<activate|inhibit|phosphorylate|ubiquitinate|modify|bind|transport|convert|recruit|unknown>",
         "evidence_strength": "<direct|inferred|uncertain>",
         "edge_label": "<P|Ub|Me|Ac|? or empty>",
         "feedback": False,
         "evidence": {"locator": "<material path>#<page/para>", "quote": "<verbatim quote stating the interaction AND its direction/sign>"}},
    ],
    "data_encodings": [
        {"channel": "shape", "rule": "entity type",
         "mapping": {"gene": "ellipse (italic)", "protein": "rounded rectangle",
                     "complex": "hexagon", "small_molecule": "circle",
                     "receptor": "rounded rect straddling the membrane band"}},
        {"channel": "arrow_head", "rule": "interaction semantics",
         "mapping": {"activate": "closed triangle", "inhibit": "bar",
                     "modify/phosphorylate/ubiquitinate": "circle + letter",
                     "bind": "no head", "transport": "open triangle", "unknown": "open triangle dashed + ?"}},
    ],
    "legend": [
        {"id": "L1", "title": "Entity types", "kind": "entity_type"},
        {"id": "L2", "title": "Interaction semantics", "kind": "relation_type"},
    ],
}

CHART = {
    "title": "<chart title>",
    "chart_type": "<bar|line|scatter>",
    "categories": ["<category 1>", "<category 2>"],
    "x_axis_label": "<label with unit if any>",
    "y_axis_label": "<label with unit>",
    "unit_note": "<unit text shown under the legend>",
    "zero_anchor": True,
    "series": [
        {"id": "s1", "name": "<series name from data header>",
         "values": [0, 0],
         "errors": [0, 0],
         "point_evidence": {
             "0": {"locator": "<data file>#<row/column>", "value": 0},
             "1": {"locator": "<data file>#<row/column>", "value": 0},
         }},
    ],
    "note": "<where the numbers come from: file + table/rows; never read off a rendered image>",
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", choices=["mechanism", "chart"], default="mechanism")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    skeleton = MECHANISM if args.kind == "mechanism" else CHART
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(skeleton, f, ensure_ascii=False, indent=1)
    print(f"template written: {args.out} ({args.kind})")
    print("Fill every <...> placeholder; keep locator+quote for EVERY entity/relation;")
    print("omit x/y coordinates to use deterministic auto-layout, or set explicit x/y.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
