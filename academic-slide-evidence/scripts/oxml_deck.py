#!/usr/bin/env python3
"""Dependency-free, editable PPTX construction from a real template.

The module deliberately uses only the Python standard library.  It operates on raw
OPC parts, never invents a theme, and commits an output only after reopening and
validating the completed package.  Its migration code copies OOXML and related
parts; it does not wrap objects from another presentation library.
"""
from __future__ import annotations

import argparse
import copy
import datetime as _datetime
import hashlib
import json
import math
import os
from pathlib import Path
import posixpath
import re
import struct
import sys
import tempfile
from typing import Any, Iterable
from urllib.parse import unquote
import zipfile
from xml.etree import ElementTree as ET

PML = "http://schemas.openxmlformats.org/presentationml/2006/main"
DML = "http://schemas.openxmlformats.org/drawingml/2006/main"
ODREL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKGREL = "http://schemas.openxmlformats.org/package/2006/relationships"
CTNS = "http://schemas.openxmlformats.org/package/2006/content-types"
CHART = "http://schemas.openxmlformats.org/drawingml/2006/chart"
P = "{" + PML + "}"
A = "{" + DML + "}"
R = "{" + ODREL + "}"
PR = "{" + PKGREL + "}"
CT = "{" + CTNS + "}"
C = "{" + CHART + "}"
REL_SUFFIX = ODREL + "/"
SLIDE_CT = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
NOTES_CT = "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"
NOTES_MASTER_CT = "application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml"
XML_CT = "application/xml"

for _prefix, _uri in (("a", DML), ("p", PML), ("r", ODREL), ("c", CHART), ("", PKGREL)):
    ET.register_namespace(_prefix, _uri)


class DeckError(ValueError):
    """A build error which is safe to expose in the JSON failure report."""


def _now() -> str:
    return _datetime.datetime.now(_datetime.timezone.utc).isoformat()


def _norm(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_json(path: str | Path, value: Any) -> None:
    target = Path(path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=target.name + ".tmp-", dir=str(target.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _xml(root: ET.Element) -> bytes:
    # Some consumers (including LibreOffice) require the OPC container vocabularies
    # as default namespaces rather than arbitrary ns0 prefixes.
    if root.tag.startswith(CT):
        ET.register_namespace("", CTNS)
    elif root.tag.startswith(PR):
        ET.register_namespace("", PKGREL)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True, short_empty_elements=True)


def _sub(parent: ET.Element, tag: str, **attributes: Any) -> ET.Element:
    clean = {key.rstrip("_"): str(value) for key, value in attributes.items() if value is not None}
    return ET.SubElement(parent, tag, clean)


def _partname(part: str) -> str:
    return "/" + part.lstrip("/")


def _rels_name(part: str) -> str:
    if not part:
        return "_rels/.rels"
    return posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")


def _rels_source(name: str) -> str:
    if name == "_rels/.rels":
        return ""
    match = re.fullmatch(r"(.*)/_rels/([^/]+)\.rels", name)
    if not match:
        raise DeckError("Invalid relationship part name: " + name)
    return posixpath.join(match.group(1), match.group(2))


def _resolve_target(source_part: str, target: str) -> str:
    """Resolve an internal OPC URI and reject traversal outside the package."""
    raw = unquote(target.split("#", 1)[0].split("?", 1)[0]).replace("\\", "/")
    if not raw:
        raise DeckError("Empty internal relationship target")
    if raw.startswith("/"):
        resolved = posixpath.normpath(raw.lstrip("/"))
    else:
        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(source_part), raw))
    if resolved in ("", ".", "..") or resolved.startswith("../") or resolved.startswith("/"):
        raise DeckError(f"Unsafe relationship target {target!r} from {source_part!r}")
    return resolved


def _relative_target(source_part: str, target_part: str) -> str:
    return posixpath.relpath(target_part, posixpath.dirname(source_part) or ".")


def _new_relationships() -> ET.Element:
    return ET.Element(PR + "Relationships")


def _relationship_map(root: ET.Element) -> dict[str, ET.Element]:
    result: dict[str, ET.Element] = {}
    for rel in list(root):
        if rel.tag != PR + "Relationship":
            continue
        rid = rel.get("Id", "")
        if not rid or rid in result:
            raise DeckError("Missing or duplicate relationship Id")
        result[rid] = rel
    return result


def _next_rid(root: ET.Element) -> str:
    used = _relationship_map(root)
    number = 1
    while f"rId{number}" in used:
        number += 1
    return f"rId{number}"


def _add_rel(root: ET.Element, source_part: str, target_part: str | None, reltype: str,
             external_target: str | None = None, rid: str | None = None) -> str:
    rid = rid or _next_rid(root)
    if rid in _relationship_map(root):
        raise DeckError("Relationship Id already allocated: " + rid)
    rel = _sub(root, PR + "Relationship", Id=rid, Type=reltype)
    if external_target is not None:
        rel.set("Target", external_target)
        rel.set("TargetMode", "External")
    else:
        if target_part is None:
            raise DeckError("Internal relationship requires a target part")
        rel.set("Target", _relative_target(source_part, target_part))
    return rid


