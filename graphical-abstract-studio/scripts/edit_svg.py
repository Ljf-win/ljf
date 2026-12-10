#!/usr/bin/env python3
"""Apply declared edits to an existing SVG without redrawing untouched elements.

Usage: python3 edit_svg.py SOURCE.svg OPERATIONS.json --plan plan.json \
  --out-dir /app/output [--basename graphical_abstract] [--dpi 300]

The operation file is an object with an ``operations`` array. Supported edits:
  {"op":"set_text","id":"label-1","value":"new label"}
  {"op":"set_attribute","id":"entity-1","name":"fill","value":"#0072B2"}
  {"op":"set_style","id":"entity-1","properties":{"stroke":"#111111"}}
  {"op":"remove","id":"obsolete-1"}
Every scientific edit must include a source object. Only IDs explicitly targeted
may change. The report records canonical hashes for every untouched ID element.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SVG_NS = "http://www.w3.org/2000/svg"
INKSCAPE_NS = "http://www.inkscape.org/namespaces/inkscape"
LAYERS = ("background", "panels", "entities", "relations", "charts", "labels", "legend", "annotations")


class EditError(ValueError):
    pass


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    return sha256_bytes(Path(path).read_bytes())


def canonical(element):
    """Namespace-normalized semantic representation, independent of XML prefix."""
    tag = element.tag
    attrs = tuple(sorted((str(k), str(v)) for k, v in element.attrib.items()))
    text = element.text or ""
    tail = element.tail or ""
    if not text.strip():
        text = ""
    if not tail.strip():
        tail = ""
    return (tag, attrs, text, tail, tuple(canonical(child) for child in list(element)))


def canonical_hash(element):
    payload = repr(canonical(element)).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def combined_hash(mapping):
    payload = json.dumps(mapping, sort_keys=True, ensure_ascii=True,
                         separators=(",", ":")).encode("ascii")
    return hashlib.sha256(payload).hexdigest()


def index_ids(root):
    result = {}
    for element in root.iter():
        ident = element.get("id")
        if ident:
            if ident in result:
                raise EditError(f"duplicate source SVG id: {ident}")
            result[ident] = element
    return result


def local_name(tag):
    return tag.rsplit("}", 1)[-1]


def ensure_layers(root):
    """Add empty standard layers only when validation requires them."""
    existing = {e.get("id") for e in root.iter() if e.get("id")}
    added = []
    for layer in LAYERS:
        ident = "layer-" + layer
        if ident in existing:
            continue
        group = ET.Element(f"{{{SVG_NS}}}g", {
            "id": ident,
            f"{{{INKSCAPE_NS}}}groupmode": "layer",
            f"{{{INKSCAPE_NS}}}label": layer,
        })
        root.append(group)
        added.append(ident)
    return added


def set_text(element, value):
    if local_name(element.tag) not in {"text", "tspan", "title", "desc"}:
        raise EditError(f"set_text target {element.get('id')!r} is {local_name(element.tag)}, not text")
    children = list(element)
    if children and any(local_name(child.tag) != "tspan" or list(child) for child in children):
        raise EditError(f"set_text target {element.get('id')!r} has non-tspan/nested children; choose a simple text target")
    for child in children:
        element.remove(child)
    element.text = value


def set_style(element, properties):
    style = {}
    for declaration in (element.get("style") or "").split(";"):
        if ":" in declaration:
            key, value = declaration.split(":", 1)
            style[key.strip()] = value.strip()
    for key, value in properties.items():
        if not re.fullmatch(r"[A-Za-z-]+", key):
            raise EditError(f"invalid CSS property: {key!r}")
        if value is None:
            style.pop(key, None)
        else:
            style[key] = str(value)
    element.set("style", ";".join(f"{k}:{style[k]}" for k in sorted(style)))


def apply_operations(root, operations, source_index):
    changed = set()
    records = []
    for position, operation in enumerate(operations):
        if not isinstance(operation, dict):
            raise EditError(f"operations[{position}] must be an object")
        op = operation.get("op")
        ident = operation.get("id")
        if not isinstance(ident, str) or not ident:
            raise EditError(f"operations[{position}] needs a non-empty id")
        if ident in changed:
            raise EditError(f"id {ident!r} is targeted more than once; combine edits")
        if not isinstance(operation.get("source"), dict) or not operation["source"].get("file"):
            raise EditError(f"operation {ident!r} lacks a scientific source.file")
        if ident not in source_index:
            raise EditError(f"target id not found in source SVG: {ident!r}")
        element = source_index[ident]
        before = canonical_hash(element)
        if op == "set_text":
            value = operation.get("value")
            if not isinstance(value, str):
                raise EditError(f"set_text {ident}: value must be a string")
            set_text(element, value)
        elif op == "set_attribute":
            name, value = operation.get("name"), operation.get("value")
            if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.:-]*", name):
                raise EditError(f"set_attribute {ident}: invalid name")
            if name in {"id", "xmlns"} or name.startswith("xmlns:"):
                raise EditError(f"set_attribute {ident}: id/xmlns changes are not allowed")
            if value is None:
                element.attrib.pop(name, None)
            elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
                element.set(name, str(value))
            else:
                raise EditError(f"set_attribute {ident}: value must be scalar or null")
        elif op == "set_style":
            properties = operation.get("properties")
            if not isinstance(properties, dict) or not properties:
                raise EditError(f"set_style {ident}: properties must be a non-empty object")
            set_style(element, properties)
        elif op == "remove":
            parent = next((p for p in root.iter() if element in list(p)), None)
            if parent is None:
                raise EditError(f"remove {ident}: cannot remove SVG root")
            parent.remove(element)
        else:
            raise EditError(f"unsupported op {op!r}; use set_text/set_attribute/set_style/remove")
        changed.add(ident)
        records.append({"op": op, "id": ident, "source": operation["source"],
                        "before_canonical_sha256": before,
                        "after_canonical_sha256": None if op == "remove" else canonical_hash(element)})
    return changed, records


def export_previews(svg_path, out_dir, basename, dpi):
    """Reuse the actual renderer conversion chain; never fabricate exports."""
    from render import Exporter, png_dimensions
    width_mm, height_mm = 240.0, 135.0
    root = ET.parse(svg_path).getroot()
    view_box = (root.get("viewBox") or "").split()
    try:
        if root.get("width", "").endswith("mm") and root.get("height", "").endswith("mm"):
            width_mm = float(root.get("width")[:-2])
            height_mm = float(root.get("height")[:-2])
        elif len(view_box) == 4:
            width_mm = float(view_box[2]) / 6.6667
            height_mm = float(view_box[3]) / 6.6667
    except ValueError:
        pass
    exporter = Exporter(svg_path, out_dir, basename, dpi, (width_mm, height_mm))
    exports = {"svg": {"status": "written", "path": str(svg_path.resolve()),
                       "bytes": svg_path.stat().st_size, "sha256": sha256_file(svg_path),
                       "backend": "source-preserving-edit"}}
    pdf_path = out_dir / f"{basename}.pdf"
    pdf_ok = exporter.direct_pdf(pdf_path)
    if pdf_ok:
        item = {"status": "written", "path": str(pdf_path.resolve()), "bytes": pdf_path.stat().st_size,
                "sha256": sha256_file(pdf_path), "backend": "renderer-export-chain"}
        item.update(exporter.pdf_details(pdf_path))
        exports["pdf"] = item
    else:
        exports["pdf"] = {"status": "missing", "path": str(pdf_path.resolve()),
                          "error": " | ".join(exporter.errors["pdf"])}
    png_path = out_dir / f"{basename}.png"
    if exporter.direct_png(png_path) or exporter.png_fallbacks(png_path, pdf_path if pdf_ok else None):
        exports["png"] = {"status": "written", "path": str(png_path.resolve()),
                          "bytes": png_path.stat().st_size, "sha256": sha256_file(png_path),
                          "dimensions_px": list(png_dimensions(png_path)), "dpi_requested": dpi,
                          "backend": "renderer-export-chain"}
    else:
        exports["png"] = {"status": "missing", "path": str(png_path.resolve()),
                          "error": " | ".join(exporter.errors["png"])}
    return exports, exporter.commands


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("operations")
    parser.add_argument("--plan", required=True)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--basename", default="graphical_abstract")
    parser.add_argument("--dpi", type=int, default=300)
    args = parser.parse_args(argv)
    out_dir = args.out_dir.resolve()
    report_path = out_dir / "source_edit_report.json"
    try:
        if not re.fullmatch(r"[A-Za-z0-9._-]+", args.basename):
            raise EditError("invalid --basename")
        source_path = Path(args.source).resolve()
        source_bytes = source_path.read_bytes()
        operation_spec = json.loads(Path(args.operations).read_text(encoding="utf-8-sig"))
        operations = operation_spec.get("operations") if isinstance(operation_spec, dict) else None
        if not isinstance(operations, list) or not operations:
            raise EditError("operation file must contain a non-empty operations array")
        plan_bytes = Path(args.plan).read_bytes()
        plan = json.loads(plan_bytes.decode("utf-8-sig"))
        case_id = plan.get("meta", {}).get("case_id")
        if not case_id:
            raise EditError("plan.meta.case_id is required")
        ET.register_namespace("", SVG_NS)
        ET.register_namespace("inkscape", INKSCAPE_NS)
        root = ET.fromstring(source_bytes)
        before = index_ids(root)
        before_hashes = {ident: canonical_hash(element) for ident, element in before.items()}
        changed, records = apply_operations(root, operations, before)
        added_layers = ensure_layers(root)
        parents = {child: parent for parent in root.iter() for child in list(parent)}
        affected_containers = set()
        for ident in changed:
            element = before[ident]
            parent = parents.get(element)
            while parent is not None:
                if parent.get("id"):
                    affected_containers.add(parent.get("id"))
                parent = parents.get(parent)
        if added_layers and root.get("id"):
            affected_containers.add(root.get("id"))
        out_dir.mkdir(parents=True, exist_ok=True)
        destination = out_dir / f"{args.basename}.svg"
        if destination == source_path:
            raise EditError("source SVG and destination must be different files (the original must stay readable for hash verification)")
        tree = ET.ElementTree(root)
        ET.indent(tree, space="  ")
        tree.write(destination, encoding="utf-8", xml_declaration=True, short_empty_elements=True)
        # Reparse the actual destination: verification covers serialized output, not just memory.
        after = index_ids(ET.parse(destination).getroot())
        after_hashes = {ident: canonical_hash(element) for ident, element in after.items()}
        untouched = sorted(set(before_hashes) - changed - affected_containers)
        altered = [ident for ident in untouched if before_hashes[ident] != after_hashes.get(ident)]
        verification = "PASS" if not altered else "FAIL"
        exports, commands = export_previews(destination, out_dir, args.basename, args.dpi)
        edit_report = {
            "case_id": case_id, "status": "SUCCESS" if verification == "PASS" else "FAIL",
            "applied": True, "operation": {"status": "APPLIED", "count": len(records)},
            "source": {"path": str(source_path), "sha256": sha256_bytes(source_bytes)},
            "destination": {"path": str(destination.resolve()), "sha256": sha256_file(destination)},
            "changed_ids": sorted(changed), "affected_container_ids": sorted(affected_containers),
            "technical_layer_additions": added_layers,
            "unchanged": {"unchanged_ids": untouched,
                          "unchanged_hash": combined_hash({i: before_hashes[i] for i in untouched}),
                          "unchanged_count": len(untouched),
                          "unchanged_after_sha256": combined_hash({i: after_hashes.get(i) for i in untouched})},
            "verification": {"status": verification, "unexpected_changes": altered,
                             "method": "Canonical subtree SHA256 for every source ID not explicitly targeted"},
            "operations": records,
            "limits": "XML formatting/namespace prefixes may be normalized; scientific content of untouched ID subtrees is hash-verified. Elements without IDs are not independently guaranteed."
        }
        report_path.write_text(json.dumps(edit_report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        render_report = {"status": "success" if all(e.get("status") == "written" for e in exports.values()) else "partial",
                         "case_id": case_id, "plan_sha256": sha256_bytes(plan_bytes),
                         "source_version": str(plan.get("meta", {}).get("version", "")),
                         "dpi": args.dpi, "font": {"status": "inherited-from-source"},
                         "overflow": [], "exports": exports, "backend_commands": commands,
                         "warnings": ["Text overflow is not automatically measured for source-preserving edits; inspect the real PNG/PDF preview."],
                         "limits": {"edit_mode": "existing SVG edited by declared ID operations; no plan re-render"}}
        (out_dir / "render_report.json").write_text(json.dumps(render_report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps({"svg": str(destination), "edit_report": str(report_path),
                          "verification": verification, "changed_ids": sorted(changed)}, ensure_ascii=False))
        return 0 if verification == "PASS" else 1
    except (OSError, ValueError, TypeError, ET.ParseError, json.JSONDecodeError) as exc:
        print(f"edit_svg.py: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
