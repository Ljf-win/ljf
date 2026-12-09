#!/usr/bin/env python3
"""model_validate.py — schema + scientific sanity checks for figure_model.json.

The agent authors figure_model.json from source evidence; this script catches
structural and traceability defects BEFORE rendering so they cost no re-export
rounds. Errors are numbered and actionable; exit code 0 = valid.

Usage: python3 model_validate.py --model figure_model.json [--json]
"""
import argparse
import json
import os
import re
import sys

ALLOWED_ENTITY_TYPES = {"gene", "protein", "complex", "small_molecule",
                        "cell_type", "organelle", "receptor", "other"}
ALLOWED_SEMANTICS = {"activate", "inhibit", "modify", "phosphorylate",
                     "ubiquitinate", "bind", "transport", "convert",
                     "recruit", "unknown"}
ALLOWED_STRENGTH = {"direct", "inferred", "uncertain"}
MAX_NODES_SINGLE_PANEL = 40


def err(e, msg, item=None):
    loc = f" [{item}]" if item else ""
    e.append(f"{loc} {msg}")


def check(model):
    errors, warnings = [], []
    if not isinstance(model, dict):
        return ["root: must be a JSON object"], []
    for req in ("entities", "relations", "compartments", "legend", "data_encodings"):
        if req not in model:
            errors.append(f"missing required key: {req}")

    ents = model.get("entities") or []
    rels = model.get("relations") or []
    comps = model.get("compartments") or []

    # ---- ids ----------------------------------------------------------------
    ids = [n.get("id") for n in ents if isinstance(n, dict)]
    if len(ids) != len(set(ids)):
        errors.append("entities: duplicate entity id")
    for n in ents:
        i = n.get("id")
        if not i or not re.match(r"^[A-Za-z0-9_\-]+$", str(i)):
            err(errors, "entity id missing or not ^[A-Za-z0-9_-]+$", i)
    rel_ids = [r.get("id") for r in rels if isinstance(r, dict)]
    if rel_ids and len(rel_ids) != len(set(rel_ids)):
        errors.append("relations: duplicate relation id")

    # ---- entities ------------------------------------------------------------
    for n in ents:
        i = n.get("id")
        t = n.get("type")
        if t not in ALLOWED_ENTITY_TYPES:
            err(errors, f"type '{t}' not in {sorted(ALLOWED_ENTITY_TYPES)}", i)
        if not n.get("label"):
            err(errors, "entity has no label", i)
        if t in ("receptor",):
            warnings.append(f"entity '{i}' is a receptor: place it ON the membrane band "
                            "(band_y1 of extracellular compartment).")
        for coord in ("x", "y"):
            v = n.get(coord)
            if v is None:
                continue  # auto-layout: build_svg.py computes positions
            if not isinstance(v, (int, float)):
                err(errors, f"{coord} must be numeric or omitted (auto-layout)", i)
            elif not (0 <= v <= 1600 if coord == "x" else 0 <= v <= 1000):
                err(errors, f"{coord}={v} outside 1600x1000 canvas", i)
        if n.get("x") is None or n.get("y") is None:
            if not n.get("compartment"):
                err(errors, "entity without coordinates must set 'compartment' "
                            "(id of a declared compartment) for auto-layout", i)
        ev = n.get("evidence") or {}
        if not (ev.get("locator") and ev.get("quote")):
            err(errors, "entity lacks evidence.locator and/or evidence.quote "
                        "(every drawn element must trace to the source)", i)
        if t == "gene" and not n.get("italic", True):
            warnings.append(f"gene '{i}': labels are conventionally italic; consider italic=true")

    # ---- relations ------------------------------------------------------------
    for r in rels:
        i = r.get("id")
        sem = r.get("semantics")
        if sem not in ALLOWED_SEMANTICS:
            err(errors, f"semantics '{sem}' not in {sorted(ALLOWED_SEMANTICS)}", i)
        if r.get("source") not in ids:
            err(errors, f"source '{r.get('source')}' not in entity ids", i)
        if r.get("target") not in ids:
            err(errors, f"target '{r.get('target')}' not in entity ids", i)
        if r.get("source") == r.get("target"):
            if not r.get("feedback"):
                err(errors, "self-loop must set feedback=true and draw a return path", i)
        if r.get("evidence_strength") and r.get("evidence_strength") not in ALLOWED_STRENGTH:
            err(errors, f"evidence_strength '{r.get('evidence_strength')}' not in "
                        f"{sorted(ALLOWED_STRENGTH)}", i)
        if sem == "unknown":
            warnings.append(f"relation '{i}': semantics unknown — rendered dashed with '?', "
                            "and must be listed in exceptions.")
        if not r.get("evidence"):
            warnings.append(f"relation '{i}': no evidence object; mark evidence_strength "
                            "and add locator+quote, or file an exception.")
        else:
            ev = r["evidence"]
            if not (ev.get("locator") and ev.get("quote")):
                err(errors, "relation lacks evidence.locator/quote", i)

    # ---- compartments ----------------------------------------------------------
    if comps:
        names = [c.get("name") for c in comps if isinstance(c, dict)]
        if len(names) != len(set(names)):
            errors.append("compartments: duplicate names")
        for c in comps:
            if not c.get("id"):
                errors.append("compartment missing id")
            if not c.get("band_y0") and c.get("band_y0") != 0 or \
               not c.get("band_y1") and c.get("band_y1") != 0:
                errors.append(f"compartment '{c.get('id')}' missing band_y0/band_y1")

    # ---- evidence coverage (score-relevant) -------------------------------------
    n_ev = sum(1 for n in ents if (n.get("evidence") or {}).get("locator"))
    n_rel_ev = sum(1 for r in rels if (r.get("evidence") or {}).get("locator"))
    if len(ents) != n_ev:
        err(errors, f"evidence coverage: {n_ev}/{len(ents)} entities have locator+quote")
    if len(rels) != n_rel_ev:
        err(errors, f"evidence coverage: {n_rel_ev}/{len(rels)} relations have locator+quote")

    # ---- readability -------------------------------------------------------------
    if len(ents) > MAX_NODES_SINGLE_PANEL:
        warnings.append(f"{len(ents)} entities exceed {MAX_NODES_SINGLE_PANEL}: split into "
                        "panels A/B or prune to task-required elements.")

    # ---- overlap detection for agent-supplied coordinates ---------------------------
    placed = [n for n in ents if n.get("x") is not None and n.get("y") is not None]
    for i in range(len(placed)):
        for j in range(i + 1, len(placed)):
            a, b = placed[i], placed[j]
            ax, ay = float(a["x"]), float(a["y"])
            bx, by = float(b["x"]), float(b["y"])
            aw = float(a.get("width", 150)); ah = float(a.get("height", 56))
            bw = float(b.get("width", 150)); bh = float(b.get("height", 56))
            if abs(ax - bx) < (aw + bw) / 2 - 10 and abs(ay - by) < (ah + bh) / 2 - 8:
                warnings.append(f"nodes '{a.get('id')}' and '{b.get('id')}' overlap "
                                f"({ax},{ay}) vs ({bx},{by}): move them apart or omit "
                                "coordinates for auto-layout")

    # ---- cycle check: feedback loops must be declared --------------------------------
    import collections
    g = collections.defaultdict(list)
    for r in rels:
        if r.get("source") and r.get("target") and r.get("source") != r.get("target"):
            g[r["source"]].append(r["target"])
    visiting, done = set(), set()

    def dfs(u):
        visiting.add(u)
        for v in g.get(u, []):
            if v in visiting:
                if not any(r.get("source") == u and r.get("target") == v
                           and r.get("feedback") for r in rels):
                    warnings.append(f"cycle edge '{u}' -> '{v}' is not marked feedback=true")
            elif v not in done:
                dfs(v)
        visiting.remove(u)
        done.add(u)

    for i in ids:
        if i not in done:
            dfs(i)

    # ---- legend consistency --------------------------------------------------------
    legend = model.get("legend") or []
    if not legend:
        warnings.append("legend empty: build_svg.py will generate it from the actual "
                        "entity styles; fill data_encodings for size/width mappings.")
    return errors, warnings


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if not os.path.exists(args.model):
        print(f"ERROR: model not found: {args.model}", file=sys.stderr)
        return 2
    try:
        with open(args.model, "r", encoding="utf-8-sig") as f:
            model = json.load(f)
    except Exception as ex:
        print(f"ERROR: cannot parse JSON: {ex}", file=sys.stderr)
        return 2
    errors, warnings = check(model)
    if args.json:
        print(json.dumps({"valid": not errors, "errors": errors,
                          "warnings": warnings}, ensure_ascii=False, indent=1))
    else:
        for e in errors:
            print(f"ERROR: {e}")
        for w in warnings:
            print(f"WARN: {w}")
        print(f"model check: {len(errors)} errors, {len(warnings)} warnings")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
