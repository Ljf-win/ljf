# 最小调用示例（example-walkthrough）

> **本文件内容为示意示例（synthetic example），不是任何正式案例，不代表平台评分依据。**

## 1. 输入（示意材料节选）

```
【材料 excerpt.md】(示意)
回流装置由 500 mL 三口烧瓶、球形冷凝管、油浴锅组成；油浴加热至 110 °C。
反应蒸气自烧瓶支管进入冷凝管，冷凝液流入收集瓶；冷凝水自下而上流经冷凝管夹套。
```

## 2. 调用步骤（示意）

```bash
# ① 提取 IR（由 Agent 依 SKILL.md Phase 2 完成, 下为产物示意）
cat /app/work/plan.json   # 见下
# ② 渲染
python3 "$SKILL_DIR/scripts/svgdiagram.py" /app/work/plan.json --out-dir /app/output
# ③ 机械校验
python3 "$SKILL_DIR/scripts/check_diagram.py" /app/work/plan.json --out-dir /app/output --determinism
# ④ 语义复核: 对照 verification-checklist.md 逐条核对并修订 plan.json
# ⑤ 写 result.json（SKILL.md Phase 5 模板）
```

## 3. plan.json 示意（节选，含来源锚点）

```json
{
  "meta": {"case_id": "demo-01", "title": "回流装置示意图(示意)", "kind": "apparatus",
           "canvas_mm": [180, 120]},
  "provenance": "示意示例, 非正式案例; 依据: 示意材料 excerpt.md",
  "entities": [
    {"id": "flask", "label": "三口烧瓶", "shape": "box", "cell": [1, 1], "note": "500 mL",
     "source": {"file": "excerpt.md", "page": null, "excerpt": "500 mL 三口烧瓶", "mode": "text"}},
    {"id": "cond", "label": "球形冷凝管", "shape": "cylinder", "cell": [3, 0],
     "source": {"file": "excerpt.md", "page": null, "excerpt": "球形冷凝管", "mode": "text"}},
    {"id": "bath", "label": "油浴锅", "shape": "tank", "cell": [1, 3], "note": "110 °C",
     "source": {"file": "excerpt.md", "page": null, "excerpt": "油浴加热至 110 °C", "mode": "text"}},
    {"id": "collect", "label": "收集瓶", "shape": "sink", "cell": [5, 2],
     "source": {"file": "excerpt.md", "page": null, "excerpt": "冷凝液流入收集瓶", "mode": "text"}}
  ],
  "relations": [
    {"id": "r1", "from": "flask", "to": "cond", "kind": "pipe", "label": "反应蒸气",
     "color": "#1f77b4",
     "source": {"file": "excerpt.md", "page": null, "excerpt": "蒸气自烧瓶支管进入冷凝管", "mode": "text"}},
    {"id": "r2", "from": "cond", "to": "collect", "kind": "arrow", "label": "冷凝液",
     "color": "#2ca02c",
     "source": {"file": "excerpt.md", "page": null, "excerpt": "冷凝液流入收集瓶", "mode": "text"}}
  ],
  "legend": [
    {"key": "material", "label": "物料", "color": "#1f77b4", "style": "solid", "marker": "arrow"},
    {"key": "product", "label": "产物", "color": "#2ca02c", "style": "solid", "marker": "arrow"}
  ],
  "uncertainty": []
}
```

## 4. 示意输出（明确标注：示例，非正式案例结果）

- `/app/output/diagram.svg`：分层可编辑矢量源（entities/connections/labels/legend 图层）。
- `/app/output/diagram.png`（200 dpi）、`diagram.pdf`：真实渲染预览。
- `/app/output/render_report.json`、`check_report.json`：渲染与校验记录。
- `/app/output/result.json`：case_id、artifacts、sources、verification、uncertainty、change_record。
- 复跑：重跑第②③步即得同一张图（确定性渲染，哈希一致）。

## 5. 期望行为（如何判断成功）

- 图上 4 个实体、2 条连接均能指回 excerpt.md 原句；
- 箭头方向与「进入/流入」一致；图例颜色与连线一致；
- check_diagram.py 返回 verdict=PASS；SVG 可被 Inkscape 打开并修改文本。
