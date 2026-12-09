---
name: apparatus-route-diagram
description: 科研绘图工作台：把实验装置、工艺步骤、材料流向、技术路线或图表数据解析为可溯源的结构化图稿计划，生成可编辑分层 SVG 与真实 PNG/PDF 预览，并完成溯源核对、机械校验与诚实交付。Use when the task asks to draw, redraw or edit apparatus schematics, process flowcharts, technical-route diagrams or data charts from papers, methods sections, equipment lists, datasets or existing figures, and deliver editable sources plus rendered previews with per-element evidence. Do not use for data analysis, numerical fitting, or decorative illustration that does not need to be traceable to source material.
---

# 装置图与技术路线图工作台（apparatus-route-diagram）

把输入材料变成「正确、可溯源、可编辑、可复跑」的科研图。本 Skill 定义五阶段流水线
（发现 → 读材 → 提取 IR → 渲染导出 → 校验交付），配套脚本与规范见本目录：
`references/diagram-spec.md`（IR 规范）、`references/verification-checklist.md`（语义复核清单）、
`references/failure-playbook.md`（异常处置）、`references/export-spec.md`（导出规范）、
`references/example-walkthrough.md`（示意示例）、`scripts/svgdiagram.py`（渲染器）、
`scripts/check_diagram.py`（机械校验）、`scripts/svg_to_pptx.py`（可选 PPTX）。

## 0. 铁律（违反即为失败）

1. **图面每个元素都要能指回输入材料**（文件+页/行+原文摘录）。材料没有的部件、连接、
   数值一律不画；有把握的推断画了也要标 `uncertain` 并登记。
2. **术语、数量、数值照材料原文**，不换名、不合并、不舍入、不换算错单位。
3. **方向以材料动词为准**（流入/通入/泵至/返回/排出/循环）；绝不画反向或断头箭头。
4. **不编造**：不伪造缺失文件、运行日志、测试成绩；做不到就写 status=partial/failed + limits。
5. **可复跑**：plan.json 是唯一事实源，渲染确定性；交付物含复跑命令。
6. **先存后改**：每完成一个 Phase 就把中间产物与临时 result.json 写到 /app/output。

## 1. 运行合同（Harbor 约定）

- 输入：`/input/case.json`（案例标识、材料路径、输出合同）与 `/input/task.md`（任务要求）。
  材料（PDF/文本/数据）按 case.json 或 task.md 给出的路径读取，可能位于 /input 下。
- 工作目录 `/app/work`（中间产物），最终产物与可编辑图稿放 `/app/output`。
- 必须产出 `/app/output/result.json`：包含 case.json 中 output_contract 的**全部字段**（字段名
  原样保留）与 `case_id`；合同缺失时用 §7 的规范模板。
- 预算：64 次模型请求、900 秒、单次响应 16384 tokens。本流程按 ≤17 次请求设计，留足余量。
- 定位 Skill 目录：环境变量（如 SKILL_DIR/技能加载器提供的路径）优先；否则用
  `find /skills /app -maxdepth 4 -name "svgdiagram.py" 2>/dev/null` 找到本目录，记为 `$SKILL_DIR`。

## 2. 五阶段流程与请求预算（硬约束）

| Phase | 做什么 | 产物 | 预算上限 |
|---|---|---|---|
| P0 发现 | 读 case.json/task.md、盘点材料与合同 | 材料清单、图类判定 | ≤3 请求 |
| P1 读材 | 提取全文文本、渲染目标图页、读数据文件 | /app/work/materials/ 下文本摘要 | ≤6 请求 |
| P2 提取 IR | 产出 plan.json（实体/连接/步骤/数据/来源） | /app/work/plan.json | ≤3 请求 |
| P3 渲染导出 | 跑渲染器与机械校验 | diagram.svg/png/pdf + 报告 | ≤3 请求 |
| P4 语义复核 | 对照清单复核、修复、复渲 | 修订后的 plan + 记录 | ≤4 请求 |
| P5 交付 | 写 result.json、复跑验证、可选 PPTX | /app/output 完整交付 | ≤3 请求 |

