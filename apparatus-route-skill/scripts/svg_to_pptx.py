#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
svg_to_pptx.py — 将渲染结果打包进可编辑 PPTX（可选、尽力而为）。

行为: 若 python-pptx 可用, 生成 diagram.pptx:
  - 第 1 页: 图题 + PNG 预览 (原图比例);
  - 第 2 页: 来源与不确定性备注 (notes 也写入 speaker notes)。
若依赖不可用, 退出码 2 并输出明确说明, 不影响主交付 (SVG/PNG/PDF)。

用法: python3 svg_to_pptx.py PLAN.json --out-dir DIR [--png PATH]
"""
import argparse
import json
import os
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--png", default=None)
    args = ap.parse_args()
    try:
        from pptx import Presentation
        from pptx.util import Inches
    except ImportError:
        sys.stderr.write("[skip] python-pptx 不可用, 跳过 PPTX (不影响其他交付)\n")
        return 2
    plan = json.load(open(args.plan, encoding="utf-8"))
    m = plan.get("meta", {})
    png = args.png or os.path.join(args.out_dir, "diagram.png")
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    title = m.get("title", "Diagram")
    prov = plan.get("provenance", "")
    # 第 1 页: 图
    s1 = prs.slides.add_slide(prs.slide_layouts[5])
    tb = s1.shapes.add_textbox(Inches(0.4), Inches(0.2), Inches(12.5), Inches(0.7))
    tb.text_frame.text = title
    if os.path.exists(png):
        s1.shapes.add_picture(png, Inches(0.5), Inches(1.0), height=Inches(5.8))
    cap = s1.shapes.add_textbox(Inches(0.4), Inches(6.9), Inches(12.5), Inches(0.5))
    cap.text_frame.text = prov
    # 第 2 页: 来源与不确定性
    s2 = prs.slides.add_slide(prs.slide_layouts[5])
    tb2 = s2.shapes.add_textbox(Inches(0.4), Inches(0.3), Inches(12.5), Inches(6.8))
    lines = ["来源与修改记录 (由 plan.json 生成)"]
    for e in plan.get("entities", []):
        src = e.get("source") or {}
        lines.append("- %s(%s): %s %s p.%s | %s" % (
            e.get("label"), e.get("id"), src.get("file", ""),
            "" if not src.get("page") else "p.%s" % src["page"],
            "", (src.get("excerpt") or "")[:80]))
    for r in plan.get("relations", []):
        src = r.get("source") or {}
        lines.append("- %s -> %s [%s]: %s" % (
            r.get("from"), r.get("to"), r.get("kind", ""),
            (src.get("excerpt") or "")[:80]))
    for u in plan.get("uncertainty", []):
        lines.append("- 不确定: %s" % str(u)[:120])
    tb2.text_frame.text = "\n".join(lines[:60])
    notes = s2.notes_slide.notes_text_frame
    notes.text = "来源锚点\n" + "\n".join(lines)
    out = os.path.join(args.out_dir, "diagram.pptx")
    prs.save(out)
    print(json.dumps({"files": {"diagram.pptx": os.path.getsize(out)}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
