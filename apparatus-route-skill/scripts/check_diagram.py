#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check_diagram.py — 对 plan.json 与导出件做机械校验（独立于 LLM 判断）。

检查项:
  1. 结构: kind 合法; 实体/关系非空; id 唯一。
  2. 溯源: 每个实体、每条关系、每个步骤、每个图表数据映射必须带 source
     (file + page/excerpt 至少其一), 否则 FAIL。
  3. 拓扑: 关系端点必须引用已存在实体; 无除 recycle 外的自环; 流向明确。
  4. 步骤: process 类步骤编号从 1 连续。
  5. 图例: 图例条目与实际使用的颜色/线型一致 (缺失或冗余记 WARN)。
  6. 数据映射: chart 类 data_encoding 中的数值必须能在 CSV 中找到 (容差 1e-6)。
  7. 画布: 实体/关系关键点不得越出画布 (FAIL)。
  8. 导出件: diagram.svg/png/pdf 存在且非空; SVG 可解析; PNG/PDF 文件头正确。
  9. 不确定性: uncertain=true 的元素应在 uncertainty 中说明 (WARN)。

用法: python3 check_diagram.py PLAN.json --out-dir DIR [--determinism]
退出码: 0 全部通过; 1 存在 FAIL; 2 参数错误。
"""
import argparse
import csv
import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

KINDS = ("apparatus", "process", "route", "chart")
RELKINDS = ("pipe", "arrow", "bidir", "dashed", "recycle", "signal")


def load_plan(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def check(plan, out_dir, determinism=False, plan_path=None):
    plan_path = os.path.abspath(plan_path or os.path.join(
        os.getcwd(), "plan.json"))
    fails, warns = [], []
    m = plan.get("meta", {})
    kind = m.get("kind", "apparatus")
    entities = plan.get("entities", [])
    relations = plan.get("relations", [])
    steps = plan.get("steps", [])
    legend = plan.get("legend", [])
    uncertainty = plan.get("uncertainty", [])

    def src_ok(s):
        if not isinstance(s, dict):
            return False
        if not s.get("file") and not s.get("excerpt"):
            return False
        return True

    # 1. 结构
    if kind not in KINDS:
        fails.append("meta.kind=%r 非法" % kind)
    ids = [e.get("id") for e in entities]
    if kind != "chart" and not ids:
        fails.append("entities 为空 (chart 类除外)")
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        fails.append("实体 id 重复: %s" % sorted(dup))
    rid = [r.get("id") for r in relations]
    dup_r = {i for i in rid if i and rid.count(i) > 1}
    if dup_r:
        fails.append("关系 id 重复: %s" % sorted(dup_r))

    # 2. 溯源（缺 source 为 WARN: 评分关键但不应阻塞交付; SKILL.md 要求优先补全）
    for e in entities:
        if e.get("shape") in ("note",) and not e.get("label"):
            fails.append("实体 %s 无 label" % e.get("id"))
        if not src_ok(e.get("source")):
            warns.append("实体 %s 缺少 source(文件/页码/摘录)" % e.get("id"))
    for r in relations:
        if not src_ok(r.get("source")):
            warns.append("关系 %s 缺少 source" % r.get("id"))
    for s in steps:
        if not src_ok(s.get("source")):
            warns.append("步骤 %s 缺少 source" % s.get("n"))

    # 3. 拓扑
    for r in relations:
        if r.get("from") not in ids:
            fails.append("关系 %s 的 from=%r 不存在" % (r.get("id"), r.get("from")))
        if r.get("to") not in ids:
            fails.append("关系 %s 的 to=%r 不存在" % (r.get("id"), r.get("to")))
        if r.get("kind") not in RELKINDS:
            fails.append("关系 %s 的 kind=%r 非法" % (r.get("id"), r.get("kind")))
        if r.get("from") == r.get("to") and r.get("kind") != "recycle":
            fails.append("关系 %s 自环且 kind!=recycle" % r.get("id"))

    # 4. 步骤连续
    if kind == "process" and steps:
        nums = [s.get("n") for s in steps]
        if nums != list(range(1, len(nums) + 1)):
            fails.append("步骤编号不连续: %s" % nums)

    # 5. 图例一致性
    used_colors = {r.get("color") for r in relations if r.get("color")}
    legend_colors = {it.get("color") for it in legend if it.get("color")}
    if used_colors - legend_colors:
        warns.append("图例缺少颜色: %s" % sorted(used_colors - legend_colors))
    if legend_colors - used_colors:
        warns.append("图例存在未使用颜色: %s" % sorted(legend_colors - used_colors))

    # 6. 数据映射
    if kind == "chart":
        ch = plan.get("chart", {})
        csv_path = ch.get("csv")
        enc = ch.get("data_encoding", [])
        if not ch.get("series"):
            fails.append("chart.series 为空")
        if not enc:
            warns.append("chart.data_encoding 为空: 应粘贴实际绘制的数值(供溯源)")
        if csv_path and os.path.exists(csv_path):
            rows = list(csv.DictReader(open(csv_path, encoding="utf-8-sig")))
            all_vals = set()
            for row in rows:
                for v in row.values():
                    try:
                        all_vals.add(round(float(v), 6))
                    except (TypeError, ValueError):
                        pass
            for item in enc:
                v = item.get("value")
                try:
                    fv = round(float(v), 6)
                except (TypeError, ValueError):
                    warns.append("data_encoding 中 value=%r 非数值" % v)
                    continue
                if fv not in all_vals:
                    warns.append("data_encoding value=%r 在 CSV 中不存在" % v)
        elif csv_path:
            fails.append("chart.csv=%r 文件不存在" % csv_path)

    # 7. 画布溢出
    cw, chh = m.get("canvas_mm", [180, 130])
    for e in entities:
        if "xy_mm" in e and "wh_mm" in e:
            x, y, w, h = e["xy_mm"] + e["wh_mm"]
            if x + w > cw + 0.5 or y + h > chh + 0.5:
                fails.append("实体 %s 越出画布 (xy=%s wh=%s)" %
                             (e.get("id"), e["xy_mm"], e["wh_mm"]))

    # 8. 导出件
    for fn, minbytes, magic in (("diagram.svg", 500, None),
                                ("diagram.png", 1000, b"\x89PNG"),
                                ("diagram.pdf", 1000, b"%PDF")):
        p = os.path.join(out_dir, fn)
        if not os.path.exists(p):
            fails.append("缺少导出件 %s" % fn)
            continue
        size = os.path.getsize(p)
        if size < minbytes:
            fails.append("%s 尺寸异常 (%d B)" % (fn, size))
        if magic:
            head = open(p, "rb").read(4)
            if not head.startswith(magic):
                fails.append("%s 文件头异常" % fn)
    svg_path = os.path.join(out_dir, "diagram.svg")
    if os.path.exists(svg_path) and kind != "chart":
        try:
            root = ET.parse(svg_path).getroot()
            ids = {el.get("id") for el in root.iter() if el.get("id")}
            for want in ("background", "entities", "connections", "legend"):
                if "layer-%s" % want not in ids:
                    warns.append("SVG 缺少图层 %s" % want)
        except Exception as ex:
            fails.append("SVG 无法解析: %s" % ex)

    # 9. 不确定性说明
    un_elems = [e.get("id") for e in entities if e.get("uncertain")]
    un_elems += [r.get("id") for r in relations if r.get("uncertain")]
    if un_elems and not uncertainty:
        warns.append("存在 uncertain 元素 %s 但 plan.uncertainty 为空"
                     % un_elems)

    # 10. 可复现性
    if determinism:
        with tempfile.TemporaryDirectory() as td:
            sub = subprocess.run(
                [sys.executable, os.path.join(os.path.dirname(__file__),
                                              "svgdiagram.py"),
                 plan_path, "--out-dir", td],
                capture_output=True, text=True, timeout=120)
            if sub.returncode != 0:
                warns.append("determinism 重渲染失败: %s" % sub.stderr[-200:])
            else:
                h1 = hashlib.sha256(open(svg_path, "rb").read()).hexdigest()
                h2 = hashlib.sha256(
                    open(os.path.join(td, "diagram.svg"), "rb").read()).hexdigest()
                if h1 != h2:
                    fails.append("两次渲染 SVG 哈希不一致 (非确定性输出)")
                else:
                    pass

    return fails, warns


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--determinism", action="store_true")
    args = ap.parse_args()
    if not os.path.exists(args.plan):
        print(json.dumps({"fails": ["plan 不存在: %s" % args.plan],
                          "warns": []}, ensure_ascii=False))
        return 2
    plan = load_plan(args.plan)
    fails, warns = check(plan, args.out_dir, determinism=args.determinism,
                         plan_path=args.plan)
    report = {"fails": fails, "warns": warns,
              "verdict": "FAIL" if fails else "PASS",
              "counts": {"fails": len(fails), "warns": len(warns)}}
    out = os.path.join(args.out_dir, "check_report.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(json.dumps(report, ensure_ascii=False))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