- **预算时钟**：每 Phase 开始前检查已用请求数；用完该 Phase 上限立即带着现有产物进入 P5 交付
  （partial 交付也强于超时归零）。总体 22 请求封顶，留出异常余量。
- 每阶段结束立即把产物落盘到 /app/output（即使不完整），预算将尽时按 failure-playbook §7 降级。
- 渲染与校验是脚本工作，不占模型请求；只在解读报错、看图复核、修 plan 时消耗请求。

## 3. P0 发现（1–2 请求）

1. 读 `/input/case.json`：记录 `case_id`、材料清单及其路径、`output_contract` 字段名清单
   （原样抄录）、任务提示（如目标图号 figure03）。
2. 读 `/input/task.md`：明确要画什么（新画/重绘/编辑某图）、交付格式、约束。
3. `ls -la /input` 及材料目录，登记文件名/类型/大小。
4. 判定图类（写进 plan.json meta.kind）：
   - `apparatus`：装置结构/装配/部件与接口（装置清单、装置图任务）；
   - `process`：工艺步骤/操作顺序/材料流向（带编号流程）；
   - `route`：研究阶段/技术路线/里程碑；
   - `chart`：数据图/图表（任务给了数据文件或要求作图）。
   任务同时含装置与路线时：以任务点名的图为主，其余作为辅助图（同套 plan 只渲染一种主图，
   需要多图时生成多个 plan 文件 plan_1.json/plan_2.json，各自渲染校验）。
5. 若 output_contract 存在，逐字段抄入 /app/work/contract_fields.txt。
6. 若任务要求**重绘/编辑已有图**（如「重画图 3」）：该图不是从零发明——
   P1 渲染该页并看图，图面每个可见元素（部件、标注、箭头）全部入 IR 并标
   source.mode=figure 或 caption；修改仅按任务要求进行（改错、补漏、规范化），
   未要求改动的元素保持原样；每一处改动写入 change_record（改了什么、依据哪句）。

## 4. P1 读材（≤6 请求）

- PDF：`pdftotext -layout <file> /app/work/materials/<name>.txt`（全文）。
  **中文丢失检测**：提取文本若几乎无 CJK 字符、或关键段落缺失（只有数字/拉丁字母），
  说明字体子集未被提取，不要继续猜：直接 `pdftoppm -png -r 150 <file> /app/work/materials/`
  渲染页面并**逐页查看图片**读取内容；环境有 OCR 时（`which tesseract`，`-l chi_sim`）先试 OCR。
  图像读取得到的文字与拉丁符号/数字对照 pdftotext 残片交叉核对，冲突处标 uncertain。
- 任务针对某图（如 figure03）：先读图注与图附近段落，再读方法节；图注编号（1: 发酵罐; 2: …）
  与正文部件名必须一一对应入 plan。
- 文本/表格/CSV：直接读；CSV 用 `head` + 记录列名与前 20 行。
- 记录到 `/app/work/materials/README.md`：每个文件的路径、页数/行数、与任务相关的节。
- 关键：**以实际文件内容为准**，不依据文件名或领域标签猜测内容；读不到的页面如实记录。

### 4.1 常见案例形态速查（按形态调整提取重点）

| 形态 | 实体 | 连接 | 特别注意 |
|---|---|---|---|
| 装置图（重绘图 N） | 部件及编号（图注 1:2:3…与正文一一对应） | 管路/流向，动词定方向 | 数量与原文一致；图注编号保留 |
| 生物机理/通路图 | 分子/细胞/组织；激活/抑制/转化 | 箭头=激活、T 形=抑制、虚线=间接 | 生物学术语照抄，不画材料没写的箭头 |
| 工艺/步骤流程 | 步骤节点 + 决策菱形 | 主序/分支/回流 | 编号连续、与正文逐条对照 |
| 技术路线 | 阶段带 + 里程碑 | 阶段间推进箭头 | 里程碑写清数值目标 |
| 数据图 | 系列/坐标轴 | 数据映射 | 用实际数据文件绘图，data_encoding 贴真实数值 |

