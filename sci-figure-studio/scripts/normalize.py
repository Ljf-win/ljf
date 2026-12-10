#!/usr/bin/env python3
"""normalize.py — repair common schema variants of hand-written model.json /
data.json produced by an executing agent, recording every repair in a report.
Normalization never invents scientific content: it only renames fields, maps
documented synonyms and coerces numeric strings. Anything unrecognised is left
in place for model_check to reject.

Usage (CLI, optional — the renderers/checkers normalize automatically):
  python normalize.py model.json [--out model.normalized.json]
                                   [--report normalize_report.json]
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

REL_SYNONYMS = {
    "activate": "activates", "activation": "activates", "activates": "activates",
    "stimulates": "activates", "stimulation": "activates", "induces": "activates",
    "upregulates": "activates", "up-regulates": "activates", "promotes": "activates",
    "enhances": "activates", "increases": "activates", "drives": "activates",
    "inhibit": "inhibits", "inhibition": "inhibits", "inhibits": "inhibits",
    "suppresses": "inhibits", "represses": "inhibits", "blocks": "inhibits",
    "downregulates": "inhibits", "down-regulates": "inhibits", "decreases": "inhibits",
    "reduces": "inhibits", "antagonizes": "inhibits",
    "bind": "binds", "binding": "binds", "binds": "binds", "interacts": "binds",
    "interaction": "binds", "associates": "binds", "association": "binds",
    "complexes": "binds", "recruits": "binds", "recruitment": "binds",
    "modify": "modifies", "modification": "modifies", "modifies": "modifies",
    "phosphorylates": "modifies", "phosphorylation": "modifies",
    "ubiquitinates": "modifies", "ubiquitylates": "modifies",
    "ubiquitination": "modifies", "ubiquitylation": "modifies",
    "acetylates": "modifies", "methylates": "modifies", "cleaves": "modifies",
    "degrades": "modifies", "degradation": "modifies", "hydrolyzes": "modifies",
    "transport": "transports", "transports": "transports", "translocates": "transports",
    "translocation": "transports", "exports": "transports", "imports": "transports",
    "secretes": "transports", "uptake": "transports",
    "indirect": "indirect", "indirect_effect": "indirect", "unknown_mechanism": "indirect",
    "precede": "precedes", "precedes": "precedes", "follows": "precedes",
    "before": "precedes", "then": "precedes", "next": "precedes",
    "contain": "contains", "contains": "contains", "includes": "contains",
    "part_of": "contains", "component_of": "contains", "member_of": "contains",
    "parallel": "parallels", "parallels": "parallels", "correlates": "parallels",
    "correlation": "parallels", "associated_with": "parallels",
}
DIRECTION_SYNONYMS = {
    "a_to_b": "A_to_B", "a->b": "A_to_B", "a→b": "A_to_B", "forward": "A_to_B",
    "ab": "A_to_B", "atob": "A_to_B", "source_to_target": "A_to_B",
    "b_to_a": "B_to_A", "b->a": "B_to_A", "b→a": "B_to_A", "reverse": "B_to_A",
    "ba": "B_to_A", "btoa": "B_to_A", "target_to_source": "B_to_A",
    "both": "bidirectional", "bidirectional": "bidirectional", "bi": "bidirectional",
    "mutual": "bidirectional", "a<->b": "bidirectional", "a↔b": "bidirectional",
    "unknown": "unknown", "unclear": "unknown", "undetermined": "unknown",
    "unspecified": "unknown", "?": "unknown", "none": "unknown",
}
CHART_SYNONYMS = {
    "bar": "bar", "bar_chart": "bar", "barchart": "bar", "column": "bar",
    "grouped_bar": "grouped_bar", "groupedbar": "grouped_bar",
    "grouped_bar_chart": "grouped_bar", "grouped": "grouped_bar",
    "stacked_bar": "stacked_bar", "stackedbar": "stacked_bar",
    "stacked": "stacked_bar", "stacked_bar_chart": "stacked_bar",
    "line": "line", "line_chart": "line", "linechart": "line",
    "line_plot": "line", "lineplot": "line",
    "scatter": "scatter", "scatter_plot": "scatter", "scatterplot": "scatter",
    "scatter_chart": "scatter",
}


def _as_list(v):
    if v is None:
        return []
    if isinstance(v, list):
        return v
    if isinstance(v, dict):
        return list(v.values())
    return []


def _pick(d, keys):
    for k in keys:
        if isinstance(d, dict) and k in d and d[k] not in (None, ""):
            return d[k], k
    return None, None


def _norm_evidence(ev, rep, path):
    if isinstance(ev, str):
        rep.append("%s: evidence string -> evidence.quote" % path)
        return {"quote": ev}
    if not isinstance(ev, dict):
        return {}
    out = dict(ev)
    q, qk = _pick(out, ["quote", "text", "citation", "sentence", "passage", "excerpt"])
    if qk and qk != "quote":
        out["quote"] = q
        rep.append("%s: evidence.%s -> evidence.quote" % (path, qk))
    loc, lock = _pick(out, ["locator", "location", "page", "section", "position"])
    if lock and lock != "locator":
        out["locator"] = loc
        rep.append("%s: evidence.%s -> evidence.locator" % (path, lock))
    src, srck = _pick(out, ["source", "source_id", "ref", "reference", "doi", "file"])
    if srck and srck != "source":
        out["source"] = src
        rep.append("%s: evidence.%s -> evidence.source" % (path, srck))
    return out


def normalize_model(model):
    """Repair a schematic model dict in place; returns repair report list."""
    rep = []
    if not isinstance(model, dict):
        return rep
    # top-level aliases
    for canonical, aliases in [
        ("entities", ["nodes", "entity_list", "entity", "items"]),
        ("relations", ["edges", "links", "relationships", "relation", "arcs"]),
        ("groups", ["complexes", "clusters", "group_list"]),
    ]:
        if canonical not in model:
            v, k = _pick(model, aliases)
            if k:
                model[canonical] = v
                rep.append("model: %s -> %s" % (k, canonical))
    # entities
    ents = _as_list(model.get("entities"))
    new_ents = []
    for i, e in enumerate(ents):
        if isinstance(e, str):
            e = {"id": e, "label": e}
            rep.append("entity[%d]: string -> object" % i)
        if not isinstance(e, dict):
            continue
        e = dict(e)
        eid, eidk = _pick(e, ["id", "eid", "key", "name", "label"])
        if eidk and eidk != "id":
            e["id"] = str(eid)
            rep.append("entity[%s]: %s -> id" % (eid, eidk))
        lab, labk = _pick(e, ["label", "name", "title", "text"])
        if labk and labk != "label":
            e["label"] = lab
            rep.append("entity[%s]: %s -> label" % (e.get("id"), labk))
        e.setdefault("label", e.get("id", ""))
        typ, typk = _pick(e, ["type", "kind", "role", "category", "etype"])
        if typk and typk != "type":
            e["type"] = typ
            rep.append("entity[%s]: %s -> type" % (e.get("id"), typk))
        ev = e.get("evidence")
        if ev is None:
            for k in ("ev", "citation", "source_text"):
                if k in e:
                    ev = e.pop(k)
                    rep.append("entity[%s]: %s -> evidence" % (e.get("id"), k))
                    break
        if ev is not None:
            e["evidence"] = _norm_evidence(ev, rep, "entity[%s]" % e.get("id"))
        if "evidence" not in e and (e.get("quote") or e.get("text")):
            q = e.pop("quote", None) or e.pop("text", None)
            e["evidence"] = _norm_evidence(
                {"quote": q, "locator": e.pop("locator", ""),
                 "source": e.pop("source", "")}, rep, "entity[%s]" % e.get("id"))
            rep.append("entity[%s]: top-level quote -> evidence" % e.get("id"))
        new_ents.append(e)
    if new_ents or model.get("entities"):
        model["entities"] = new_ents
    # relations
    rels = _as_list(model.get("relations"))
    new_rels = []
    for i, r in enumerate(rels):
        if not isinstance(r, dict):
            continue
        r = dict(r)
        rid, ridk = _pick(r, ["id", "rid", "key", "name"])
        if ridk and ridk != "id":
            r["id"] = str(rid)
            rep.append("relation[%d]: %s -> id" % (i, ridk))
        r.setdefault("id", "r%d" % (i + 1))
        for canonical, aliases in [
            ("from", ["source", "subject", "src", "from_entity", "a", "upstream"]),
            ("to", ["target", "object", "dst", "to_entity", "b", "downstream"]),
        ]:
            if canonical not in r or not r.get(canonical):
                v, k = _pick(r, aliases)
                if k:
                    r[canonical] = v
                    rep.append("relation[%s]: %s -> %s" % (r["id"], k, canonical))
        t, tk = _pick(r, ["type", "kind", "predicate", "relation", "rel", "interaction"])
        if tk and tk != "type":
            r["type"] = t
            rep.append("relation[%s]: %s -> type" % (r["id"], tk))
        if isinstance(r.get("type"), str):
            key = r["type"].strip().lower().replace(" ", "_").replace("-", "_")
            if key in REL_SYNONYMS and REL_SYNONYMS[key] != r["type"]:
                rep.append("relation[%s]: type %s -> %s" % (r["id"], r["type"], REL_SYNONYMS[key]))
                r["type"] = REL_SYNONYMS[key]
        d, dk = _pick(r, ["direction", "dir", "arrow", "sign"])
        if dk and dk != "direction":
            r["direction"] = d
            rep.append("relation[%s]: %s -> direction" % (r["id"], dk))
        if isinstance(r.get("direction"), str):
            key = r["direction"].strip().lower().replace(" ", "_")
            if key in DIRECTION_SYNONYMS and DIRECTION_SYNONYMS[key] != r["direction"]:
                rep.append("relation[%s]: direction %s -> %s"
                           % (r["id"], r["direction"], DIRECTION_SYNONYMS[key]))
                r["direction"] = DIRECTION_SYNONYMS[key]
        ev = r.get("evidence")
        if ev is None:
            for k in ("ev", "citation", "source_text"):
                if k in r:
                    ev = r.pop(k)
                    rep.append("relation[%s]: %s -> evidence" % (r["id"], k))
                    break
        if ev is not None:
            r["evidence"] = _norm_evidence(ev, rep, "relation[%s]" % r["id"])
        if "evidence" not in r and (r.get("quote") or r.get("text")):
            q = r.pop("quote", None) or r.pop("text", None)
            r["evidence"] = _norm_evidence(
                {"quote": q, "locator": r.pop("locator", ""),
                 "source": r.pop("source", "")}, rep, "relation[%s]" % r["id"])
            rep.append("relation[%s]: top-level quote -> evidence" % r["id"])
        new_rels.append(r)
    if new_rels or model.get("relations"):
        model["relations"] = new_rels
    # groups
    grps = _as_list(model.get("groups"))
    new_grps = []
    for i, g in enumerate(grps):
        if not isinstance(g, dict):
            continue
        g = dict(g)
        g.setdefault("id", "g%d" % (i + 1))
        mem, memk = _pick(g, ["members", "entities", "nodes", "children", "contains"])
        if memk and memk != "members":
            g["members"] = mem
            rep.append("group[%s]: %s -> members" % (g["id"], memk))
        if "evidence" in g:
            g["evidence"] = _norm_evidence(g["evidence"], rep, "group[%s]" % g["id"])
        new_grps.append(g)
    if new_grps or model.get("groups"):
        model["groups"] = new_grps
    # derive groups from contains relations when no groups declared
    if not model.get("groups"):
        derived = {}
        for r in model.get("relations") or []:
            if r.get("type") == "contains":
                derived.setdefault(r.get("from"), []).append(r.get("to"))
        if derived:
            model["groups"] = [{"id": "group-%d" % (i + 1), "label": str(parent),
                                "members": [parent] + [m for m in members if m],
                                "evidence": {}}
                               for i, (parent, members) in enumerate(derived.items())]
            rep.append("model: derived %d group(s) from contains relations" % len(derived))
    return rep


def normalize_data(d):
    """Repair a chart data dict in place; returns repair report list."""
    rep = []
    if not isinstance(d, dict):
        return rep
    ct, ctk = _pick(d, ["chart_type", "type", "plot", "kind", "chart"])
    if ctk and ctk != "chart_type":
        d["chart_type"] = ct
        rep.append("data: %s -> chart_type" % ctk)
    if isinstance(d.get("chart_type"), str):
        key = d["chart_type"].strip().lower().replace(" ", "_").replace("-", "_")
        if key in CHART_SYNONYMS and CHART_SYNONYMS[key] != d["chart_type"]:
            rep.append("data: chart_type %s -> %s" % (d["chart_type"], CHART_SYNONYMS[key]))
            d["chart_type"] = CHART_SYNONYMS[key]
    x = d.get("x")
    if not isinstance(x, dict):
        # tolerate x given as a plain list of categories/values
        if isinstance(x, list):
            d["x"] = {"categories": x}
            rep.append("data: x list -> x.categories")
            x = d["x"]
        else:
            d["x"] = {}
            x = d["x"]
    cats, cak = _pick(x, ["categories", "labels", "x_labels", "ticks", "names"])
    if cak and cak != "categories":
        x["categories"] = cats
        rep.append("data.x: %s -> categories" % cak)
    xv, xvk = _pick(x, ["values", "x_values", "data"])
    if xvk and xvk != "values":
        x["values"] = xv
        rep.append("data.x: %s -> values" % xvk)
    if not x.get("label"):
        xl, xlk = _pick(x, ["axis_label", "title", "x_label"])
        if xlk:
            x["label"] = xl
            rep.append("data.x: %s -> label" % xlk)
    y = d.get("y")
    if not isinstance(y, dict):
        d["y"] = y = {}
    for bound in ("min", "max"):
        if isinstance(y.get(bound), str):
            try:
                y[bound] = float(y[bound])
                rep.append("data.y: %s string -> number" % bound)
            except ValueError:
                y.pop(bound, None)
                rep.append("data.y: dropped non-numeric %s" % bound)
    if not y.get("label"):
        yl, ylk = _pick(y, ["axis_label", "title", "y_label"])
        if ylk:
            y["label"] = yl
            rep.append("data.y: %s -> label" % ylk)
    ser, serk = _pick(d, ["series", "datasets", "data_series", "lines", "bars"])
    if serk and serk != "series":
        d["series"] = ser
        rep.append("data: %s -> series" % serk)
    new_series = []
    for i, s in enumerate(_as_list(d.get("series"))):
        if not isinstance(s, dict):
            continue
        s = dict(s)
        nm, nmk = _pick(s, ["name", "label", "id", "title", "key"])
        if nmk and nmk != "name":
            s["name"] = nm
            rep.append("series[%d]: %s -> name" % (i, nmk))
        vals, valk = _pick(s, ["values", "data", "y", "y_values", "points"])
        if valk and valk != "values":
            s["values"] = vals
            rep.append("series[%s]: %s -> values" % (s.get("name"), valk))
        if s.get("errors") is None:
            err, errk = _pick(s, ["error", "error_bars", "errorbar", "sd", "sem", "stderr"])
            if errk:
                s["errors"] = err
                rep.append("series[%s]: %s -> errors" % (s.get("name"), errk))
                if errk in ("sd", "sem") and not d.get("error_kind"):
                    d["error_kind"] = errk
        ev = s.get("evidence")
        if ev is not None:
            s["evidence"] = _norm_evidence(ev, rep, "series[%s]" % s.get("name"))
        new_series.append(s)
    if new_series or d.get("series"):
        d["series"] = new_series
    return rep


def looks_like_chart(d):
    """Heuristic: chart-data vs schematic model."""
    if not isinstance(d, dict):
        return False
    if d.get("chart_type") or d.get("series") or d.get("datasets") \
            or d.get("data_series"):
        return True
    if d.get("entities") or d.get("nodes") or d.get("relations") \
            or d.get("edges"):
        return False
    if isinstance(d.get("x"), (dict, list)) and isinstance(d.get("y"), dict) \
            and isinstance(d.get("type"), str):
        key = d["type"].strip().lower().replace(" ", "_").replace("-", "_")
        return key in CHART_SYNONYMS
    return False


def normalize_file(path, out=None, report=None):
    with open(path, "r", encoding="utf-8-sig") as fh:
        obj = json.load(fh)
    if not isinstance(obj, dict):
        raise ValueError("not a JSON object")
    if looks_like_chart(obj):
        rep = normalize_data(obj)
        kind = "chart-data"
    else:
        rep = normalize_model(obj)
        kind = "model"
    dest = out or path
    with open(dest, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)
    if report:
        with open(report, "w", encoding="utf-8") as fh:
            json.dump({"kind": kind, "input": path, "output": dest,
                       "repairs": rep}, fh, ensure_ascii=False, indent=1)
    return {"kind": kind, "written": dest, "n_repairs": len(rep), "repairs": rep}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--out", default=None)
    ap.add_argument("--report", default=None)
    args = ap.parse_args()
    res = normalize_file(args.path, out=args.out, report=args.report)
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
