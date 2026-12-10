#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对 plan.json 和真实导出件做机械审计；科学语义仍需按清单人工/模型复核。

用法：python3 check_diagram.py PLAN.json --out-dir DIR [--determinism]
退出码：0=无结构性 FAIL；1=存在 FAIL；2=输入错误。WARN 表示溯源或质量问题，
不会阻止已生成产物保存，但必须写进 result.json 的 verification/limits。
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
from svgdiagram import (Layout, chart_records, phase_box, relation_points,
                        sha256_file)

KINDS = ("apparatus", "process", "route", "chart")
RELKINDS = ("pipe", "arrow", "bidir", "dashed", "recycle", "signal")


def boxes_overlap(a, b, tolerance=0.2):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return (min(ax + aw, bx + bw) - max(ax, bx) > tolerance and
            min(ay + ah, by + bh) - max(ay, by) > tolerance)


def source_issues(source, label):
    issues = []
    if not isinstance(source, dict):
        return [label + " 缺少 source 对象"]
    if not source.get("file"):
        issues.append(label + " 缺少 source.file")
    if not source.get("excerpt") and not source.get("bbox"):
        issues.append(label + " 缺少 source.excerpt 或 bbox")
    if not source.get("mode"):
        issues.append(label + " 缺少 source.mode(text/figure/caption/data)")
    if source.get("mode") == "figure" and not (source.get("page") or source.get("bbox")):
        issues.append(label + " 图面来源需 page 或 bbox")
    return issues


