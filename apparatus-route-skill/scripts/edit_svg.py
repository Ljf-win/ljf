#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""保留未修改节点的 SVG 定点编辑器（仅用于已有可编辑 SVG）。

用法：
  python3 edit_svg.py SOURCE.svg EDITS.json --out-dir DIR [--render]

EDITS.json 示例（字段为接口示意，不含任何正式案例答案）：
{"source_asset":{"sha256":"可选，核对输入原图"},
 "edits":[{"target_id":"label_a","operation":"set_text","value":"新文本",
           "reason":"按材料修正标签","source":{"file":"paper.pdf","page":2,"mode":"text",
           "excerpt":"原文术语"}}]}
支持 set_text、set_attribute、remove_attribute、set_style。
输出 diagram.svg、edit_report.json；--render 额外尝试 diagram.png/pdf，
需要 CairoSVG、rsvg-convert 或 Inkscape 之一，不可用会如实报错而保留 SVG。
"""
import argparse
import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
from svgdiagram import sha256_file


def element_hash(element):
    return hashlib.sha256(ET.tostring(element, encoding="utf-8")).hexdigest()


def find_by_id(root, target):
    for element in root.iter():
        if element.get("id") == target:
            return element
    return None


def local_name(tag):
    return tag.rsplit("}", 1)[-1]


def set_text(element, value):
    target = element
    if local_name(target.tag) != "text":
        target = next((x for x in element.iter() if local_name(x.tag) == "text"), None)
    if target is None:
        raise ValueError("目标元素及其子节点中没有 <text>")
    for child in list(target):
        target.remove(child)
    target.text = str(value)


def set_style(element, name, value):
    rules = {}
    for item in (element.get("style") or "").split(";"):
        if ":" in item:
            key, old = item.split(":", 1)
            rules[key.strip()] = old.strip()
    before = rules.get(name)
    rules[name] = str(value)
    element.set("style", ";".join("%s:%s" % (k, v) for k, v in rules.items()))
    return before


def apply_edit(root, edit):
    target_id = edit.get("target_id")
    element = find_by_id(root, target_id)
    if element is None:
        raise ValueError("找不到 target_id=%r" % target_id)
    operation = edit.get("operation")
    if operation == "set_text":
        before = "".join(element.itertext())
        set_text(element, edit.get("value", ""))
        after = "".join(element.itertext())
    elif operation == "set_attribute":
        name = edit.get("name")
        if not name:
            raise ValueError("set_attribute 需要 name")
        before = element.get(name)
        element.set(name, str(edit.get("value", "")))
        after = element.get(name)
    elif operation == "remove_attribute":
        name = edit.get("name")
        if not name:
            raise ValueError("remove_attribute 需要 name")
        before = element.get(name)
        if name in element.attrib:
            del element.attrib[name]
        after = None
    elif operation == "set_style":
        name = edit.get("name")
        if not name:
            raise ValueError("set_style 需要 name")
        before = set_style(element, name, edit.get("value", ""))
        after = dict(item.split(":", 1) for item in element.get("style", "").split(";")
                     if ":" in item).get(name)
    else:
        raise ValueError("不支持的 operation=%r" % operation)
    return before, after


def render_with_available_backend(svg_path, png_path, pdf_path, dpi):
    errors = {}
    try:
        import cairosvg
        try:
            cairosvg.svg2png(url=svg_path, write_to=png_path, scale=dpi / 96.0)
            cairosvg.svg2pdf(url=svg_path, write_to=pdf_path)
            return errors
        except Exception as ex:
            errors["cairosvg"] = str(ex)
    except ImportError:
        pass
    rsvg = shutil.which("rsvg-convert")
    if rsvg:
        try:
            subprocess.run([rsvg, "-f", "png", "-d", str(dpi), "-p", str(dpi),
                            "-o", png_path, svg_path], check=True, timeout=90,
                           capture_output=True)
            subprocess.run([rsvg, "-f", "pdf", "-o", pdf_path, svg_path],
                           check=True, timeout=90, capture_output=True)
            return errors
        except Exception as ex:
            errors["rsvg-convert"] = str(ex)
    inkscape = shutil.which("inkscape")
    if inkscape:
        try:
            subprocess.run([inkscape, svg_path, "--export-type=png",
                            "--export-dpi=%s" % dpi, "--export-filename=" + png_path],
                           check=True, timeout=90, capture_output=True)
            subprocess.run([inkscape, svg_path, "--export-type=pdf",
                            "--export-filename=" + pdf_path],
                           check=True, timeout=90, capture_output=True)
            return errors
        except Exception as ex:
            errors["inkscape"] = str(ex)
    if not errors:
        errors["dependency"] = "需要 CairoSVG、rsvg-convert 或 Inkscape；原始 SVG 已保留。"
    return errors


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source")
    parser.add_argument("edits")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--render", action="store_true")
    parser.add_argument("--dpi", type=int, default=200)
    args = parser.parse_args()
    os.makedirs(args.out_dir, exist_ok=True)
    report = {"source_asset": os.path.basename(args.source),
              "source_sha256": sha256_file(args.source), "changes": [],
              "unchanged_nodes_verified": False, "preview_errors": {}}
    try:
        spec = json.load(open(args.edits, encoding="utf-8"))
        declared = (spec.get("source_asset") or {}).get("sha256")
        if declared and declared != report["source_sha256"]:
            raise ValueError("source_asset.sha256 与实际输入不一致")
        tree = ET.parse(args.source)
        root = tree.getroot()
        before = {id(element): element_hash(element) for element in root.iter()}
        edits = spec.get("edits", [])
        if not isinstance(edits, list) or not edits:
            raise ValueError("edits 必须是非空数组；重构图请使用 svgdiagram.py 而非此编辑器")
        for edit in edits:
            before_text, after_text = apply_edit(root, edit)
            report["changes"].append({
                "target_id": edit.get("target_id"), "operation": edit.get("operation"),
                "name": edit.get("name"), "before": before_text, "after": after_text,
                "reason": edit.get("reason"), "source": edit.get("source")})
        changed_targets = {x.get("target_id") for x in edits}
        target_nodes = [find_by_id(root, target) for target in changed_targets]
        target_nodes = [node for node in target_nodes if node is not None]
        text_targets = [find_by_id(root, edit.get("target_id")) for edit in edits
                        if edit.get("operation") == "set_text"]
        unchanged_ok = True
        for element in root.iter():
            if element.get("id") in changed_targets:
                continue
            # 祖先分组因包含已修改子节点而哈希变化，不代表其未修改属性被改。
            if any(node in list(element.iter()) for node in target_nodes):
                continue
            if any(element in list(node.iter()) for node in text_targets if node is not None):
                continue
            if before.get(id(element)) != element_hash(element):
                unchanged_ok = False
                break
        report["unchanged_nodes_verified"] = unchanged_ok
        if not unchanged_ok:
            raise ValueError("检测到非目标节点变化，已拒绝标记为源保留编辑")
        out_svg = os.path.join(args.out_dir, "diagram.svg")
        tree.write(out_svg, encoding="utf-8", xml_declaration=True)
        report["output_sha256"] = sha256_file(out_svg)
        report["input_unchanged"] = sha256_file(args.source) == report["source_sha256"]
        if args.render:
            report["preview_errors"] = render_with_available_backend(
                out_svg, os.path.join(args.out_dir, "diagram.png"),
                os.path.join(args.out_dir, "diagram.pdf"), args.dpi)
        for name in ("diagram.svg", "diagram.png", "diagram.pdf"):
            path = os.path.join(args.out_dir, name)
            if os.path.isfile(path):
                report.setdefault("files", {})[name] = {
                    "bytes": os.path.getsize(path), "sha256": sha256_file(path)}
        with open(os.path.join(args.out_dir, "edit_report.json"), "w",
                  encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
        print(json.dumps(report, ensure_ascii=False))
        return 1 if report["preview_errors"] else 0
    except Exception as ex:
        report["error"] = "%s: %s" % (type(ex).__name__, ex)
        with open(os.path.join(args.out_dir, "edit_report.json"), "w",
                  encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
        sys.stderr.write("[error] %s\n" % report["error"])
        return 2


if __name__ == "__main__":
    sys.exit(main())
