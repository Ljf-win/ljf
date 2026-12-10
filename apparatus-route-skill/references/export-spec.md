# 导出与复跑规范（export-spec）

## 1. 每个案例的实际交付

| 文件 | 角色 | 验证重点 |
|---|---|---|
| `diagram.svg` | 可编辑源 | 文本仍是 `<text>`；非 chart 有命名图层及 entity-/relation- 分组 |
| `diagram.png` | 栅格预览 | 默认 200 dpi、白底、无方框，内容与 SVG 同画布 |
| `diagram.pdf` | 矢量预览 | 同画布，可缩放、中文可读 |
| `plan.json` | 重建事实源 | 实体/关系/步骤/阶段/来源/不确定性完整 |
| `data_encoding.json` | chart 逐点来源 | 由脚本从实际 CSV 生成，行号、系列、x/y 原值齐全 |
| `render_report.json` | 本次渲染记录 | plan 哈希、实际生成文件、文件哈希、字体与错误 |
| `check_report.json` | 图面机械审计 | 重叠、越界、端点、步骤、阶段、图例、数据、格式、确定性 |
| `result.json` | 合同结果 | case_id、全部原 output_contract 字段、真实 artifacts/limits |
| `contract_report.json` | 合同核验 | 必需字段/文件/SHA、complete 与 status 一致性 |

源保留编辑通道另交 `source_figure.svg`、`edits.json`、`edit_report.json`，逐项记录 target_id、
before/after、依据、原图 SHA，以及 `unchanged_nodes_verified=true`。只有 PDF/位图时保存
`source_figure.png/.pdf` 作为来源证据，产物称“重构图”，不声称保留原矢量节点。

## 2. 同一画布与真实预览

- 重建通道由 `svgdiagram.py` 在**同一 Matplotlib Figure**上连续导出 SVG/PNG/PDF。
- SVG 后处理只重排 XML 分组，不改坐标或图形；避免三个后端出现不同箭头、步骤或里程碑。
- `render_report.plan_sha256` 必须等于当前 plan 哈希。每次修改 plan 后重新渲染，
  不得沿用旧 PNG/PDF。
- SVG 的 `width/height/viewBox` 由 Matplotlib 统一生成；禁止手工混用 mm 和 px 坐标。
- PDF 字体 Type42，SVG 文本不路径化；中文优先 Noto/Source Han/文泉驿，可用 `--font` 指定。

## 3. 画布与图面可读性

- 默认 180×130 mm，密集装置可增至 ≤300×220 mm；实体超过 12 个优先拆图或扩展画布。
- 不填 cell 时使用自动无重叠布局；显式 cell/xy_mm 必须经重叠与越界检查。
- 文字保持原文，可换行但不得为塞入小框而硬缩写科学术语。小图仍需检查实际 PNG，而不只看 SVG。
- 图例只包含实际使用的颜色/线型；recycle 单箭头，bidirectional 才双箭头。

## 4. 可编辑性与分组

非 chart SVG 包含 `layer-background/phases/entities/connections/labels/legend/annotations`。
每个实体/关系按 `entity-<id>`、`relation-<id>` 分组，保留 `data-source-file/page/mode`。
chart SVG 保持 Matplotlib 原生坐标轴、刻度和文本，可由编辑器继续修改；逐点数据在
`data_encoding.json` 中复核。

## 5. 确定性与复跑

- 同一 plan 重复输出 SVG 必须字节级一致：`check_diagram.py PLAN --out-dir DIR --determinism`。
- `deterministic` 字段未被实际检查前为 null，不预先宣称 true。
- 输出目录应含事实源和必要渲染脚本。重建复跑：
  `python3 scripts/svgdiagram.py plan.json --out-dir .`
- 已有 SVG 编辑复跑：原始 `source_figure.svg` + `edits.json` + `edit_svg.py`。
  直接手改 diagram.svg 后，不更新事实源就不能声称复跑会保留该手改。
- result.json 的 artifacts 由 `case_contract.py` 实测大小/SHA；失败或缺件标 partial 并写 limits。