def check(plan, plan_path, out_dir, determinism=False, font=None):
    fails, warns = [], []
    meta = plan.get("meta", {})
    kind = meta.get("kind", "apparatus")
    entities = plan.get("entities", [])
    relations = plan.get("relations", [])
    steps = plan.get("steps", [])
    phases = plan.get("phases", [])
    legend = plan.get("legend", [])
    uncertainty = plan.get("uncertainty", [])
    if kind not in KINDS:
        fails.append("meta.kind=%r 非法" % kind)
    ids = [e.get("id") for e in entities]
    if kind != "chart" and not ids:
        fails.append("entities 为空（chart 类除外）")
    if len(set(ids)) != len(ids) or any(not x for x in ids):
        fails.append("实体 id 为空或重复")
    idset = set(ids)
    relation_ids = [r.get("id") for r in relations]
    if len(set(relation_ids)) != len(relation_ids) or any(not x for x in relation_ids):
        fails.append("关系 id 为空或重复")

    for e in entities:
        if not e.get("label"):
            warns.append("实体 %s 缺 label" % e.get("id"))
        warns.extend(source_issues(e.get("source"), "实体 %s" % e.get("id")))
        if e.get("note") and not (e.get("note_source") or e.get("source")):
            warns.append("实体 %s 的数值 note 缺来源" % e.get("id"))
    for r in relations:
        if r.get("from") not in idset or r.get("to") not in idset:
            fails.append("关系 %s 引用了不存在的端点" % r.get("id"))
        if r.get("kind") not in RELKINDS:
            fails.append("关系 %s kind=%r 非法" % (r.get("id"), r.get("kind")))
        if r.get("from") == r.get("to") and r.get("kind") != "recycle":
            fails.append("关系 %s 非 recycle 自环" % r.get("id"))
        warns.extend(source_issues(r.get("source"), "关系 %s" % r.get("id")))

    if kind == "process":
        nums = [s.get("n") for s in steps]
        if not steps:
            warns.append("process 未提供 steps，无法逐条对照正文顺序")
        if nums != list(range(1, len(nums) + 1)):
            fails.append("步骤编号必须从1连续：%s" % nums)
        for s in steps:
            if s.get("entity") not in idset:
                fails.append("步骤 %s 的 entity=%r 不存在" % (s.get("n"), s.get("entity")))
            warns.extend(source_issues(s.get("source"), "步骤 %s" % s.get("n")))

    member_owner, duplicated = {}, set()
    for ph in phases:
        if not ph.get("id"):
            fails.append("存在无 id 的 phase")
        warns.extend(source_issues(ph.get("source"), "阶段 %s" % ph.get("id")))
        for eid in ph.get("entities", []):
            if eid not in idset:
                fails.append("阶段 %s 包含未知实体 %s" % (ph.get("id"), eid))
            if eid in member_owner:
                duplicated.add(eid)
            member_owner[eid] = ph.get("id")
        for ms in ph.get("milestones", []):
            if not (ms.get("source") or ph.get("source")):
                warns.append("阶段 %s 的里程碑缺来源" % ph.get("id"))
    if duplicated:
        fails.append("实体被多个 phase 重复归属：%s" % sorted(duplicated))
    for e in entities:
        if e.get("phase") and e.get("phase") not in {p.get("id") for p in phases}:
            fails.append("实体 %s 引用了未知 phase" % e.get("id"))
        if e.get("phase") and e["id"] in member_owner and e["phase"] != member_owner[e["id"]]:
            fails.append("实体 %s 的 phase 字段与 phases.entities 冲突" % e["id"])

    used = {(r.get("color", "#1f77b4"),
             "dashed" if r.get("kind") in ("dashed", "signal") else "solid")
            for r in relations}
    declared = {(x.get("color", "#333333"), x.get("style", "solid")) for x in legend}
    if used - declared:
        warns.append("图例缺少实际使用的颜色/线型：%s" % sorted(used - declared))
    if declared - used:
        warns.append("图例含未使用的颜色/线型：%s" % sorted(declared - used))

    uncertain_ids = {e["id"] for e in entities if e.get("uncertain")}
    uncertain_ids |= {r["id"] for r in relations if r.get("uncertain")}
    documented = {u.get("element") for u in uncertainty if isinstance(u, dict)}
    if uncertain_ids - documented:
        warns.append("uncertain 元素未逐条登记：%s" % sorted(uncertain_ids - documented))
    if documented - uncertain_ids:
        warns.append("uncertainty 登记了未标 uncertain 的元素：%s" % sorted(documented - uncertain_ids))

    if kind == "chart":
        try:
            csv_path, actual = chart_records(plan, os.path.dirname(os.path.abspath(plan_path)))
            encoding_path = os.path.join(out_dir, "data_encoding.json")
            if os.path.exists(encoding_path):
                with open(encoding_path, encoding="utf-8") as f:
                    generated = json.load(f).get("rows", [])
                keys = lambda rows: sorted((r.get("row"), r.get("series_index"),
                                            r.get("x_raw"), r.get("y_raw")) for r in rows)
                if keys(actual) != keys(generated):
                    fails.append("data_encoding.json 与实际 CSV/系列映射不一致")
            elif not plan.get("chart", {}).get("data_encoding"):
                warns.append("缺 data_encoding.json：需重新渲染以保留逐点数据映射")
        except Exception as ex:
            fails.append("chart 数据映射失败：%s" % ex)

    if kind != "chart":
        layout = Layout(plan)
        width, height = layout.canvas
        for e in entities:
            box = layout.box(e["id"])
            x, y, w, h = box
            if x < 0 or y < 0 or x + w > width + 0.01 or y + h > height + 0.01:
                fails.append("实体 %s 越出画布：%s" % (e["id"], box))
            if e.get("note") and y + h + 5 > height:
                fails.append("实体 %s 的 note 越出画布" % e["id"])
        ordered = [e["id"] for e in entities]
        for i, first in enumerate(ordered):
            for second in ordered[i + 1:]:
                if boxes_overlap(layout.box(first), layout.box(second)):
                    fails.append("实体框重叠：%s 与 %s；请调整 cell/xy_mm 或改用自动布局" %
                                 (first, second))
        for ph in phases:
            x, y, w, h = phase_box(plan, ph)
            if x < 0 or y < 0 or x + w > width or y + h > height:
                fails.append("阶段 %s 越出画布" % ph.get("id"))
        for r in relations:
            if r.get("from") not in idset or r.get("to") not in idset:
                continue
            points = relation_points(plan, layout, r)
            if len(points) < 2:
                fails.append("关系 %s 无法形成连线" % r.get("id"))
            if any(x < -0.01 or y < -0.01 or x > width + 0.01 or y > height + 0.01
                   for x, y in points):
                fails.append("关系 %s 的连线越出画布" % r.get("id"))
            if any(points[i] == points[i + 1] for i in range(len(points) - 1)):
                fails.append("关系 %s 含零长度线段" % r.get("id"))

    expected = {"diagram.svg": 500, "diagram.png": 1000, "diagram.pdf": 1000}
    for name, minimum in expected.items():
        path = os.path.join(out_dir, name)
        if not os.path.exists(path):
            fails.append("缺少导出件 " + name)
            continue
        if os.path.getsize(path) < minimum:
            fails.append("%s 尺寸异常（%d B）" % (name, os.path.getsize(path)))
        with open(path, "rb") as f:
            head = f.read(4)
        if name.endswith("png") and not head.startswith(b"\x89PNG"):
            fails.append("diagram.png 文件头异常")
        if name.endswith("pdf") and not head.startswith(b"%PDF"):
            fails.append("diagram.pdf 文件头异常")
    svg_path = os.path.join(out_dir, "diagram.svg")
    if os.path.exists(svg_path):
        try:
            root = ET.parse(svg_path).getroot()
            if kind != "chart":
                ids_in_svg = {el.get("id") for el in root.iter() if el.get("id")}
                for name in ("background", "phases", "entities", "connections", "labels",
                             "legend", "annotations"):
                    if "layer-" + name not in ids_in_svg:
                        fails.append("SVG 缺命名图层 " + name)
                for eid in ids:
                    if "entity-" + __import__("svgdiagram").safe_id(eid) not in ids_in_svg:
                        fails.append("SVG 缺实体分组：%s" % eid)
        except Exception as ex:
            fails.append("SVG 无法解析：%s" % ex)

    render_path = os.path.join(out_dir, "render_report.json")
    plan_hash = __import__("hashlib").sha256(open(plan_path, "rb").read()).hexdigest()
    if not os.path.exists(render_path):
        fails.append("缺 render_report.json，无法确认预览属于本 plan")
    else:
        try:
            report = json.load(open(render_path, encoding="utf-8"))
            if report.get("plan_sha256") != plan_hash:
                fails.append("render_report 的 plan 哈希不匹配：存在旧预览或 plan 已改动")
            if report.get("errors"):
                fails.append("render_report 含错误：%s" % report["errors"])
            for name in expected:
                if name not in report.get("files", {}):
                    fails.append("render_report 未登记本次导出的 " + name)
                elif report["files"][name].get("sha256") != sha256_file(os.path.join(out_dir, name)):
                    fails.append(name + " 已被替换或不是本次渲染产物")
        except Exception as ex:
            fails.append("render_report.json 无法解析：%s" % ex)

    if determinism and os.path.exists(svg_path):
        with tempfile.TemporaryDirectory(prefix="diagram-repro-") as td:
            command = [sys.executable, os.path.join(SCRIPT_DIR, "svgdiagram.py"),
                       os.path.abspath(plan_path), "--out-dir", td, "--only", "svg"]
            replay_font = font
            if not replay_font and os.path.exists(render_path):
                try:
                    replay_font = json.load(open(render_path, encoding="utf-8")).get("font_override")
                except Exception:
                    replay_font = None
            if replay_font:
                command.extend(["--font", replay_font])
            run = subprocess.run(command, capture_output=True, text=True, timeout=120)
            repeat = os.path.join(td, "diagram.svg")
            if run.returncode or not os.path.exists(repeat):
                fails.append("确定性重渲染失败：%s" % run.stderr[-300:])
            elif sha256_file(svg_path) != sha256_file(repeat):
                fails.append("同一 plan 两次渲染 SVG 哈希不一致")
            elif os.path.exists(render_path):
                render = json.load(open(render_path, encoding="utf-8"))
                render["deterministic"] = {"svg": True, "font": replay_font,
                                           "checked_by": "check_diagram.py"}
                with open(render_path, "w", encoding="utf-8") as f:
                    json.dump(render, f, ensure_ascii=False, indent=1)
    return fails, list(dict.fromkeys(warns))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("plan")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--determinism", action="store_true")
    parser.add_argument("--font", default=None, help="与主渲染一致的显式字体（可选）")
    args = parser.parse_args()
    if not os.path.isfile(args.plan):
        print(json.dumps({"verdict": "ERROR", "fails": ["plan 不存在"]}, ensure_ascii=False))
        return 2
    try:
        plan = json.load(open(args.plan, encoding="utf-8"))
        fails, warns = check(plan, args.plan, args.out_dir, args.determinism,
                             font=args.font)
    except Exception as ex:
        fails, warns = ["检查器异常：%s: %s" % (type(ex).__name__, ex)], []
    os.makedirs(args.out_dir, exist_ok=True)
    report = {"verdict": "FAIL" if fails else "PASS",
              "counts": {"fails": len(fails), "warns": len(warns)},
              "fails": fails, "warns": warns,
              "note": "机械审计通过不等于科学语义正确；仍须按 verification-checklist.md 复核。"}
    with open(os.path.join(args.out_dir, "check_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(json.dumps(report, ensure_ascii=False))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