## 5. P2 提取 IR → plan.json（≤3 请求）

按 `references/diagram-spec.md` 完整 schema 写 `/app/work/plan.json`。最小骨架（照着填，
复杂图加 field）：

```json
{"meta":{"case_id":"…","title":"…","kind":"apparatus|process|route|chart","canvas_mm":[180,130]},
 "provenance":"依据: <文件>:<页/节>",
 "entities":[{"id":"e1","label":"<材料原文术语>","shape":"box","cell":[0,0],
   "source":{"file":"…","page":1,"excerpt":"<原文≤30字>","mode":"text|figure|caption"}}],
 "relations":[{"id":"r1","from":"e1","to":"e2","kind":"pipe|arrow|bidir|dashed|recycle|signal",
   "label":"<流向名>","color":"#1f77b4","source":{"file":"…","excerpt":"…"}}],
 "legend":[{"key":"…","label":"…","color":"#1f77b4","style":"solid|dashed","marker":"arrow"}],
 "uncertainty":[]}
```

要点：

- entities：每个实体 id/label/shape/source；**数量与材料一致**（三个泵=三个实体）；
  数值（温度/流量/规格）写进 `note`。来源锚点 excerpt ≤60 字原文照抄。
- relations：from→to 方向逐条对照材料动词；每条都要 source。材料没说的连接不画。
- steps/phases：编号连续、顺序与正文一致；回流与终止条件可见。
- legend：图上用到的颜色/线型全部有对应条目，名称用材料术语。
- chart：csv 绝对路径 + series 列名 + chart.data_encoding 粘贴真实数值（供与 CSV 核对）。
- uncertainty：所有标 uncertain 的元素在此登记（问题 + 处置）。
- 布局：优先用 grid cell（`cell:[列,行]`）；复杂装置用显式 xy_mm/wh_mm 与 waypoints；
  实体超过 12 个时调大 canvas_mm 或拆两张图并在图题标注 (a)/(b)。
- 写完自查一遍 schema（id 唯一、from/to 存在、source 齐全），再进入 P3。

## 6. P3 渲染导出（1–2 请求）

```bash
cd /app/work
python3 "$SKILL_DIR/scripts/svgdiagram.py" /app/work/plan.json --out-dir /app/output
python3 "$SKILL_DIR/scripts/check_diagram.py" /app/work/plan.json --out-dir /app/output --determinism
```

- 渲染器输出 diagram.svg/png/pdf + render_report.json；校验器输出 check_report.json。
- 有 FAIL（结构性错误：id 重复、端点不存在、kind 非法、文件缺失、越界、非确定性）：
  读报告定位并修 plan.json 重跑；**同一条 FAIL 修两轮仍失败 → 不再修，标记为已知限制进 P5**。
- WARN（缺来源锚点、图例缺色、uncertain 未登记等）：**优先补全**（这些是评分关键），
  但时间不够时不阻塞交付——逐条写明原因即可。
- 查看 diagram.png 确认中文无方框、无重叠、无越界（无法看图时以 render_report 字体项判断）。
- 可选（尽力而为，失败不阻塞）：`python3 "$SKILL_DIR/scripts/svg_to_pptx.py" /app/work/plan.json --out-dir /app/output`。
- 把渲染命令与版本写进 /app/work/reproduce.sh，并复制 plan.json 到 /app/output/。

## 7. P4 语义复核（2–4 请求）

对照 `references/verification-checklist.md` A–F 逐条核对（对照材料原文，不是凭记忆）：