def _lang_tag(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _direct_shapes(tree: ET.Element) -> list[ET.Element]:
    accepted = {P + "sp", P + "pic", P + "graphicFrame", P + "grpSp", P + "cxnSp", P + "contentPart"}
    return [child for child in list(tree) if child.tag in accepted]


def _slide_tree(root: ET.Element) -> ET.Element:
    tree = root.find("./" + P + "cSld/" + P + "spTree")
    if tree is None and root.tag in (P + "notes", P + "notesMaster"):
        tree = root.find("./" + P + "cSld/" + P + "spTree")
    if tree is None:
        raise DeckError("Presentation part has no shape tree")
    return tree


def _shape_ph(shape: ET.Element) -> ET.Element | None:
    for path in ("./" + P + "nvSpPr/" + P + "nvPr/" + P + "ph",
                 "./" + P + "nvPicPr/" + P + "nvPr/" + P + "ph",
                 "./" + P + "nvGraphicFramePr/" + P + "nvPr/" + P + "ph",
                 "./" + P + "nvGrpSpPr/" + P + "nvPr/" + P + "ph",
                 "./" + P + "nvCxnSpPr/" + P + "nvPr/" + P + "ph"):
        found = shape.find(path)
        if found is not None:
            return found
    return None


def _cNvPr(shape: ET.Element) -> ET.Element | None:
    for child in list(shape):
        if _lang_tag(child).startswith("nv"):
            return child.find("./" + P + "cNvPr")
    return None


def _shape_text(shape: ET.Element) -> str:
    paragraphs = []
    for para in shape.iter(A + "p"):
        paragraphs.append("".join(node.text or "" for node in para.iter(A + "t")))
    return "\n".join(paragraphs)


def _box(left: Any, top: Any, width: Any, height: Any) -> dict[str, int]:
    return {"left": int(left), "top": int(top), "width": int(width), "height": int(height)}


def _xfrm(shape: ET.Element) -> ET.Element | None:
    if shape.tag == P + "graphicFrame":
        return shape.find("./" + P + "xfrm")
    if shape.tag in (P + "grpSp",):
        return shape.find("./" + P + "grpSpPr/" + A + "xfrm")
    return shape.find("./" + P + "spPr/" + A + "xfrm")


def _shape_box(shape: ET.Element) -> dict[str, int] | None:
    transform = _xfrm(shape)
    if transform is None:
        return None
    off, ext = transform.find(A + "off"), transform.find(A + "ext")
    if off is None or ext is None:
        return None
    try:
        return _box(off.get("x", 0), off.get("y", 0), ext.get("cx", 0), ext.get("cy", 0))
    except (TypeError, ValueError) as exc:
        raise DeckError("Invalid DrawingML geometry") from exc


def _set_shape_box(shape: ET.Element, box: dict[str, int]) -> None:
    transform = _xfrm(shape)
    if transform is None:
        if shape.tag == P + "graphicFrame":
            transform = ET.Element(P + "xfrm")
            shape.insert(1, transform)
        else:
            prop_tag = P + "grpSpPr" if shape.tag == P + "grpSp" else P + "spPr"
            properties = shape.find("./" + prop_tag)
            if properties is None:
                properties = _sub(shape, prop_tag)
                shape.insert(1, properties)
            transform = ET.Element(A + "xfrm")
            properties.insert(0, transform)
    off, ext = transform.find(A + "off"), transform.find(A + "ext")
    if off is None:
        off = _sub(transform, A + "off", x=0, y=0)
    if ext is None:
        ext = _sub(transform, A + "ext", cx=1, cy=1)
    off.set("x", str(box["left"]))
    off.set("y", str(box["top"]))
    ext.set("cx", str(box["width"]))
    ext.set("cy", str(box["height"]))


def _safe_box(box: dict[str, int], size: tuple[int, int], purpose: str) -> dict[str, int]:
    width, height = size
    if min(box.values()) < 0 or box["width"] <= 0 or box["height"] <= 0:
        raise DeckError(f"Degenerate geometry for {purpose}: {box}")
    if box["left"] + box["width"] > width or box["top"] + box["height"] > height:
        raise DeckError(f"Geometry for {purpose} lies outside the real template slide size: {box}")
    return box


def _boxes_intersect(first: dict[str, int], second: dict[str, int]) -> float:
    left = max(first["left"], second["left"])
    top = max(first["top"], second["top"])
    right = min(first["left"] + first["width"], second["left"] + second["width"])
    bottom = min(first["top"] + first["height"], second["top"] + second["height"])
    if right <= left or bottom <= top:
        return 0.0
    smaller = min(first["width"] * first["height"], second["width"] * second["height"])
    return ((right - left) * (bottom - top) / smaller) if smaller else 0.0


class RawPackage:
    """A byte-preserving in-memory OPC package with explicit content typing."""

    def __init__(self, parts: dict[str, bytes]) -> None:
        self.parts = dict(parts)
        content = parts.get("[Content_Types].xml")
        if content is None:
            raise DeckError("Not an OPC package: [Content_Types].xml is absent")
        self.content_types = ET.fromstring(content)

    @classmethod
    def open(cls, path: str | Path) -> "RawPackage":
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            duplicates = sorted({name for name in names if names.count(name) > 1})
            if duplicates:
                raise DeckError("Input package has duplicate ZIP members: " + ", ".join(duplicates))
            bad = archive.testzip()
            if bad:
                raise DeckError("Input package failed ZIP CRC validation: " + bad)
            parts: dict[str, bytes] = {}
            for name in names:
                if name.endswith("/"):
                    continue
                normalized = posixpath.normpath(name)
                if name.startswith(("/", "\\")) or normalized.startswith("../") or normalized == "..":
                    raise DeckError("Unsafe ZIP member in input: " + name)
                parts[name] = archive.read(name)
            folded: set[str] = set()
            for name in parts:
                key = name.casefold()
                if key in folded:
                    raise DeckError("Input package has case-colliding OPC part names")
                folded.add(key)
        return cls(parts)

    def has(self, name: str) -> bool:
        return name in self.parts

    def read(self, name: str) -> bytes:
        try:
            return self.parts[name]
        except KeyError as exc:
            raise DeckError("Required package part is absent: " + name) from exc

    def xml(self, name: str) -> ET.Element:
        try:
            return ET.fromstring(self.read(name))
        except ET.ParseError as exc:
            raise DeckError(f"Malformed XML in {name}: {exc}") from exc

    def put(self, name: str, data: bytes, content_type: str | None = None) -> None:
        name = _resolve_target("", name)
        if name in self.parts and self.parts[name] != data:
            raise DeckError("Refusing to overwrite an unrelated package part: " + name)
        self.parts[name] = data
        if content_type:
            self.ensure_content_type(name, content_type)

    def replace(self, name: str, data: bytes) -> None:
        self.parts[name] = data

    def remove(self, name: str) -> None:
        self.parts.pop(name, None)
        self.parts.pop(_rels_name(name), None)
        self.remove_content_override(name)

    def remove_prefix(self, prefix: str) -> None:
        for name in list(self.parts):
            if name.startswith(prefix):
                del self.parts[name]
        for override in list(self.content_types.findall(CT + "Override")):
            if override.get("PartName", "").lstrip("/").startswith(prefix):
                self.content_types.remove(override)

    def rels(self, part: str, create: bool = False) -> ET.Element:
        name = _rels_name(part)
        if name not in self.parts:
            if not create:
                return _new_relationships()
            root = _new_relationships()
            self.parts[name] = _xml(root)
            return root
        return self.xml(name)

    def set_rels(self, part: str, root: ET.Element) -> None:
        _relationship_map(root)
        self.parts[_rels_name(part)] = _xml(root)

    def content_type(self, name: str) -> str:
        wanted = _partname(name).casefold()
        for override in self.content_types.findall(CT + "Override"):
            if override.get("PartName", "").casefold() == wanted:
                return override.get("ContentType", XML_CT)
        extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        for default in self.content_types.findall(CT + "Default"):
            if default.get("Extension", "").lower() == extension:
                return default.get("ContentType", "application/octet-stream")
        raise DeckError("No content type declared for " + name)

    def ensure_content_type(self, name: str, value: str) -> None:
        wanted = _partname(name)
        for override in self.content_types.findall(CT + "Override"):
            if override.get("PartName", "").casefold() == wanted.casefold():
                if override.get("ContentType") != value:
                    raise DeckError("Conflicting content type for " + name)
                return
        _sub(self.content_types, CT + "Override", PartName=wanted, ContentType=value)

    def ensure_default(self, extension: str, value: str) -> None:
        for default in self.content_types.findall(CT + "Default"):
            if default.get("Extension", "").lower() == extension.lower():
                if default.get("ContentType") != value:
                    # A part Override prevents changing the interpretation of existing parts.
                    return
                return
        _sub(self.content_types, CT + "Default", Extension=extension, ContentType=value)

    def remove_content_override(self, name: str) -> None:
        for override in list(self.content_types.findall(CT + "Override")):
            if override.get("PartName", "").casefold() == _partname(name).casefold():
                self.content_types.remove(override)

    def unique_part(self, stem: str, extension: str) -> str:
        used = {name.casefold() for name in self.parts}
        match = re.fullmatch(r"(.*?)(\d+)", stem)
        prefix = match.group(1) if match else stem
        number = int(match.group(2)) if match else 1
        while True:
            name = f"{prefix}{number}{extension}"
            if name.casefold() not in used:
                return name
            number += 1

    def finalize_content_types(self) -> None:
        self.parts["[Content_Types].xml"] = _xml(self.content_types)

    def save(self, path: str | Path) -> None:
        self.finalize_content_types()
        folded: set[str] = set()
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for name, data in self.parts.items():
                normalized = posixpath.normpath(name)
                if not name or name.endswith("/") or normalized != name or normalized.startswith("../"):
                    raise DeckError("Unsafe output ZIP name: " + name)
                key = name.casefold()
                if key in folded:
                    raise DeckError("Duplicate output part name: " + name)
                folded.add(key)
                info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o600 << 16
                archive.writestr(info, data)

    def validate_relationships(self) -> list[str]:
        errors: list[str] = []
        for name in sorted(self.parts):
            if not name.endswith(".rels"):
                continue
            try:
                source = _rels_source(name)
                root = self.xml(name)
                _relationship_map(root)
                for rel in root.findall(PR + "Relationship"):
                    if rel.get("TargetMode") == "External":
                        continue
                    target = _resolve_target(source, rel.get("Target", ""))
                    if target not in self.parts:
                        errors.append(f"{name}/{rel.get('Id')}: missing {target}")
            except Exception as exc:
                errors.append(f"{name}: {exc}")
        return errors


def _presentation_part(package: RawPackage) -> str:
    root = package.rels("")
    for rel in root.findall(PR + "Relationship"):
        if rel.get("Type", "") == REL_SUFFIX + "officeDocument" and rel.get("TargetMode") != "External":
            return _resolve_target("", rel.get("Target", ""))
    if package.has("ppt/presentation.xml"):
        return "ppt/presentation.xml"
    raise DeckError("Template has no officeDocument presentation relationship")


def _slide_parts(package: RawPackage) -> list[str]:
    pres_part = _presentation_part(package)
    presentation = package.xml(pres_part)
    rels = _relationship_map(package.rels(pres_part))
    result = []
    for item in presentation.findall("./" + P + "sldIdLst/" + P + "sldId"):
        rel = rels.get(item.get(R + "id", ""))
        if rel is None:
            raise DeckError("Presentation slide ID has no relationship")
        result.append(_resolve_target(pres_part, rel.get("Target", "")))
    return result


def _master_layouts(package: RawPackage) -> list[dict[str, Any]]:
    pres_part = _presentation_part(package)
    presentation = package.xml(pres_part)
    pres_rels = _relationship_map(package.rels(pres_part))
    masters = []
    for master_index, item in enumerate(presentation.findall("./" + P + "sldMasterIdLst/" + P + "sldMasterId")):
        rel = pres_rels.get(item.get(R + "id", ""))
        if rel is None:
            raise DeckError("Slide master ID has no relationship")
        master_part = _resolve_target(pres_part, rel.get("Target", ""))
        master = package.xml(master_part)
        master_rels = _relationship_map(package.rels(master_part))
        layouts = []
        for layout_index, layout_id in enumerate(master.findall("./" + P + "sldLayoutIdLst/" + P + "sldLayoutId")):
            layout_rel = master_rels.get(layout_id.get(R + "id", ""))
            if layout_rel is None:
                raise DeckError("Slide layout ID has no relationship")
            layout_part = _resolve_target(master_part, layout_rel.get("Target", ""))
            layout = package.xml(layout_part)
            common = layout.find(P + "cSld")
            layouts.append({"master_index": master_index, "layout_index": layout_index,
                            "name": (common.get("name") if common is not None else "") or posixpath.basename(layout_part),
                            "part": layout_part, "root": layout, "master_part": master_part,
                            "master_root": master})
        masters.append({"master_index": master_index, "part": master_part, "root": master, "layouts": layouts})
    return masters


def _layout_master_part(package: RawPackage, layout_part: str) -> str:
    for rel in package.rels(layout_part).findall(PR + "Relationship"):
        if rel.get("Type", "").endswith("/slideMaster") and rel.get("TargetMode") != "External":
            return _resolve_target(layout_part, rel.get("Target", ""))
    raise DeckError("Layout has no slideMaster relationship: " + layout_part)


def _ph_key(shape: ET.Element) -> tuple[str, str]:
    ph = _shape_ph(shape)
    if ph is None:
        return "", ""
    return ph.get("type", "obj"), ph.get("idx", "0")


def _placeholder_record(shape: ET.Element, inherited: dict[str, int] | None = None) -> dict[str, Any]:
    ph = _shape_ph(shape)
    if ph is None:
        raise DeckError("Not a placeholder shape")
    c_nv = _cNvPr(shape)
    geometry = _shape_box(shape) or inherited
    result = {"idx": int(ph.get("idx", "0")), "type": ph.get("type", "obj"),
              "name": c_nv.get("name", "") if c_nv is not None else "",
              "text": _norm(_shape_text(shape))[:300], "geometry_inherited": _shape_box(shape) is None}
    for key in ("left", "top", "width", "height"):
        result[key] = geometry.get(key) if geometry else None
    return result


def _master_ph_geometry(layout: dict[str, Any], shape: ET.Element) -> dict[str, int] | None:
    own = _shape_box(shape)
    if own:
        return own
    wanted = _ph_key(shape)
    tree = _slide_tree(layout["root"])
    # First consult the layout itself (used by callers passing a different shape tree).
    del tree
    master = layout.get("master_root")
    if master is not None:
        placeholders = [candidate for candidate in _direct_shapes(_slide_tree(master)) if _shape_ph(candidate) is not None]
        for candidate in placeholders:
            if _ph_key(candidate) == wanted:
                found = _shape_box(candidate)
                if found:
                    return found
        # PowerPoint commonly renumbers date/footer/slide-number idx values on a
        # layout.  Their placeholder type, not that local idx, carries inheritance.
        same_type = [candidate for candidate in placeholders if _ph_key(candidate)[0] == wanted[0]]
        if wanted[0] in ("dt", "ftr", "sldNum", "hdr") and len(same_type) == 1:
            return _shape_box(same_type[0])
    return None


def _protected_hashes(package: RawPackage) -> dict[str, dict[str, str]]:
    result: dict[str, dict[str, str]] = {"masters": {}, "layouts": {}, "themes": {}, "referenced_assets": {}}
    for name, data in package.parts.items():
        if name.startswith("ppt/slideMasters/") and name.endswith(".xml") and "/_rels/" not in name:
            result["masters"][name] = _sha256_bytes(data)
        elif name.startswith("ppt/slideLayouts/") and name.endswith(".xml") and "/_rels/" not in name:
            result["layouts"][name] = _sha256_bytes(data)
        elif name.startswith("ppt/theme/") and name.endswith(".xml") and "/_rels/" not in name:
            result["themes"][name] = _sha256_bytes(data)
    pending = list(result["masters"]) + list(result["layouts"])
    visited: set[str] = set()
    while pending:
        name = pending.pop()
        if name in visited or name not in package.parts:
            continue
        visited.add(name)
        for rel in package.rels(name).findall(PR + "Relationship"):
            if rel.get("TargetMode") == "External":
                continue
            try:
                target = _resolve_target(name, rel.get("Target", ""))
            except DeckError:
                continue
            if target.startswith(("ppt/media/", "ppt/charts/", "ppt/embeddings/", "ppt/diagrams/")):
                if target in package.parts:
                    result["referenced_assets"][target] = _sha256_bytes(package.read(target))
            if (target.endswith((".xml", ".bin")) and not target.startswith(("ppt/slides/", "ppt/notesSlides/"))
                    and target in package.parts):
                pending.append(target)
    return result


def inspect_pptx(path: str | Path) -> dict[str, Any]:
    """Return dependency-free structural metadata for a real PPTX package."""
    deck = Path(path).resolve()
    result: dict[str, Any] = {"file": str(deck), "sha256": _sha256_file(deck), "inspected_at": _now()}
    try:
        package = RawPackage.open(deck)
        pres_part = _presentation_part(package)
        presentation = package.xml(pres_part)
        size = presentation.find(P + "sldSz")
        if size is None:
            raise DeckError("Presentation has no slide size")
        result.update({"status": "ok", "slide_width_emu": int(size.get("cx", "0")),
                       "slide_height_emu": int(size.get("cy", "0")), "masters": [], "slides": []})
        masters = _master_layouts(package)
        layout_by_part: dict[str, dict[str, Any]] = {}
        for master in masters:
            master_record = {"master_index": master["master_index"], "partname": _partname(master["part"]), "layouts": []}
            for layout in master["layouts"]:
                layout_by_part[layout["part"]] = layout
                placeholders = []
                for shape in _direct_shapes(_slide_tree(layout["root"])):
                    if _shape_ph(shape) is not None:
                        placeholders.append(_placeholder_record(shape, _master_ph_geometry(layout, shape)))
                master_record["layouts"].append({"layout_index": layout["layout_index"], "name": layout["name"],
                                                 "partname": _partname(layout["part"]), "placeholders": placeholders})
            result["masters"].append(master_record)
        slide_parts = _slide_parts(package)
        result["slide_count"] = len(slide_parts)
        result["relationship_chains"] = []
        for number, slide_part in enumerate(slide_parts, 1):
            slide = package.xml(slide_part)
            rels = package.rels(slide_part)
            rel_map = _relationship_map(rels)
            layout_part = master_part = None
            notes_part = None
            for rel in rels.findall(PR + "Relationship"):
                if rel.get("TargetMode") == "External":
                    continue
                if rel.get("Type", "").endswith("/slideLayout"):
                    layout_part = _resolve_target(slide_part, rel.get("Target", ""))
                elif rel.get("Type", "").endswith("/notesSlide"):
                    notes_part = _resolve_target(slide_part, rel.get("Target", ""))
            layout = layout_by_part.get(layout_part or "")
            if layout is None and layout_part:
                master_part = _layout_master_part(package, layout_part)
                layout_root = package.xml(layout_part)
                layout = {"part": layout_part, "root": layout_root, "master_part": master_part,
                          "master_root": package.xml(master_part), "name": ""}
            if layout is not None:
                master_part = layout["master_part"]
            layout_ph = {}
            if layout is not None:
                for shape in _direct_shapes(_slide_tree(layout["root"])):
                    if _shape_ph(shape) is not None:
                        layout_ph[_ph_key(shape)] = shape
            placeholders, title, shape_records, image_records = [], "", [], []
            native_tables = native_charts = 0
            tree = _slide_tree(slide)
            shapes = _direct_shapes(tree)
            for shape in shapes:
                shape_ph = _shape_ph(shape)
                inherited_box = None
                if shape_ph is not None:
                    model = layout_ph.get(_ph_key(shape))
                    if model is not None and layout is not None:
                        inherited_box = _shape_box(model) or _master_ph_geometry(layout, model)
                geometry = _shape_box(shape) or inherited_box
                c_nv = _cNvPr(shape)
                graphic = shape.find("./" + A + "graphic/" + A + "graphicData")
                shape_record = {
                    "shape_id": int(c_nv.get("id", "0")) if c_nv is not None and c_nv.get("id", "").isdigit() else 0,
                    "name": c_nv.get("name", "") if c_nv is not None else "",
                    "hidden": c_nv.get("hidden", "0") in ("1", "true") if c_nv is not None else False,
                    "object_type": _lang_tag(shape), "text": _shape_text(shape),
                    "has_text_frame": shape.find(P + "txBody") is not None,
                    "has_table": graphic is not None and graphic.find(A + "tbl") is not None,
                    "has_chart": shape.find(".//" + C + "chart") is not None,
                    "placeholder_type": shape_ph.get("type", "obj") if shape_ph is not None else None,
                    "placeholder_idx": shape_ph.get("idx", "0") if shape_ph is not None else None,
                    "geometry": geometry, "geometry_inherited": _shape_box(shape) is None and shape_ph is not None,
                    "font_runs": [{"size_pt": float(run.find(A + "rPr").get("sz")) / 100.0,
                                   "text": "".join(node.text or "" for node in run.iter(A + "t"))}
                                  for run in shape.iter(A + "r")
                                  if run.find(A + "rPr") is not None and run.find(A + "rPr").get("sz", "").isdigit()],
                    "graphic_data_uri": graphic.get("uri") if graphic is not None else None,
                }
                for key in ("left", "top", "width", "height"):
                    shape_record[key] = geometry.get(key) if geometry else None
                shape_records.append(shape_record)
                if shape.tag == P + "pic":
                    blip = shape.find("./" + P + "blipFill/" + A + "blip")
                    relationship_id = blip.get(R + "embed") if blip is not None else None
                    source_rel = rel_map.get(relationship_id or "")
                    if source_rel is not None and source_rel.get("TargetMode") != "External":
                        image_part = _resolve_target(slide_part, source_rel.get("Target", ""))
                        if image_part in package.parts:
                            image_data = package.read(image_part)
                            image_record = {"shape_id": shape_record["shape_id"], "name": shape_record["name"],
                                            "partname": _partname(image_part), "sha256": _sha256_bytes(image_data),
                                            "geometry": geometry, "crop_percentages": {"left": 0.0, "right": 0.0, "top": 0.0, "bottom": 0.0}}
                            source_rect = shape.find("./" + P + "blipFill/" + A + "srcRect")
                            if source_rect is not None:
                                for side in ("left", "right", "top", "bottom"):
                                    short = {"left": "l", "right": "r", "top": "t", "bottom": "b"}[side]
                                    if source_rect.get(short):
                                        image_record["crop_percentages"][side] = int(source_rect.get(short)) / 100000.0
                            try:
                                width, height, _, _ = _image_dimensions(image_data)
                                image_record["native_pixels"] = [width, height]
                            except DeckError as exc:
                                image_record["dimension_unavailable"] = str(exc)
                            image_records.append(image_record)
                ph = shape_ph
                if ph is not None:
                    inherited = None
                    model = layout_ph.get(_ph_key(shape))
                    if model is not None and layout is not None:
                        inherited = _shape_box(model) or _master_ph_geometry(layout, model)
                    record = _placeholder_record(shape, inherited)
                    placeholders.append(record)
                    if ph.get("type", "obj") in ("title", "ctrTitle") and not title:
                        title = _norm(_shape_text(shape))
                if shape.tag == P + "graphicFrame":
                    data = shape.find("./" + A + "graphic/" + A + "graphicData")
                    if data is not None and data.find(A + "tbl") is not None:
                        native_tables += 1
                    if shape.find(".//" + C + "chart") is not None:
                        native_charts += 1
            notes = ""
            if notes_part:
                notes_root = package.xml(notes_part)
                for shape in _direct_shapes(_slide_tree(notes_root)):
                    ph = _shape_ph(shape)
                    if ph is not None and ph.get("type") == "body":
                        paragraph = _shape_text(shape)
                        notes += ("\n" if notes else "") + paragraph
            result["slides"].append({"slide_number": number, "partname": _partname(slide_part),
                "layout_name": layout.get("name", "") if layout else "",
                "layout_partname": _partname(layout_part) if layout_part else None,
                "master_partname": _partname(master_part) if master_part else None,
                "shape_count": len(shapes), "native_table_count": native_tables,
                "native_chart_count": native_charts, "placeholders": placeholders,
                "shapes": shape_records, "pictures": image_records,
                "notes_text": notes,
                "notes_partname": _partname(notes_part) if notes_part else None,
                "notes_nonempty": bool(_norm(notes)), "notes_characters": len(notes),
                "title": title, "object_types": [_lang_tag(shape) for shape in shapes],
                "geometry": {key: int(value) for key, value in (("left", 0), ("top", 0),
                    ("width", size.get("cx", 0)), ("height", size.get("cy", 0)))}})
            result["relationship_chains"].append({"slide_number": number,
                "layout_target": _partname(layout_part) if layout_part else None,
                "notes_target": _partname(notes_part) if notes_part else None})
        errors = package.validate_relationships()
        duplicates = len(package.parts) != len(set(package.parts))
        result["package_test"] = "ok" if not errors and not duplicates else "failed"
        result["relationship_errors"] = errors
        result["protected_part_sha256"] = _protected_hashes(package)
        result["duplicate_zip_member_count"] = 0
        if errors:
            result["status"] = "failed"
            result["error"] = "Relationship validation failed"
    except Exception as exc:
        result.update({"status": "failed", "error": f"{type(exc).__name__}: {exc}"})
        result.setdefault("package_test", "failed")
    return result


def _image_dimensions(data: bytes) -> tuple[int, int, str, str]:
    """Read PNG/JPEG dimensions without Pillow or another optional dependency."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        if len(data) < 24 or data[12:16] != b"IHDR":
            raise DeckError("Invalid PNG: missing IHDR")
        width, height = struct.unpack(">II", data[16:24])
        if width and height:
            return width, height, "png", "image/png"
        raise DeckError("Degenerate PNG dimensions")
    if data.startswith(b"\xff\xd8"):
        offset = 2
        while offset + 3 < len(data):
            if data[offset] != 0xFF:
                offset += 1
                continue
            while offset < len(data) and data[offset] == 0xFF:
                offset += 1
            if offset >= len(data):
                break
            marker = data[offset]
            offset += 1
            if marker in (0x01, 0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                continue
            if offset + 2 > len(data):
                break
            length = struct.unpack(">H", data[offset:offset + 2])[0]
            if length < 2 or offset + length > len(data):
                raise DeckError("Invalid JPEG segment length")
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                if length < 7:
                    raise DeckError("Invalid JPEG frame header")
                height, width = struct.unpack(">HH", data[offset + 3:offset + 7])
                if width and height:
                    return width, height, "jpg", "image/jpeg"
                raise DeckError("Degenerate JPEG dimensions")
            offset += length
        raise DeckError("JPEG dimensions were not found")
    raise DeckError("Only PNG and JPEG images are supported by the stdlib fallback")


def _entries(value: Any) -> list[dict[str, Any]]:
    values = value if isinstance(value, list) else [value]
    result = []
    for item in values:
        result.append(item if isinstance(item, dict) else {"text": str(item)})
    return result


def _visual_length(text: str) -> float:
    return sum(1.0 if ord(char) > 255 else 0.55 for char in text)


def _line_count(text: str, width_pt: float, font_pt: float) -> int:
    capacity = max(3.0, width_pt / max(font_pt, 1.0))
    return sum(max(1, math.ceil(_visual_length(line) / capacity)) for line in (text.splitlines() or [""]))


def _fit_font(entries: list[dict[str, Any]], box: dict[str, int], requested: float, floor: float,
              purpose: str) -> tuple[float, bool]:
    for entry in entries:
        if entry.get("font_pt") is not None and float(entry["font_pt"]) < floor:
            raise DeckError(f"Explicit font on {purpose} is below its {floor:g}pt floor")
    width_pt = max(20.0, box["width"] / 12700.0 - 16.0)
    height_pt = max(10.0, box["height"] / 12700.0 - 8.0)
    candidate = int(math.ceil(requested))
    while candidate >= int(math.ceil(floor)):
        needed = 0.0
        for entry in entries:
            size = float(entry.get("font_pt", candidate))
            level = max(0, min(8, int(entry.get("level", 0))))
            lines = _line_count(str(entry.get("text", "")), width_pt - level * 15.0, size)
            needed += lines * size * 1.20 + size * 0.35
        if needed <= height_pt:
            return float(candidate), candidate < requested
        candidate -= 1
    raise DeckError(f"Text cannot fit {purpose} at the readable {floor:g}pt floor; shorten or enlarge its region")


def _inherited_font(layout: dict[str, Any], shape: ET.Element | None, purpose: str) -> float | None:
    if shape is not None:
        for node in shape.findall("./" + P + "txBody/" + A + "lstStyle/" + A + "lvl1pPr/" + A + "defRPr"):
            if node.get("sz"):
                return int(node.get("sz")) / 100.0
    style_name = {"title": "titleStyle", "subtitle": "bodyStyle", "body": "bodyStyle"}.get(purpose, "otherStyle")
    master = layout.get("master_root")
    if master is not None:
        node = master.find("./" + P + "txStyles/" + P + style_name + "/" + A + "lvl1pPr/" + A + "defRPr")
        if node is not None and node.get("sz"):
            return int(node.get("sz")) / 100.0
    return None


def _fill_text(shape: ET.Element, entries: list[dict[str, Any]], font_pt: float | None,
               bullet: bool = False) -> None:
    body = shape.find(P + "txBody")
    if body is None:
        body = _sub(shape, P + "txBody")
        _sub(body, A + "bodyPr")
        _sub(body, A + "lstStyle")
    properties = body.find(A + "bodyPr")
    if properties is None:
        properties = ET.Element(A + "bodyPr")
        body.insert(0, properties)
    properties.set("wrap", "square")
    for tag in (A + "normAutofit", A + "spAutoFit", A + "noAutofit"):
        for node in list(properties.findall(tag)):
            properties.remove(node)
    _sub(properties, A + "noAutofit")
    for para in list(body.findall(A + "p")):
        body.remove(para)
    if not entries:
        entries = [{"text": ""}]
    for entry in entries:
        para = _sub(body, A + "p")
        ppr = _sub(para, A + "pPr")
        level = int(entry.get("level", 0))
        if level:
            ppr.set("lvl", str(max(0, min(8, level))))
        if entry.get("align") in ("l", "ctr", "r", "just"):
            ppr.set("algn", str(entry["align"]))
        elif entry.get("align") == "center":
            ppr.set("algn", "ctr")
        if bullet:
            _sub(ppr, A + "buChar", char="•")
        run = _sub(para, A + "r")
        size = entry.get("font_pt", font_pt)
        if size is not None or entry.get("bold") is not None:
            attributes = {"sz": int(round(float(size) * 100))} if size is not None else {}
            if entry.get("bold") is not None:
                attributes["b"] = "1" if entry.get("bold") else "0"
            _sub(run, A + "rPr", **attributes)
        text_node = _sub(run, A + "t")
        text_node.text = str(entry.get("text", ""))


def _group_tree(root: ET.Element) -> ET.Element:
    tree = _sub(_sub(root, P + "cSld"), P + "spTree")
    nv = _sub(tree, P + "nvGrpSpPr")
    _sub(nv, P + "cNvPr", id="1", name="")
    _sub(nv, P + "cNvGrpSpPr")
    _sub(nv, P + "nvPr")
    _sub(tree, P + "grpSpPr")
    return tree


class SlideEditor:
    def __init__(self, builder: "DeckBuilder", spec: dict[str, Any], number: int,
                 layout: dict[str, Any], part: str) -> None:
        self.builder = builder
        self.spec = spec
        self.number = number
        self.layout = layout
        self.part = part
        self.root = ET.Element(P + "sld")
        self.tree = _group_tree(self.root)
        override = _sub(self.root, P + "clrMapOvr")
        _sub(override, A + "masterClrMapping")
        self.rels = _new_relationships()
        self.layout_rid = _add_rel(self.rels, part, layout["part"], REL_SUFFIX + "slideLayout")
        self.occupied: list[tuple[str, dict[str, int]]] = []
        self.next_fallback = 0
        self.objects: list[dict[str, Any]] = []

    def next_id(self) -> int:
        values = []
        for node in self.root.iter(P + "cNvPr"):
            try:
                values.append(int(node.get("id", "0")))
            except ValueError:
                pass
        return max(values or [1]) + 1

    def append(self, shape: ET.Element, purpose: str, placeholder: bool = False,
               occupy: bool = True) -> ET.Element:
        new_id = self.next_id()
        for node in shape.iter(P + "cNvPr"):
            node.set("id", str(new_id))
            new_id += 1
        ext = self.tree.find(P + "extLst")
        if ext is None:
            self.tree.append(shape)
        else:
            self.tree.insert(list(self.tree).index(ext), shape)
        if occupy:
            box = _shape_box(shape)
            if box:
                self.occupied.append((purpose, box))
        c_nv = _cNvPr(shape)
        self.objects.append({"purpose": purpose, "shape_id": int(_cNvPr(shape).get("id")) if _cNvPr(shape) is not None else None,
                             "shape": c_nv.get("name", "") if c_nv is not None else "", "placeholder": placeholder})
        return shape

    def model(self, selector: Any, role: str, occurrence: int = 0) -> ET.Element | None:
        return self.builder.find_placeholder(self.layout, selector, role, occurrence)

    def effective_box(self, model: ET.Element | None) -> dict[str, int] | None:
        if model is None:
            return None
        return _shape_box(model) or _master_ph_geometry(self.layout, model)

    def safe_region(self, purpose: str) -> dict[str, int]:
        width, height = self.builder.size
        if purpose == "title":
            return _box(width * 0.07, 320000, width * 0.86, 950000)
        if purpose == "subtitle":
            return _box(width * 0.07, 1190000, width * 0.86, 520000)
        if purpose == "footer":
            return _box(width * 0.07, height - 502000, width * 0.86, 365125)
        if purpose == "slide_number":
            return _box(width - 600000, height - 400000, 400000, 250000)
        return _box(width * 0.07, 1270000, width * 0.86, height - 1645200)

    def _text_geometry(self, model: ET.Element | None, purpose: str) -> dict[str, int]:
        return _safe_box(self.effective_box(model) or self.safe_region(purpose), self.builder.size, purpose)

    def add_text(self, model: ET.Element | None, entries: list[dict[str, Any]], purpose: str,
                 box_override: dict[str, int] | None = None, bullet: bool = False) -> ET.Element:
        box = _safe_box(box_override or self._text_geometry(model, purpose), self.builder.size, purpose)
        style = self.spec.get("style", {})
        inherited = _inherited_font(self.layout, model, purpose)
        if purpose == "title":
            requested = float(style.get("title_pt", inherited or 30))
            floor = float(style.get("title_floor_pt", min(22, requested)))
        elif purpose == "subtitle":
            requested = float(style.get("subtitle_pt", inherited or 18))
            floor = min(requested, 14)
        elif purpose.endswith("caption"):
            requested = float(style.get("caption_pt", 12))
            floor = min(requested, 9)
        elif purpose in ("footer", "slide_number"):
            requested = float(style.get("footer_pt", 9))
            floor = min(requested, 9)
        else:
            requested = float(style.get("body_pt", inherited or 20))
            floor = float(style.get("body_floor_pt", min(16, requested)))
        actual, shrunk = _fit_font(entries, box, requested, floor, purpose)
        explicit_size = (style.get("title_pt") if purpose == "title" else
                         style.get("subtitle_pt") if purpose == "subtitle" else
                         style.get("caption_pt") if purpose.endswith("caption") else
                         style.get("footer_pt") if purpose in ("footer", "slide_number") else
                         style.get("body_pt"))
        set_size = actual if explicit_size is not None or inherited is None or shrunk or purpose in ("footer", "slide_number") else None
        if model is not None:
            shape = copy.deepcopy(model)
            if box_override is not None or _shape_box(shape) is None:
                _set_shape_box(shape, box)
            _fill_text(shape, entries, set_size, bullet)
            self.append(shape, purpose, True)
        else:
            shape = ET.Element(P + "sp")
            nv = _sub(shape, P + "nvSpPr")
            _sub(nv, P + "cNvPr", id="0", name=f"TextBox {self.number}-{len(self.objects)+1}")
            _sub(nv, P + "cNvSpPr", txBox="1")
            _sub(nv, P + "nvPr")
            properties = _sub(shape, P + "spPr")
            geom = _sub(properties, A + "prstGeom", prst="rect")
            _sub(geom, A + "avLst")
            _set_shape_box(shape, box)
            _fill_text(shape, entries, actual, bullet)
            self.append(shape, purpose, False)
            self.builder.report["fallbacks"].append({"slide_id": self.spec.get("slide_id"),
                "kind": "ordinary_textbox_for_missing_placeholder", "purpose": purpose,
                "disclosure": "Ordinary text box, not placeholder inheritance; real template master/layout/theme retained"})
        if shrunk:
            self.builder.report.setdefault("warnings", []).append({"slide_id": self.spec.get("slide_id"),
                "kind": "text_size_reduced", "purpose": purpose, "requested_pt": requested, "actual_pt": actual})
        return shape


class RelatedPartCloner:
    """Recursively copy raw parts and author fresh relationships in the target."""

    def __init__(self, source: RawPackage, target: RawPackage) -> None:
        self.source, self.target = source, target
        self.memo: dict[str, str] = {}
        self.audit: list[dict[str, Any]] = []
        self.renames: dict[str, str] = {}
        self.pending: list[dict[str, Any]] = []

    def _allocate(self, source_part: str) -> str:
        if source_part.casefold() not in {name.casefold() for name in self.target.parts}:
            candidate = source_part
        else:
            stem, extension = posixpath.splitext(source_part)
            candidate = self.target.unique_part(stem + "_migrated", extension)
        if candidate != source_part:
            self.renames[source_part] = candidate
        return candidate

    def clone(self, source_part: str) -> str:
        if source_part in self.memo:
            return self.memo[source_part]
        target_part = self._allocate(source_part)
        self.memo[source_part] = target_part
        source_bytes = self.source.read(source_part)
        content_type = self.source.content_type(source_part)
        # Reserve the part before recursion so cycles terminate.
        self.target.parts[target_part] = source_bytes
        self.target.ensure_content_type(target_part, content_type)
        rel_root = _new_relationships()
        source_rels = self.source.rels(source_part)
        id_map: dict[str, str] = {}
        deferred: list[tuple[ET.Element, str, str | None, str | None]] = []
        for rel in source_rels.findall(PR + "Relationship"):
            old_id = rel.get("Id", "")
            reltype = rel.get("Type", "")
            if reltype.endswith(("/slideLayout", "/notesSlide")):
                raise DeckError(f"Related part {source_part} unexpectedly reaches {reltype}; refusing to clone template inheritance")
            if rel.get("TargetMode") == "External":
                deferred.append((rel, old_id, None, rel.get("Target", "")))
            else:
                source_target = _resolve_target(source_part, rel.get("Target", ""))
                if source_target not in self.source.parts:
                    raise DeckError(f"Source relationship target is missing: {source_target}")
                deferred.append((rel, old_id, source_target, None))
        # Clone descendants first; memoization already handles cycles.
        for rel, old_id, source_target, external in deferred:
            new_id = _next_rid(rel_root)
            id_map[old_id] = new_id
            if external is not None:
                _add_rel(rel_root, target_part, None, rel.get("Type", ""), external_target=external, rid=new_id)
            else:
                cloned_target = self.clone(source_target or "")
                _add_rel(rel_root, target_part, cloned_target, rel.get("Type", ""), rid=new_id)
        data = source_bytes
        if source_part.lower().endswith((".xml", ".vml")) or content_type.endswith("+xml"):
            root = ET.fromstring(source_bytes)
            for node in root.iter():
                for attr, value in list(node.attrib.items()):
                    if attr.startswith(R) and value in id_map:
                        node.set(attr, id_map[value])
            data = _xml(root)
        self.target.parts[target_part] = data
        if deferred:
            self.target.set_rels(target_part, rel_root)
        self.audit.append({"source_part": _partname(source_part), "target_part": _partname(target_part),
                           "source_sha256": _sha256_bytes(source_bytes), "target_sha256": _sha256_bytes(data),
                           "relationship_id_map": id_map, "relationship_count": len(deferred)})
        return target_part


class DeckBuilder:
    def __init__(self, plan_path: Path, template_path: Path, mode: str,
                 start_path: Path | None = None) -> None:
        self.plan_path = plan_path.resolve()
        self.plan_sha256 = _sha256_file(self.plan_path)
        self.plan = json.loads(self.plan_path.read_text(encoding="utf-8"))
        slides = self.plan.get("slides")
        if not isinstance(slides, list) or not slides:
            raise DeckError("plan.slides must be a nonempty array")
        if mode not in ("from_template", "adapt_start_deck"):
            raise DeckError("Unknown mode: " + mode)
        if mode == "adapt_start_deck" and start_path is None:
            raise DeckError("adapt_start_deck requires --start-deck")
        if any(spec.get("charts") for spec in slides):
            raise DeckError("feature_not_available_before_output: new native charts require the python-pptx-preferred path; source charts remain supported in adapt_start_deck")
        self.template_path = template_path.resolve()
        self.start_path = start_path.resolve() if start_path else None
        self.package = RawPackage.open(self.template_path)
        self.source = RawPackage.open(self.start_path) if self.start_path else None
        self.mode = mode
        self.pres_part = _presentation_part(self.package)
        self.pres_root = self.package.xml(self.pres_part)
        self.pres_rels = self.package.rels(self.pres_part, create=True)
        slide_size = self.pres_root.find(P + "sldSz")
        if slide_size is None:
            raise DeckError("Template has no real slide geometry")
        self.size = (int(slide_size.get("cx", "0")), int(slide_size.get("cy", "0")))
        if min(self.size) <= 0:
            raise DeckError("Template has degenerate slide geometry")
        self.masters = _master_layouts(self.package)
        if not self.masters:
            raise DeckError("Template has no slide master; refusing to simulate inheritance")
        self.source_size = self.size
        self.source_parts: list[str] = []
        if self.source is not None:
            self.source_parts = _slide_parts(self.source)
            source_pres = self.source.xml(_presentation_part(self.source))
            source_size = source_pres.find(P + "sldSz")
            if source_size is not None:
                self.source_size = (int(source_size.get("cx", "0")), int(source_size.get("cy", "0")))
        self.template_protected = _protected_hashes(self.package)
        self.new_slide_records: list[dict[str, Any]] = []
        self.relationship_clone_audit: list[dict[str, Any]] = []
        self.report: dict[str, Any] = {
            "schema_version": "academic-slide-evidence/build/v1", "created_at": _now(),
            "case_id": self.plan.get("case_id", ""), "status": "building", "backend": "stdlib_ooxml",
            "plan": str(self.plan_path), "plan_sha256": self.plan_sha256,
            "mode": mode, "template": str(self.template_path), "template_sha256": _sha256_file(self.template_path),
            "starting_deck": str(self.start_path) if self.start_path else None,
            "starting_deck_sha256": _sha256_file(self.start_path) if self.start_path else None,
            "slide_size_emu": list(self.size), "slide_count": len(slides), "fallbacks": [],
            "layout_choices": [], "slides": [], "warnings": [], "relationship_clone_audit": self.relationship_clone_audit,
            "notes": ["Mechanical OOXML checks do not certify scientific claims or visual quality."]}

    def cleanup_template_slides(self) -> None:
        removed_ids: set[str] = set()
        removed_rids: set[str] = set()
        slide_list = self.pres_root.find(P + "sldIdLst")
        if slide_list is not None:
            for item in list(slide_list):
                removed_ids.add(item.get("id", ""))
                removed_rids.add(item.get(R + "id", ""))
                slide_list.remove(item)
        removed_relationships = 0
        for rel in list(self.pres_rels.findall(PR + "Relationship")):
            if rel.get("Type", "").endswith("/slide"):
                removed_rids.add(rel.get("Id", ""))
                self.pres_rels.remove(rel)
                removed_relationships += 1
        section_members = 0
        custom_shows = 0

        def clean(parent: ET.Element) -> None:
            nonlocal section_members, custom_shows
            for child in list(parent):
                local = _lang_tag(child)
                if local == "sldId" and child.get("id") in removed_ids and parent.tag != P + "sldIdLst":
                    parent.remove(child)
                    section_members += 1
                    continue
                if local == "sld" and child.get(R + "id") in removed_rids:
                    parent.remove(child)
                    continue
                clean(child)
                if local == "custShow" and not child.findall(".//" + P + "sld"):
                    parent.remove(child)
                    custom_shows += 1
        clean(self.pres_root)
        self.package.remove_prefix("ppt/slides/")
        self.package.remove_prefix("ppt/notesSlides/")
        self.package.replace(self.pres_part, _xml(self.pres_root))
        self.package.set_rels(self.pres_part, self.pres_rels)
        self.report["presentation_reference_cleanup"] = {"removed_slide_count": len(removed_ids),
            "removed_slide_relationship_count": removed_relationships,
            "removed_section_members": section_members, "removed_custom_show_count": custom_shows}

    def select_layout(self, spec: dict[str, Any]) -> dict[str, Any]:
        requested = spec.get("layout") or {}
        if isinstance(requested, str):
            requested = {"name": requested}
        master_index = int(requested.get("master_index", spec.get("master_index", 0)))
        if master_index < 0 or master_index >= len(self.masters):
            raise DeckError(f"Requested master_index {master_index} is outside 0..{len(self.masters)-1}")
        candidates = [(master_index, item) for item in self.masters[master_index]["layouts"]]
        if requested.get("allow_any_master"):
            candidates = [(master["master_index"], item) for master in self.masters for item in master["layouts"]]
        fallback = requested.get("allow_fallback", spec.get("allow_layout_fallback", True))
        chosen = None
        requested_name = requested.get("name")
        if requested_name:
            chosen = next((item for _, item in candidates if item["name"] == requested_name), None)
            if chosen is None and fallback is False:
                raise DeckError(f"Required layout {requested_name!r} not found on requested master")
            if chosen is None:
                self.report["fallbacks"].append({"slide_id": spec.get("slide_id"), "kind": "layout_name_missing",
                    "requested": requested_name, "action": "ranked real layout on a permitted template master"})
        elif "layout_index" in requested:
            index = int(requested["layout_index"])
            chosen = next((item for _, item in candidates if item["layout_index"] == index), None)
            if chosen is None and fallback is False:
                raise DeckError(f"Required layout_index {index} is unavailable")
        if chosen is None:
            if not candidates:
                raise DeckError("No actual layouts are attached to the selected template master")
            def score(item: dict[str, Any]) -> tuple[float, int, int]:
                types = [_ph_key(shape)[0] for shape in _direct_shapes(_slide_tree(item["root"])) if _shape_ph(shape) is not None]
                has_title = any(value in ("title", "ctrTitle") for value in types)
                has_body = any(value in ("body", "obj") for value in types)
                value = (20 if has_title else -20) + (10 if has_body and (spec.get("bullets") or spec.get("tables")) else 0)
                if spec.get("role") == "cover":
                    value += 8 if "subTitle" in types else 0
                if spec.get("visuals"):
                    value += 5 if "pic" in types else 0
                return -value, item["master_index"], item["layout_index"]
            chosen = sorted((item for _, item in candidates), key=score)[0]
        choice = {"slide_id": spec.get("slide_id"), "master_index": chosen["master_index"],
                  "layout_index": chosen["layout_index"], "layout_name": chosen["name"],
                  "layout_partname": _partname(chosen["part"]), "master_partname": _partname(chosen["master_part"]),
                  "requested_layout": requested_name}
        self.report["layout_choices"].append(choice)
        return chosen

    def find_placeholder(self, layout: dict[str, Any], selector: Any, role: str, occurrence: int = 0) -> ET.Element | None:
        shapes = [shape for shape in _direct_shapes(_slide_tree(layout["root"])) if _shape_ph(shape) is not None]
        if selector is None:
            key = role
        else:
            key = str(selector)
        if key.startswith("idx:") or key.isdigit():
            wanted = key.split(":", 1)[-1]
            return next((shape for shape in shapes if _shape_ph(shape).get("idx", "0") == wanted), None)
        role_types = {"title": ("title", "ctrTitle"), "body": ("body", "obj"), "subtitle": ("subTitle",),
                      "picture": ("pic",), "footer": ("ftr",), "slide_number": ("sldNum",)}
        if key in ("title", "body", "content", "text", "subtitle", "picture", "image", "footer", "source", "slide_number", "page_number"):
            mapped = {"content": "body", "text": "body", "image": "picture", "source": "footer", "page_number": "slide_number"}.get(key, key)
            candidates = [shape for shape in shapes if _ph_key(shape)[0] in role_types.get(mapped, (mapped,))]
            return candidates[occurrence] if occurrence < len(candidates) else None
        named = []
        for shape in shapes:
            c_nv = _cNvPr(shape)
            if c_nv is not None and c_nv.get("name") == key:
                named.append(shape)
        return named[occurrence] if occurrence < len(named) else None

    def ensure_notes_master(self) -> str:
        notes_item = self.pres_root.find("./" + P + "notesMasterIdLst/" + P + "notesMasterId")
        pres_rels = _relationship_map(self.pres_rels)
        if notes_item is not None and notes_item.get(R + "id") in pres_rels:
            part = _resolve_target(self.pres_part, pres_rels[notes_item.get(R + "id")].get("Target", ""))
            self.report["notes_master"] = {"partname": _partname(part), "created": False}
            return part
        # Reuse an actual notes master relationship even if its ID list was omitted.
        for rel in self.pres_rels.findall(PR + "Relationship"):
            if rel.get("Type", "").endswith("/notesMaster") and rel.get("TargetMode") != "External":
                part = _resolve_target(self.pres_part, rel.get("Target", ""))
                self._register_notes_master(part, rel.get("Id", ""))
                self.report["notes_master"] = {"partname": _partname(part), "created": False,
                                               "disclosure": "Registered an omitted notesMasterId for an existing real notes master"}
                return part
        # Associate the minimal notes master with the slide master's existing real theme.
        theme_part = None
        first_master = self.masters[0]["part"]
        for rel in self.package.rels(first_master).findall(PR + "Relationship"):
            if rel.get("Type", "").endswith("/theme"):
                theme_part = _resolve_target(first_master, rel.get("Target", ""))
                break
        if theme_part is None:
            raise DeckError("Cannot create notesMaster: existing slide master has no real theme relationship")
        part = self.package.unique_part("ppt/notesMasters/notesMaster1", ".xml")
        root = ET.Element(P + "notesMaster")
        tree = _group_tree(root)
        shape = _sub(tree, P + "sp")
        nv = _sub(shape, P + "nvSpPr")
        _sub(nv, P + "cNvPr", id="2", name="Notes Placeholder 1")
        locks = _sub(nv, P + "cNvSpPr")
        _sub(locks, A + "spLocks", noGrp="1")
        ph_parent = _sub(nv, P + "nvPr")
        _sub(ph_parent, P + "ph", type="body", idx="1")
        props = _sub(shape, P + "spPr")
        transform = _sub(props, A + "xfrm")
        _sub(transform, A + "off", x="685800", y="4343400")
        _sub(transform, A + "ext", cx="5486400", cy="4114800")
        geom = _sub(props, A + "prstGeom", prst="rect")
        _sub(geom, A + "avLst")
        body = _sub(shape, P + "txBody")
        _sub(body, A + "bodyPr")
        _sub(body, A + "lstStyle")
        _sub(body, A + "p")
        _sub(root, P + "clrMap", bg1="lt1", tx1="dk1", bg2="lt2", tx2="dk2", accent1="accent1",
             accent2="accent2", accent3="accent3", accent4="accent4", accent5="accent5", accent6="accent6",
             hlink="hlink", folHlink="folHlink")
        notes_style = _sub(root, P + "notesStyle")
        level = _sub(notes_style, A + "lvl1pPr", marL="0", algn="l")
        _sub(level, A + "defRPr", sz="1200")
        self.package.put(part, _xml(root), NOTES_MASTER_CT)
        rels = _new_relationships()
        _add_rel(rels, part, theme_part, REL_SUFFIX + "theme")
        self.package.set_rels(part, rels)
        rid = _add_rel(self.pres_rels, self.pres_part, part, REL_SUFFIX + "notesMaster")
        self._register_notes_master(part, rid)
        self.report["notes_master"] = {"partname": _partname(part), "created": True,
            "theme_partname": _partname(theme_part), "disclosure": "Minimal valid notesMaster associated with the existing real slide-master theme"}
        return part

    def _register_notes_master(self, part: str, rid: str) -> None:
        del part
        notes_list = self.pres_root.find(P + "notesMasterIdLst")
        if notes_list is None:
            notes_list = ET.Element(P + "notesMasterIdLst")
            master_list = self.pres_root.find(P + "sldMasterIdLst")
            position = list(self.pres_root).index(master_list) + 1 if master_list is not None else 0
            self.pres_root.insert(position, notes_list)
        if notes_list.find(P + "notesMasterId") is None:
            item = _sub(notes_list, P + "notesMasterId")
            item.set(R + "id", rid)

    def _base_slide_part(self, number: int) -> str:
        part = f"ppt/slides/slide{number}.xml"
        if self.package.has(part):
            raise DeckError("Canonical new slide part still exists after template cleanup: " + part)
        return part

    def _source_notes(self, source_slide: str) -> str:
        if self.source is None:
            return ""
        for rel in self.source.rels(source_slide).findall(PR + "Relationship"):
            if rel.get("Type", "").endswith("/notesSlide") and rel.get("TargetMode") != "External":
                notes_part = _resolve_target(source_slide, rel.get("Target", ""))
                notes_root = self.source.xml(notes_part)
                blocks = []
                for shape in _direct_shapes(_slide_tree(notes_root)):
                    ph = _shape_ph(shape)
                    if ph is not None and ph.get("type") == "body":
                        blocks.append(_shape_text(shape))
                return "\n".join(blocks).strip()
        return ""

    def _notes_value(self, spec: dict[str, Any], original: str) -> str:
        lines = [str(spec.get("notes", "")).strip()]
        if original.strip():
            lines.extend(["", "[Original starting-deck notes]", original.strip()])
        lines.extend(["", "[Evidence map — not part of the spoken script]"])
        for evidence in spec.get("evidence", []):
            lines.append(f"{evidence.get('evidence_id', '')} | {evidence.get('source_file', '')} | "
                         f"p.{evidence.get('page', '')} | {evidence.get('locator', '')} | quote: {evidence.get('quote', '')}")
        uncertainty = spec.get("uncertainty", [])
        if uncertainty:
            lines.append("[Uncertainty] " + " | ".join(str(item) for item in uncertainty))
        return "\n".join(lines).strip()

    def _add_notes(self, editor: SlideEditor, notes_master: str, original: str) -> int:
        number = editor.number
        part = f"ppt/notesSlides/notesSlide{number}.xml"
        root = ET.Element(P + "notes")
        tree = _group_tree(root)
        # The slide-image placeholder is structural; only body idx=1 carries notes text.
        image = _sub(tree, P + "sp")
        nv = _sub(image, P + "nvSpPr")
        _sub(nv, P + "cNvPr", id="2", name="Slide Image Placeholder 1")
        _sub(nv, P + "cNvSpPr")
        nvpr = _sub(nv, P + "nvPr")
        _sub(nvpr, P + "ph", type="sldImg", idx="2")
        _sub(image, P + "spPr")
        body_shape = _sub(tree, P + "sp")
        nv = _sub(body_shape, P + "nvSpPr")
        _sub(nv, P + "cNvPr", id="3", name="Notes Placeholder 2")
        locks = _sub(nv, P + "cNvSpPr")
        _sub(locks, A + "spLocks", noGrp="1")
        nvpr = _sub(nv, P + "nvPr")
        _sub(nvpr, P + "ph", type="body", idx="1")
        _sub(body_shape, P + "spPr")
        value = self._notes_value(editor.spec, original)
        entries = [{"text": line} for line in value.splitlines()]
        _fill_text(body_shape, entries, 12)
        override = _sub(root, P + "clrMapOvr")
        _sub(override, A + "masterClrMapping")
        rels = _new_relationships()
        _add_rel(rels, part, editor.part, REL_SUFFIX + "slide")
        _add_rel(rels, part, notes_master, REL_SUFFIX + "notesMaster")
        self.package.put(part, _xml(root), NOTES_CT)
        self.package.set_rels(part, rels)
        _add_rel(editor.rels, editor.part, part, REL_SUFFIX + "notesSlide")
        return len(value)

    def _add_caption(self, editor: SlideEditor, spec: dict[str, Any], box: dict[str, int], purpose: str) -> tuple[dict[str, int], ET.Element | None]:
        caption = str(spec.get("caption", "")).strip()
        if not caption:
            return box, None
        model = editor.model(spec.get("caption_placeholder"), "body") if spec.get("caption_placeholder") else None
        if model is not None:
            shape = editor.add_text(model, [{"text": caption}], purpose + "_caption")
            return box, shape
        font = float(editor.spec.get("style", {}).get("caption_pt", 12))
        lines = _line_count(caption, box["width"] / 12700.0 - 12, font)
        height = int((lines * font * 1.25 + 8) * 12700)
        height = max(height, 190000)
        if height > box["height"] * 0.40 or box["height"] - height < 650000:
            raise DeckError(f"Caption leaves insufficient native-object area on {purpose}; enlarge the region or shorten the caption")
        content = dict(box)
        content["height"] -= height
        caption_box = _box(box["left"], box["top"] + box["height"] - height, box["width"], height)
        shape = editor.add_text(None, [{"text": caption}], purpose + "_caption", caption_box)
        self.objects_caption_disclosure(editor, purpose)
        return content, shape

    def objects_caption_disclosure(self, editor: SlideEditor, purpose: str) -> None:
        self.report["fallbacks"].append({"slide_id": editor.spec.get("slide_id"), "kind": "reserved_caption_textbox",
            "purpose": purpose, "disclosure": "Caption occupies reserved space below the native object; it is not placeholder inheritance"})

    def _add_picture(self, editor: SlideEditor, visual: dict[str, Any], box: dict[str, int],
                     model: ET.Element | None, index: int) -> None:
        if visual.get("fit", "contain") != "contain":
            raise DeckError("feature_not_available_before_output: stdlib image placement supports fit=contain without crop; fit=fill requires python-pptx")
        value = visual.get("path", "")
        path = Path(str(value)).expanduser()
        if not path.is_absolute():
            path = self.plan_path.parent / path
        path = path.resolve()
        data = path.read_bytes()
        pixels_w, pixels_h, extension, content_type = _image_dimensions(data)
        ratio = pixels_w / pixels_h
        box_ratio = box["width"] / box["height"]
        if ratio >= box_ratio:
            width = box["width"]
            height = int(round(width / ratio))
        else:
            height = box["height"]
            width = int(round(height * ratio))
        placed = _box(box["left"] + (box["width"] - width) // 2,
                      box["top"] + (box["height"] - height) // 2, width, height)
        image_part = self.package.unique_part("ppt/media/image1", "." + extension)
        self.package.ensure_default(extension, content_type)
        self.package.put(image_part, data, content_type)
        rid = _add_rel(editor.rels, editor.part, image_part, REL_SUFFIX + "image")
        pic = ET.Element(P + "pic")
        nv = _sub(pic, P + "nvPicPr")
        c_nv = _sub(nv, P + "cNvPr", id="0", name=f"Picture {editor.number}-{index+1}", descr=path.name)
        lock_parent = _sub(nv, P + "cNvPicPr")
        _sub(lock_parent, A + "picLocks", noChangeAspect="1")
        nvpr = _sub(nv, P + "nvPr")
        model_ph = _shape_ph(model) if model is not None else None
        if model_ph is not None and model_ph.get("type", "obj") == "pic":
            nvpr.append(copy.deepcopy(model_ph))
        fill = _sub(pic, P + "blipFill")
        blip = _sub(fill, A + "blip")
        blip.set(R + "embed", rid)
        stretch = _sub(fill, A + "stretch")
        _sub(stretch, A + "fillRect")
        _sub(pic, P + "spPr")
        _set_shape_box(pic, placed)
        properties = pic.find(P + "spPr")
        geom = _sub(properties, A + "prstGeom", prst="rect")
        _sub(geom, A + "avLst")
        editor.append(pic, f"visual[{index}]", model_ph is not None)
        editor.objects[-1].update({"source": str(path), "source_sha256": _sha256_bytes(data),
            "image_partname": _partname(image_part), "fit": "contain", "native_pixels": [pixels_w, pixels_h],
            "crop": [0, 0, 0, 0], "geometry": placed})

    def _add_table(self, editor: SlideEditor, table: dict[str, Any], box: dict[str, int], index: int) -> None:
        columns = table.get("columns", [])
        rows = table.get("rows", [])
        if not isinstance(columns, list) or not columns:
            raise DeckError("Native table requires source-plan columns")
        if any(not isinstance(row, list) or len(row) != len(columns) for row in rows):
            raise DeckError("Every native table row must have exactly one value per source-plan column")
        matrix = [[str(value) for value in columns]] + [[str(value) for value in row] for row in rows]
        row_count = len(matrix)
        requested = float(editor.spec.get("style", {}).get("table_pt", 14))
        column_count = len(columns)
        cell_width_pt = box["width"] / 12700.0 / column_count - 9.0
        row_height_pt = box["height"] / 12700.0 / row_count
        actual = None
        for candidate in range(int(math.ceil(requested)), 8, -1):
            if all(_line_count(value, cell_width_pt, candidate) * candidate * 1.20 + 6 <= row_height_pt
                   for row in matrix for value in row):
                actual = float(candidate)
                break
        if actual is None:
            raise DeckError("Native table cannot fit its source-plan cells at the readable 9pt floor")
        frame = ET.Element(P + "graphicFrame")
        nv = _sub(frame, P + "nvGraphicFramePr")
        _sub(nv, P + "cNvPr", id="0", name=f"Table {editor.number}-{index+1}")
        locks = _sub(nv, P + "cNvGraphicFramePr")
        _sub(locks, A + "graphicFrameLocks", noGrp="1")
        _sub(nv, P + "nvPr")
        _set_shape_box(frame, box)
        graphic = _sub(frame, A + "graphic")
        data = _sub(graphic, A + "graphicData", uri="http://schemas.openxmlformats.org/drawingml/2006/table")
        tbl = _sub(data, A + "tbl")
        table_properties = _sub(tbl, A + "tblPr", firstRow="1", bandRow="1")
        # Use the actual template's default table style; notably, LibreOffice does
        # not display a newly authored table reliably without this reference.
        for rel in self.pres_rels.findall(PR + "Relationship"):
            if rel.get("Type", "").endswith("/tableStyles") and rel.get("TargetMode") != "External":
                styles_part = _resolve_target(self.pres_part, rel.get("Target", ""))
                style_id = self.package.xml(styles_part).get("def")
                if style_id:
                    _sub(table_properties, A + "tableStyleId").text = style_id
                break
        grid = _sub(tbl, A + "tblGrid")
        remaining = box["width"]
        for column in range(column_count):
            width = remaining if column == column_count - 1 else box["width"] // column_count
            _sub(grid, A + "gridCol", w=width)
            remaining -= width
        remaining_height = box["height"]
        for row_index, values in enumerate(matrix):
            height = remaining_height if row_index == row_count - 1 else box["height"] // row_count
            row = _sub(tbl, A + "tr", h=height)
            remaining_height -= height
            for value in values:
                cell = _sub(row, A + "tc")
                body = _sub(cell, A + "txBody")
                _sub(body, A + "bodyPr", wrap="square", anchor="ctr")
                _sub(body, A + "lstStyle")
                para = _sub(body, A + "p")
                run = _sub(para, A + "r")
                _sub(run, A + "rPr", lang="en-US", sz=int(actual * 100), b="1" if row_index == 0 else None, dirty="0")
                node = _sub(run, A + "t")
                node.text = value
                _sub(para, A + "endParaRPr", lang="en-US", sz=int(actual * 100))
                _sub(cell, A + "tcPr", marL="50000", marR="50000", marT="35000", marB="35000")
        editor.append(frame, f"table[{index}]", False)
        editor.objects[-1].update({"editable_native_object": True, "placeholder_geometry_only": True,
                                   "font_pt": actual, "geometry": box, "source_plan_cells": matrix})

    def _migration_wanted(self, shape: ET.Element, migration: dict[str, Any]) -> tuple[bool, str, str]:
        c_nv = _cNvPr(shape)
        shape_id = c_nv.get("id", "") if c_nv is not None else ""
        name = c_nv.get("name", "") if c_nv is not None else ""
        if shape_id in {str(value) for value in migration.get("exclude_shape_ids", [])} or name in set(migration.get("exclude_shape_names", [])):
            return False, "explicitly excluded", "excluded"
        include = {str(value) for value in migration.get("include_shape_ids", [])}
        include_names = set(migration.get("include_shape_names", []))
        if (include or include_names) and shape_id not in include and name not in include_names:
            return False, "not selected by migration include filters", "not_selected"
        if shape.tag == P + "graphicFrame":
            if shape.find(".//" + C + "chart") is not None:
                return True, "native chart", "chart"
            if shape.find("./" + A + "graphic/" + A + "graphicData/" + A + "tbl") is not None:
                return True, "native table", "table"
            return True, "native graphic frame", "graphicFrame"
        if shape.tag == P + "pic":
            return True, "native picture", "picture"
        if shape.tag == P + "grpSp":
            return True, "editable group", "group"
        if shape.tag == P + "cxnSp":
            return True, "editable connector", "connector"
        if shape.tag == P + "sp":
            ph = _shape_ph(shape)
            if ph is not None:
                return False, "source placeholder text is rebuilt through reviewed target placeholders", "source_placeholder"
            if _norm(_shape_text(shape)) and not migration.get("copy_text_shapes", False):
                return False, "non-placeholder source text suppressed by default to avoid duplication", "source_text"
            if _norm(_shape_text(shape)) or migration.get("copy_diagram_shapes", True):
                return True, "editable source autoshape explicitly retained", "autoshape"
        return False, "source decoration not selected", "not_selected"

    def _migrate_source(self, editor: SlideEditor, source_slide_part: str, cloner: RelatedPartCloner) -> dict[str, Any]:
        if self.source is None:
            raise DeckError("Migration requires a starting deck")
        source_root = self.source.xml(source_slide_part)
        source_rels = _relationship_map(self.source.rels(source_slide_part))
        migration = editor.spec.get("migration", {})
        sw, sh = self.source_size
        tw, th = self.size
        scale = min(tw / sw, th / sh) if migration.get("scale_to_template", True) else 1.0
        dx, dy = (tw - sw * scale) / 2, (th - sh * scale) / 2
        records = []
        for shape in _direct_shapes(_slide_tree(source_root)):
            c_nv = _cNvPr(shape)
            source_id = int(c_nv.get("id", "0")) if c_nv is not None else 0
            name = c_nv.get("name", "") if c_nv is not None else ""
            keep, disposition, kind = self._migration_wanted(shape, migration)
            record = {"source_shape_id": source_id, "source_shape_name": name, "migrated": keep,
                      "disposition": disposition, "native_kind": kind}
            if not keep:
                records.append(record)
                continue
            cloned = copy.deepcopy(shape)
            rid_map = {}
            for node in cloned.iter():
                for attribute, old_rid in list(node.attrib.items()):
                    if not attribute.startswith(R):
                        continue
                    rel = source_rels.get(old_rid)
                    if rel is None:
                        raise DeckError(f"Source shape {name} references missing relationship {old_rid}")
                    if rel.get("Type", "").endswith(("/slideLayout", "/notesSlide")):
                        # New template layout/notes relationships are authored separately.
                        node.attrib.pop(attribute, None)
                        continue
                    if old_rid not in rid_map:
                        if rel.get("TargetMode") == "External":
                            new_rid = _add_rel(editor.rels, editor.part, None, rel.get("Type", ""),
                                               external_target=rel.get("Target", ""))
                        else:
                            source_target = _resolve_target(source_slide_part, rel.get("Target", ""))
                            target_part = cloner.clone(source_target)
                            new_rid = _add_rel(editor.rels, editor.part, target_part, rel.get("Type", ""))
                            self.relationship_clone_audit.extend(cloner.audit)
                            cloner.audit.clear()
                        rid_map[old_rid] = new_rid
                    node.set(attribute, rid_map[old_rid])
            original_box = _shape_box(shape)
            if original_box and scale != 1.0:
                translated = _box(original_box["left"] * scale + dx, original_box["top"] * scale + dy,
                                  original_box["width"] * scale, original_box["height"] * scale)
                _set_shape_box(cloned, translated)
            else:
                translated = original_box
            if translated:
                _safe_box(translated, self.size, f"migrated {name}")
                if not migration.get("allow_content_overlap", False):
                    for purpose, box in editor.occupied:
                        overlap = _boxes_intersect(translated, box)
                        if overlap > 0.15:
                            raise DeckError(f"Migrated source object {name} overlaps new {purpose}; use explicit reviewed geometry or allow_content_overlap")
            new_id = editor.next_id()
            for c_node in cloned.iter(P + "cNvPr"):
                c_node.set("id", str(new_id))
                new_id += 1
            extension = editor.tree.find(P + "extLst")
            if extension is None:
                editor.tree.append(cloned)
            else:
                editor.tree.insert(list(editor.tree).index(extension), cloned)
            target_id_node = _cNvPr(cloned)
            target_id = int(target_id_node.get("id", "0")) if target_id_node is not None else None
            if translated:
                editor.occupied.append((f"migrated {name}", translated))
            record.update({"target_shape_id": target_id, "target_shape_name": name,
                           "relationship_id_map": rid_map, "uniform_geometry_scale": scale,
                           "geometry": translated, "preservation": "raw OOXML plus recursively cloned related OPC parts"})
            records.append(record)
        return {"objects": records, "uniform_scale": scale, "offset_emu": [dx, dy],
                "migrated_count": sum(bool(item["migrated"]) for item in records),
                "not_migrated_count": sum(not item["migrated"] for item in records)}

    def _verify_source_reference(self, editor: SlideEditor, visual: dict[str, Any], source_root: ET.Element,
                                 migration: dict[str, Any], index: int) -> None:
        reference = visual.get("source_shape")
        source_shape = None
        for shape in _direct_shapes(_slide_tree(source_root)):
            c_nv = _cNvPr(shape)
            if c_nv is not None and (c_nv.get("id") == str(reference) or c_nv.get("name") == str(reference)):
                source_shape = shape
                break
        if source_shape is None:
            raise DeckError(f"Requested source_shape {reference!r} does not exist on source_slide")
        source_id = int(_cNvPr(source_shape).get("id", "0"))
        ledger = next((item for item in migration["objects"] if item["source_shape_id"] == source_id), None)
        if not ledger or not ledger.get("migrated"):
            raise DeckError(f"Requested source_shape {reference!r} was excluded or cannot migrate natively")
        if not ledger.get("relationship_id_map"):
            used = [value for node in source_shape.iter() for key, value in node.attrib.items() if key.startswith(R)]
            if used:
                raise DeckError(f"Requested source_shape {reference!r} lost its related-part migration mapping")
        editor.objects.append({"purpose": f"visual[{index}]", "source_shape": reference,
            "source_shape_id": source_id, "source_shape_name": _cNvPr(source_shape).get("name", ""),
            "target_shape_id": ledger["target_shape_id"], "target_shape_name": ledger["target_shape_name"],
            "native_kind": ledger["native_kind"], "status": "verified_before_commit", "migrated": True})
        if visual.get("caption"):
            if not visual.get("caption_placeholder"):
                raise DeckError("A migrated source_shape caption requires caption_placeholder so original native geometry remains unchanged")
            model = editor.model(visual.get("caption_placeholder"), "body")
            if model is None:
                raise DeckError("Requested migrated source_shape caption_placeholder is absent on the selected real layout")
            editor.add_text(model, [{"text": str(visual["caption"])}], f"visual[{index}]_caption")

    def make_slide(self, spec: dict[str, Any], number: int, notes_master: str) -> None:
        layout = self.select_layout(spec)
        part = self._base_slide_part(number)
        editor = SlideEditor(self, spec, number, layout, part)
        slide_list = self.pres_root.find(P + "sldIdLst")
        if slide_list is None:
            slide_list = ET.Element(P + "sldIdLst")
            size_node = self.pres_root.find(P + "sldSz")
            position = list(self.pres_root).index(size_node) if size_node is not None else len(self.pres_root)
            self.pres_root.insert(position, slide_list)
        rid = _add_rel(self.pres_rels, self.pres_part, part, REL_SUFFIX + "slide")
        used_ids = {int(item.get("id", "255")) for item in slide_list.findall(P + "sldId") if item.get("id", "").isdigit()}
        slide_id_value = max(used_ids | {255}) + 1
        item = _sub(slide_list, P + "sldId", id=slide_id_value)
        item.set(R + "id", rid)
        slide_record: dict[str, Any] = {"slide_number": number, "slide_id": spec.get("slide_id", f"S{number:02d}"),
            "layout_name": layout["name"], "layout_partname": _partname(layout["part"]),
            "master_partname": _partname(layout["master_part"]), "objects": editor.objects, "warnings": [],
            "missing_placeholders": []}
        # Title and subtitle always materialize from real matching placeholders when available.
        title_model = editor.model("title", "title")
        if title_model is None:
            slide_record["missing_placeholders"].append("title")
        title_entries = [{"text": str(spec.get("title", "")), "bold": spec.get("style", {}).get("title_bold")}]
        editor.add_text(title_model, title_entries, "title")
        if spec.get("subtitle") is not None and str(spec.get("subtitle", "")):
            subtitle_model = editor.model("subtitle", "subtitle")
            if subtitle_model is None:
                if spec.get("allow_textbox_fallback", True) is False:
                    raise DeckError("Required subtitle placeholder is missing and text-box fallback is disabled")
                slide_record["missing_placeholders"].append("subtitle")
            editor.add_text(subtitle_model, [{"text": str(spec["subtitle"])}], "subtitle")
        body_model = editor.model(spec.get("body_placeholder", "body"), "body")
        body_entries = _entries(spec.get("bullets", [])) if spec.get("bullets") else []
        # Resolve object geometry first so implicit body sharing is partitioned, not overlapped.
        infos: dict[tuple[str, int], dict[str, Any]] = {}
        shared = []
        for kind, collection in (("visual", spec.get("visuals", [])), ("table", spec.get("tables", []))):
            for index, obj in enumerate(collection):
                if kind == "visual" and obj.get("source_shape") is not None:
                    continue
                explicit = all(key in obj for key in ("left", "top", "width", "height"))
                model = None
                dedicated = False
                if kind == "visual":
                    model = editor.model(obj.get("placeholder", "picture"), "picture", int(obj.get("occurrence", 0)))
                    dedicated = model is not None
                    if model is None:
                        model = editor.model(obj.get("geometry_from", "body"), "body")
                else:
                    model = editor.model(obj.get("placeholder", "body"), "body")
                    dedicated = obj.get("placeholder") not in (None, "body", "content", "text") and model is not body_model
                if explicit:
                    box = _safe_box(_box(obj["left"], obj["top"], obj["width"], obj["height"]), self.size, f"{kind}[{index}]")
                elif dedicated:
                    box = editor.effective_box(model)
                    if box is None:
                        box = editor.safe_region("body")
                else:
                    box = editor.effective_box(model) or editor.effective_box(body_model) or editor.safe_region("body")
                info = {"model": model, "box": _safe_box(box, self.size, f"{kind}[{index}]"), "dedicated": dedicated}
                infos[(kind, index)] = info
                if not explicit and not dedicated:
                    shared.append((kind, index))
        body_override = None
        if shared:
            full = infos[shared[0]]["box"]
            gap = 110000
            text_height = int(full["height"] * 0.36) if body_entries else 0
            if text_height:
                body_override = dict(full)
                body_override["height"] = text_height
            object_top = full["top"] + text_height + (gap if text_height else 0)
            object_height = full["height"] - text_height - (gap if text_height else 0)
            if object_height < 500000:
                raise DeckError("Insufficient body-region height for editable text plus native objects")
            count = len(shared)
            columns = 1 if count == 1 else 2 if count <= 4 else math.ceil(math.sqrt(count))
            rows = math.ceil(count / columns)
            cell_width = (full["width"] - gap * (columns - 1)) // columns
            cell_height = (object_height - gap * (rows - 1)) // rows
            for position, key in enumerate(shared):
                row, column = divmod(position, columns)
                infos[key]["box"] = _box(full["left"] + column * (cell_width + gap),
                    object_top + row * (cell_height + gap), cell_width, cell_height)
            slide_record["shared_region_count"] = len(shared)
        if body_entries:
            if body_model is None:
                slide_record["missing_placeholders"].append(spec.get("body_placeholder", "body"))
                if spec.get("allow_textbox_fallback", True) is False:
                    raise DeckError("Required body placeholder is missing and text-box fallback is disabled")
            editor.add_text(body_model, body_entries, "body", body_override, bullet=True)
        for selector, raw in spec.get("placeholder_text", {}).items():
            if body_entries and body_model is not None and editor.model(selector, "body") is body_model:
                raise DeckError("Bullets and placeholder_text target the same body placeholder; consolidate the source plan")
            model = editor.model(selector, "body")
            if model is None:
                slide_record["missing_placeholders"].append(str(selector))
                if spec.get("allow_textbox_fallback", True) is False:
                    raise DeckError(f"Required placeholder {selector!r} is absent")
            editor.add_text(model, _entries(raw), "placeholder_text:" + str(selector))
        original_notes = ""
        migration_report = None
        source_root = None
        if self.mode == "adapt_start_deck":
            source_number = int(spec.get("source_slide", number))
            if source_number < 1 or source_number > len(self.source_parts):
                raise DeckError(f"source_slide {source_number} outside 1..{len(self.source_parts)}")
            source_part = self.source_parts[source_number - 1]
            original_notes = self._source_notes(source_part)
            source_root = self.source.xml(source_part) if self.source is not None else None
            cloner = RelatedPartCloner(self.source, self.package) if self.source is not None else None
            migration_report = self._migrate_source(editor, source_part, cloner)
            slide_record["source_slide"] = source_number
            slide_record["migration"] = migration_report
        # Existing source-shape references are audited before any normal visual is added.
        for index, visual in enumerate(spec.get("visuals", [])):
            if visual.get("source_shape") is not None:
                if source_root is None or migration_report is None:
                    raise DeckError("source_shape is valid only in adapt_start_deck with a selected source_slide")
                self._verify_source_reference(editor, visual, source_root, migration_report, index)
                continue
            info = infos[("visual", index)]
            box, _ = self._add_caption(editor, visual, info["box"], f"visual[{index}]")
            self._add_picture(editor, visual, box, info["model"], index)
        for index, table in enumerate(spec.get("tables", [])):
            info = infos[("table", index)]
            box, _ = self._add_caption(editor, table, info["box"], f"table[{index}]")
            self._add_table(editor, table, box, index)
        # Source citations and slide numbers are not silently discarded when requested.
        citation = spec.get("citation_text")
        if not citation and spec.get("show_sources", True) and spec.get("evidence"):
            citation = " | ".join(f"{e.get('evidence_id')}: {Path(str(e.get('source_file', 'source'))).name}, "
                                  f"p.{e.get('page')}, {e.get('locator')}" for e in spec.get("evidence", []))[:500]
        if citation and spec.get("show_sources", True):
            footer = editor.model("footer", "footer")
            footer_box = editor.effective_box(footer)
            if footer_box is None:
                footer_box = editor.safe_region("footer")
            elif footer_box["width"] < self.size[0] * 0.70:
                # Keep the inherited baseline, but do not wrap a source locator into
                # a narrow three-column-master footer at an illegible size.
                footer_box = dict(footer_box)
                footer_box["left"] = int(self.size[0] * 0.07)
                footer_box["width"] = int(self.size[0] * 0.86)
            editor.add_text(footer, [{"text": str(citation)}], "footer", footer_box)
        if spec.get("slide_number") is not None:
            number_model = editor.model("slide_number", "slide_number")
            if number_model is None:
                width, height = self.size
                number_box = _box(width - 600000, height - 400000, 400000, 250000)
                editor.add_text(None, [{"text": str(spec["slide_number"])}], "slide_number", number_box)
            else:
                editor.add_text(number_model, [{"text": str(spec["slide_number"])}], "slide_number")
        slide_record["notes_characters"] = self._add_notes(editor, notes_master, original_notes)
        self.package.put(part, _xml(editor.root), SLIDE_CT)
        self.package.set_rels(part, editor.rels)
        self.package.replace(self.pres_part, _xml(self.pres_root))
        self.package.set_rels(self.pres_part, self.pres_rels)
        self.report["slides"].append(slide_record)
        self.new_slide_records.append({"editor": editor, "spec": spec, "record": slide_record,
                                       "source_root": source_root, "migration": migration_report})

    def build(self) -> None:
        self.cleanup_template_slides()
        notes_master = self.ensure_notes_master()
        for number, spec in enumerate(self.plan["slides"], 1):
            if not isinstance(spec, dict) or not _norm(spec.get("title")):
                raise DeckError(f"Slide {number} requires a nonempty title")
            self.make_slide(spec, number, notes_master)
        self.package.replace(self.pres_part, _xml(self.pres_root))
        self.package.set_rels(self.pres_part, self.pres_rels)
        self.package.finalize_content_types()

    def verify(self, temporary: Path) -> dict[str, Any]:
        reopened = RawPackage.open(temporary)
        errors = reopened.validate_relationships()
        if errors:
            raise DeckError("Round-trip relationship validation failed: " + "; ".join(errors[:12]))
        inspection = inspect_pptx(temporary)
        if inspection.get("status") != "ok" or inspection.get("package_test") != "ok":
            raise DeckError("Round-trip structural inspection failed: " + str(inspection.get("error", inspection.get("package_test"))))
        expected_count = len(self.plan["slides"])
        if inspection.get("slide_count") != expected_count:
            raise DeckError("Round-trip slide count differs from the source plan")
        for category, originals in self.template_protected.items():
            current = inspection.get("protected_part_sha256", {}).get(category, {})
            for name, digest in originals.items():
                if current.get(name) != digest:
                    raise DeckError(f"Protected template part changed: {name}")
        slide_parts = _slide_parts(reopened)
        native_checks = []
        for index, (spec, slide_part, inspected) in enumerate(zip(self.plan["slides"], slide_parts, inspection["slides"]), 1):
            if not inspected.get("layout_partname") or not inspected.get("notes_partname"):
                raise DeckError(f"Saved slide {index} lost its layout or notesSlide relationship")
            if _norm(inspected.get("title")) != _norm(spec.get("title")):
                raise DeckError(f"Saved slide {index} lost its requested editable title")
            if not inspected.get("notes_nonempty"):
                raise DeckError(f"Saved slide {index} has empty speaker notes")
            slide_root = reopened.xml(slide_part)
            shape_texts = [_norm(_shape_text(shape)) for shape in _direct_shapes(_slide_tree(slide_root))]
            shape_texts.extend(_norm(value) for value in slide_root.itertext())
            expected_texts = [spec.get("title", ""), spec.get("subtitle", "")]
            expected_texts.extend(str(item.get("text", "")) if isinstance(item, dict) else str(item) for item in spec.get("bullets", []))
            for raw in spec.get("placeholder_text", {}).values():
                expected_texts.extend(str(item.get("text", "")) if isinstance(item, dict) else str(item) for item in _entries(raw))
            for kind in ("visuals", "tables"):
                for obj in spec.get(kind, []):
                    expected_texts.append(obj.get("caption", ""))
            for table in spec.get("tables", []):
                expected_texts.extend(str(value) for value in table.get("columns", []))
                expected_texts.extend(str(value) for row in table.get("rows", []) for value in row)
            if spec.get("citation_text") and spec.get("show_sources", True):
                expected_texts.append(spec.get("citation_text"))
            missing = [_norm(value) for value in expected_texts if _norm(value) and not any(_norm(value) in text for text in shape_texts)]
            if missing:
                raise DeckError(f"Saved slide {index} is missing requested visible text: {missing[:4]}")
            notes_part = _resolve_target(slide_part, next(rel.get("Target", "") for rel in reopened.rels(slide_part).findall(PR + "Relationship")
                                                        if rel.get("Type", "").endswith("/notesSlide")))
            notes_root = reopened.xml(notes_part)
            notes = _norm(" ".join(notes_root.itertext()))
            if _norm(spec.get("notes", "")) not in notes:
                raise DeckError(f"Saved slide {index} lost the plan speaker notes")
            for evidence in spec.get("evidence", []):
                for key in ("evidence_id", "source_file", "locator", "quote"):
                    if _norm(evidence.get(key, "")) not in notes:
                        raise DeckError(f"Saved slide {index} lost evidence {key} in notes")
            expected_tables = len(spec.get("tables", []))
            migration = self.new_slide_records[index - 1].get("migration")
            if migration:
                expected_tables += sum(item["migrated"] and item["native_kind"] == "table" for item in migration["objects"])
            if inspected.get("native_table_count", 0) < expected_tables:
                raise DeckError(f"Saved slide {index} lost a native editable table")
            native_checks.extend(self._verify_migration_saved(reopened, slide_part, index))
        return {"status": "passed", "relationship_errors": [], "slide_count": expected_count,
                "protected_template_parts_verified": sum(len(items) for items in self.template_protected.values()),
                "native_migration_checks": native_checks, "inspection": inspection}

    def _verify_migration_saved(self, package: RawPackage, slide_part: str, index: int) -> list[dict[str, Any]]:
        record = self.new_slide_records[index - 1]
        migration = record.get("migration")
        if not migration:
            return []
        source_root = record["source_root"]
        source_part = self.source_parts[int(record["spec"].get("source_slide", index)) - 1]
        slide_root = package.xml(slide_part)
        target_shapes = {}
        for shape in _direct_shapes(_slide_tree(slide_root)):
            c_nv = _cNvPr(shape)
            if c_nv is not None:
                target_shapes[c_nv.get("id")] = shape
        checks = []
        for item in migration["objects"]:
            if not item.get("migrated"):
                continue
            target = target_shapes.get(str(item.get("target_shape_id")))
            source_shape = next((shape for shape in _direct_shapes(_slide_tree(source_root))
                if _cNvPr(shape) is not None and int(_cNvPr(shape).get("id", "0")) == item["source_shape_id"]), None)
            if target is None or source_shape is None:
                raise DeckError("Saved migration target shape is missing")
            kind = item["native_kind"]
            status = "verified"
            if kind == "table":
                if _shape_text(source_shape) != _shape_text(target):
                    raise DeckError("Saved migrated native table cell text differs from its source")
            elif kind in ("chart", "picture"):
                for source_node in source_shape.iter():
                    for attr, old_rid in source_node.attrib.items():
                        if not attr.startswith(R):
                            continue
                        source_rel = _relationship_map(self.source.rels(source_part))[old_rid]
                        new_rid = item["relationship_id_map"].get(old_rid)
                        target_rel = _relationship_map(package.rels(slide_part)).get(new_rid)
                        if target_rel is None:
                            raise DeckError("Saved migrated native object lost a slide relationship")
                        source_target = _resolve_target(source_part, source_rel.get("Target", ""))
                        target_target = _resolve_target(slide_part, target_rel.get("Target", ""))
                        if kind == "picture":
                            if self.source.read(source_target) != package.read(target_target):
                                raise DeckError("Saved migrated picture bytes differ from source")
                        else:
                            source_semantic = _xml_semantic(self.source.xml(source_target))
                            target_semantic = _xml_semantic(package.xml(target_target))
                            if source_semantic != target_semantic:
                                raise DeckError("Saved migrated native chart XML differs semantically from source")
                            if not self._workbooks_equal(source_target, target_target, package):
                                raise DeckError("Saved migrated chart workbook chain differs from source")
            else:
                status = "structure_and_relationships_verified"
            checks.append({"slide_number": index, "source_shape_id": item["source_shape_id"],
                           "target_shape_id": item["target_shape_id"], "kind": kind, "status": status})
        return checks

    def _workbooks_equal(self, source_chart: str, target_chart: str, target_package: RawPackage) -> bool:
        source_rels = self.source.rels(source_chart)
        target_rels = target_package.rels(target_chart)
        def workbook_hashes(pkg: RawPackage, chart: str, rels: ET.Element) -> list[str]:
            hashes = []
            for rel in rels.findall(PR + "Relationship"):
                if rel.get("TargetMode") == "External":
                    continue
                target = _resolve_target(chart, rel.get("Target", ""))
                if target.lower().endswith((".xlsx", ".xlsm", ".xls", ".bin")):
                    hashes.append(_sha256_bytes(pkg.read(target)))
            return sorted(hashes)
        return workbook_hashes(self.source, source_chart, source_rels) == workbook_hashes(target_package, target_chart, target_rels)


def _xml_semantic(root: ET.Element) -> Any:
    attributes = tuple(sorted((key, value) for key, value in root.attrib.items() if not key.startswith(R)))
    return (root.tag, attributes, (root.text or "").strip(), tuple(_xml_semantic(child) for child in list(root)))


def build_deck(plan: str | Path, template: str | Path, mode: str, output: str | Path,
               report: str | Path, start_deck: str | Path | None = None) -> dict[str, Any]:
    """Build and atomically commit a PPTX; return the schema-compatible build report."""
    destination = Path(output).resolve()
    report_path = Path(report).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    builder = DeckBuilder(Path(plan), Path(template), mode, Path(start_deck) if start_deck else None)
    builder.build()
    descriptor, temporary_name = tempfile.mkstemp(prefix=destination.stem + ".building-", suffix=".pptx", dir=str(destination.parent))
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        builder.package.save(temporary)
        roundtrip = builder.verify(temporary)
        builder.report["status"] = "built"
        builder.report["backend"] = "stdlib_ooxml"
        builder.report["roundtrip_validation"] = roundtrip
        builder.report["output"] = str(destination)
        builder.report["output_sha256"] = _sha256_file(temporary)
        builder.report["saved_slide_count"] = roundtrip["slide_count"]
        builder.report["saved_layout_chain"] = [{"slide": slide["slide_number"],
            "layout": slide["layout_name"], "layout_part": slide["layout_partname"],
            "master_part": slide["master_partname"], "native_tables": slide["native_table_count"],
            "native_charts": slide["native_chart_count"]} for slide in roundtrip["inspection"]["slides"]]
        builder.report["completed_at"] = _now()
        os.replace(temporary, destination)
    except Exception:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise
    _atomic_json(report_path, builder.report)
    return builder.report


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--template", required=True)
    parser.add_argument("--mode", choices=("from_template", "adapt_start_deck"), required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--start-deck")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        report = build_deck(args.plan, args.template, args.mode, args.output, args.report, args.start_deck)
        print(json.dumps({"status": "built", "backend": "stdlib_ooxml", "output": report["output"],
                          "slides": report["saved_slide_count"], "sha256": report["output_sha256"],
                          "report": str(Path(args.report).resolve())}, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        failure = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}
        try:
            _atomic_json(args.report, failure)
        except Exception as report_exc:
            failure["report_error"] = str(report_exc)
        print(json.dumps(failure, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
