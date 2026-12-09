# 数据模式：case 输入 / relation_table / model.json / data.json / result.json

Agent 负责判断与填充，脚本负责解析、校验与装配；任何一方不得改字段名或值的形状。
**先读真实文件，不要按本文档假设材料内容。**

## 1. case 输入期望（/input/case.json，实际形状以运行时读到的为准）

常见形状：

```json
{
  "case_id": "…",
  "materials": ["…pdf / 文本 / 已有 svg…"],
  "constraints": {"figure_format": "svg + png + pdf", "canvas": "…", "style": "…"},
  "output_contract": {"字段名": "要求描述"}
}
```

- `output_contract` 可能不存在、是 dict、或 list（字符串或 `{name: …}` 对象）。
  存在时必须逐字段镜像；答不了的字段保留键名、显式 `null`，并在
  `null_reasons` 里写一句原因。不存在时用本文件 §4 默认契约。
- 材料路径在 case.json 里可能相对 `/input` 或绝对；找不到就按存在材料继续，
  缺口进 `uncertainty`。

## 2. relation_table.json（Step 3 产出，Agent 亲自抽取）

```json
{
  "case_id": "与 case.json 一致",
  "entities": [
    {"id": "APC", "label": "APC", "type": "protein",
     "evidence": {"quote": "…逐字…", "locator": "paper.pdf p.2 ¶1", "source": "doi:…"}}
  ],
  "relations": [
    {"id": "r1", "from": "Wnt", "to": "Frizzled", "type": "binds",
     "direction": "A_to_B", "label": "",
     "evidence": {"quote": "…逐字…", "locator": "…", "source": "…"},
     "review": {"negation_checked": true, "semantic_note": "…"}}
  ],
  "groups": [
    {"id": "g1", "label": "…complex", "members": ["APC", "Axin"],
     "evidence": {"quote": "…", "locator": "…", "source": "…"}}
  ],
  "uncertainty": ["同义词合并、unknown 方向、引文冲突说明……"]
}
```

硬约束（`model_check.py` 强制执行）：

- `type` 限 9 种：`activates inhibits binds modifies transports indirect
  precedes contains parallels`；`direction` 限 `A_to_B B_to_A bidirectional
  unknown`。
- 关系 `evidence.quote` 必填且是材料文本逐字子串（只修 PDF 换行）；缺引文 =
  error，拒绝出图。实体缺引文 = warn，如实带出。
- `from`/`to` 编码语句语义（"A inhibits B" ⇒ from=A, to=B），不是布局提示。
- 数值/单位/浓度逐字进 label（"3.3–10.4%"），不四舍五入、不补单位。
- `contains` 必须配 `groups`；包含画嵌套框，绝不画成边或并列。

## 3. model.json（Step 4，= relation_table 两表 + groups + 图面字段）

在 relation_table.json 基础上加图面字段：`title`、`figure_label`（如
"Figure 3a"）、`canvas_width`（内容放不下会自动加宽并记 canvas_expanded
警告，绝不裁剪）、`physical_width_mm`（打印物理宽度）、`legend_extra`
（`[{key, meaning}]`，如颜色语义）、`export_preset`（见
references/export-presets.md）。关系可加 `label`（边标签，如修饰类型
"Ub"）与 `direct: false`（证据只支持间接效应 → 虚线）。

## 4. data.json（图表案例专用；Step 3 产出，Agent 亲自转录数据）

```json
{
  "chart_type": "grouped_bar | stacked_bar | bar | line | scatter",
  "title": "…", "figure_label": "Figure 2b",
  "x": {"label": "Time (h)", "categories": ["0","2","4","8"],
        "evidence": {"quote": "…", "locator": "…", "source": "…"}},
  "y": {"label": "Relative viability (%)", "min": 0, "max": null,
        "evidence": {"quote": "…", "locator": "…", "source": "…"}},
  "series": [
    {"name": "siCtrl", "color": null, "values": [1.0, 0.98, 1.02],
     "errors": [0.05, 0.04, 0.06], "error_kind": "sd",
     "evidence": {"quote": "…", "locator": "…", "source": "…"}}
  ],
  "error_kind": "sd | sem",
  "legend_extra": [{"key": "…", "meaning": "…"}]
}
```

- `values` 数量必须等于 `x.categories` 数量；`errors` 同理或为 null。
- 数值转录逐字保真；error bar 的类型（SD/SEM/CI/n）从材料读出记入
  `error_kind`；材料没写就不要声称。
- 图例与数据映射由 `make_chart.py` 从 data.json 生成，`verify_svg.py`
  回读柱高/点位反算数值——改数据 = 改 data.json 重跑渲染链，图同步更新。

## 5. result.json（Step 1 先写全 null 保底版，Step 7 补成终稿）

```json
{
  "case_id": "…",
  "status": "running | complete | partial | failed_input | failed_render",
  "<output_contract 镜像字段>": "……",
  "editable_source": {"svg": "/app/output/figure.svg", "model": "/app/output/model.json",
                      "note": "分层 SVG；每个元素带 data-evidence-*"},
  "exported_artifacts": [{"path": "…_300dpi.png", "format": "png", "dpi": 300,
                          "backend": "…", "checks": [{"check":"…","ok":true,"detail":"…"}]}],
  "rendered_preview": "/app/output/figure_300dpi.png",
  "entity_relation_table": {"entities": 6, "relations": 4, "groups": 1,
                            "detail": "/app/output/model.json"},
  "verification_report": {"pass": 18, "fail": 0, "warn": 2,
                          "detail": "/app/work/verify.json"},
  "sources": [{"path": "…", "sha256": "…", "role": "material"}],
  "uncertainty": ["…"],
  "null_reasons": {"字段名": "未答原因（一句）"},
  "change_records": [{"step": "…", "change": "…", "why": "…"}]
}
```

- `status=complete` 的条件：verify fail=0 且导出合规检查全过；否则
  `partial` + 残留项说明。部分结果必须写明自己的边界。
- 校验：`python /skills/weekly-skill/scripts/check_result.py --result
  /app/output/result.json --case /input/case.json`，退出码 0 才算通过。

## 6. 目录约定

- 工作区：`/app/work/`（materials_index.json、relation_table.json、model.json /
  data.json、figure.svg、layout.json、verify.json、review.md）
- 产物：`/app/output/`（result.json、figure.svg、model.json / data.json、
  `<name>_300dpi.png`、`<name>.pdf`、export_report.json）
- Skill 根：`/skills/weekly-skill/`（脚本一律绝对路径调用；评测容器 CWD
  不可控，相对路径会丢分）