1. 逐实体核对名称/数量/数值与材料一致；
2. 逐连接核对方向与材料动词一致；无断头、无凭空连接；
3. 步骤编号与正文顺序一致；图例与图面一致；
4. 数据图逐值对照源数据。
发现偏差：改 plan.json → 重跑 P3 → 复检（最多 2 轮）；无法确认的标 uncertain 并登记，
**不得猜过**。复核结论（每项：通过/修正/不确定 + 依据）记录到 /app/work/verification_notes.md。

## 8. P5 交付 result.json（1–2 请求）

写 `/app/output/result.json`。结构：

```json
{
  "case_id": "<来自 case.json>",
  "status": "success|partial|failed",
  "task_summary": "<任务与完成情况一句话>",
  "diagram_kind": "<apparatus|process|route|chart>",
  "artifacts": [{"path":"diagram.svg","role":"editable_layered_source","sha256":"...","bytes":0},
                {"path":"diagram.png","role":"raster_preview","dpi":200,"sha256":"...","bytes":0},
                {"path":"diagram.pdf","role":"vector_preview","sha256":"...","bytes":0},
                {"path":"plan.json","role":"structured_IR","sha256":"...","bytes":0}],
  "sources": [{"element":"<id>","file":"...","page":3,"excerpt":"<原文≤60字>","mode":"text|figure|caption|data"}],
  "verification": {"mechanical":"<check_report.json 的 verdict 与 counts>",
                   "judged":[{"item":"实体名称","result":"通过|修正|不确定","basis":"<依据>"}],
                   "export_checks":{"fonts":"<render_report.json fonts.primary>","dpi":200,"svg_editable":true}},
  "uncertainty": [{"element":"...","issue":"...","disposition":"..."}],
  "change_record": [{"at":"<UTC时间>","what":"...","why":"..."}],
  "limits": "<材料缺失/无法判断/运行失败的如实说明; 无则 null>",
  "reproduce": "cd /app/work && bash reproduce.sh"
}
```

规则：case.json 的 output_contract 字段必须**全部**出现（字段名原样），与本模板合并；
缺失的信息写 null 并在 limits 说明，不得删键。sha256 用 `sha256sum` 实际计算。
`sources` 列**关键元素**（≥8 个，覆盖主要部件与连接）即可；完整逐元素锚点已在
plan.json 各元素的 source 字段中，注明「完整来源见 plan.json」以免重复转录。
excerpt 不超 60 字；result.json 整体 < 200KB。
若渲染失败：status=partial/failed，artifacts 只列真实存在的文件，limits 写失败原因
（见 failure-playbook）。最后 `python3 -c "import json;json.load(open('/app/output/result.json'))"`
验证 JSON 合法。

## 9. 异常处理（详见 references/failure-playbook.md）

- 材料/参数缺失 → 不画或标 uncertain，登记 limits；不编造。
- 描述歧义/冲突 → 以正文方法节为准，两处原文入 source，裁决入 uncertainty。
- 字体缺失/中文方框 → 按 render_report 尝试 `--font` 逐个候选；仍失败交付 SVG 并记录。
- 导出失败 → 保留 SVG+plan+脚本，partial + 原因。
- 预算耗尽 → 优先 plan.json + diagram.svg + 最小 result.json。
- 输入无法解析 → failed + 原因，不编造。

## 10. 交付前自查（30 秒）

- [ ] result.json 含 case_id 与全部 output_contract 字段，JSON 合法；
- [ ] check_report.json verdict=PASS（WARN 有解释）；
- [ ] diagram.svg 可解析且含 entities/connections/legend 图层；
- [ ] diagram.png/pdf 与 SVG 同一 plan 渲染，中文无方框；
- [ ] 每个实体/关系都有 source 锚点；uncertain 全部登记；
- [ ] reproduce.sh 可复跑；示例/推断内容已明确标注；
- [ ] 无任何编造的数据、文件、日志或成绩。
