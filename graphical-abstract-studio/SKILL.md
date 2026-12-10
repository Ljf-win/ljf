---
name: graphical-abstract-studio
description: 将论文、实验记录、原始图表或已有 SVG 组织为可复核的单页科研图形摘要与可编辑学术 PPT，交付分层 SVG、真实 PNG/PDF 预览、逐元素来源映射和讲稿备注。Use when asked to create, redraw, or source-preserving edit a graphical abstract, biological mechanism figure, research workflow, or source-data chart while retaining editable sources and evidence. Do not use for manuscript writing, statistical analysis, experimental design, or decorative images that need no scientific provenance.
---

# Graphical Abstract Studio

把实际科研材料转换为“研究问题—方法—核心结果—结论”的单页图稿。核心不是自动生成一张看似完整的图，而是保证：科学内容可逐项回溯、相同计划可确定性重跑、源文件可继续编辑、预览来自真实渲染、无法确认的部分明确降级。

配套规范：`references/plan-schema.md`、`references/export-and-pptx.md`、`references/failure-playbook.md`、`references/minimal-example.md`。

## 1. 不可违反的规则

1. **实际文件优先。** 读取 `/input/case.json`、`/input/task.md` 和材料本体；文件名、领域标签、案例标题不能替代内容。原论文、原图和原始数据是事实依据。
2. **每个科学图元有证据。** 实体、关系、数值、单位、图例、比例尺、结论都指向真实文件和页/节/图/记录。材料没有的实体或数值不画；不把相关关系画成因果，不反转箭头，不虚构显著性。
3. **图表只用真实数据。** CSV 逐行逐列核对；不从坐标轴目测补造精确数据，不为美观插值或删去不利结果。
4. **编辑不等于重画。** 有 SVG 源且任务要求保留编辑时，只执行声明的 ID 操作并核验未改子树。只有 PDF/位图时按重绘交付，不声称来源保持。
5. **同源交付。** 新建图的 SVG、PNG、PDF、PPTX 来自同一 `plan.json`。PNG/PDF 必须由真实转换产生，PPT 预览必须由办公软件实际打开 PPTX 后导出。
6. **诚实状态。** 不编造软件可用性、字体嵌入、人工确认、测试成绩或运行日志。材料缺失、无法判断、运行失败分别记录；部分结果写明限制。
7. **先保存再完善。** 中间产物在 `/app/work`，最终产物在 `/app/output`。有可渲染计划即保存 SVG 和临时 result.json，再迭代，避免预算耗尽只剩文字说明。

## 2. 运行合同与环境

- 评测时 Skill 位于 `/skills/weekly-skill`；若路径不同，定位实际 `scripts/run_all.py` 所在根目录并设为 `SKILL_DIR`。
- 输入：`/input/case.json`、`/input/task.md` 及其中声明的 PDF、文本、CSV、SVG 等。若提供 `environment/resources.yaml`，读取实际工具清单。
- 输出：`/app/output/result.json` 必须含 `case_id` 和原 `output_contract` 的**全部字段**；字段名不改写。无法映射的字段保留 null 并降为 `partial`。
- 预算：64 次模型请求、900 秒、单次响应 16384 tokens。常规流程约 9–14 次模型请求（P3 一键构建合并渲染/导出/预览/校验/交付）；LibreOffice 不重复无效重启。
- Python 3 标准库即可生成 SVG、PPTX 和备注。真实导出依赖检测到的 CairoSVG/rsvg-convert/Inkscape/LibreOffice/pdftoppm/ImageMagick；以 `render_report.json` 实测为准，不联网安装作为前提。

定位命令：

```bash
mkdir -p /app/work /app/output
for root in /skills/weekly-skill /skills/* /app/submission; do
  if [ -f "$root/scripts/run_all.py" ]; then SKILL_DIR="$root"; break; fi
done
test -n "$SKILL_DIR" || { echo "Skill scripts not found"; exit 2; }
```

## 3. 阶段流程

| 阶段 | 工作 | 必须落盘 |
|---|---|---|
| P0 合同与材料发现 | 读 case/task，抄录合同字段，盘点文件和可用工具 | 材料清单、合同字段清单 |
| P1 科学阅读 | PDF 分页提取、目标页真实渲染、读图注/正文/数据 | 关键页、数据定位、操作类型判断 |
| P2 证据计划 | 提取四要素、实体关系、数据编码和不确定性 | `/app/work/plan.json` |
| P3 一键构建 | `run_all.py`：自动布局→SVG/PNG/PDF→deck PPTX/notes→真实预览→校验→result | 全部真实产物与三份报告 |
| P4 双重复核 | 机械校验 + 对照原材料语义复核 + 查看真实预览 | check_report、修改记录 |
| P5 合同交付 | 核对 result.json 合同字段、哈希、来源、状态、版本、限制和复跑命令 | `/app/output/result.json` |

### P0：发现（1 次请求）

先运行自动盘点，禁止把示例中的 `actual.pdf` 当作真实文件名：

```bash
python3 "$SKILL_DIR/scripts/discover.py" \
  --case /input/case.json --task /input/task.md --input-dir /input \
  --out-dir /app/work/discovery
```

读取 `/app/work/discovery/inventory.json`：其中含真实 `case_id`、合同字段、文件大小与
SHA256、PDF 全文提取路径、任务指定图号所在页及真实页图、CSV 列名/行数、SVG ID。
工具缺失或提取失败会如实写入状态。

1. 解析 `case.json`，记录真实 `case_id`、材料路径、`output_contract` 原字段名。合同缺失时明确记录，不自行发明必需字段。
2. 阅读 `task.md`，判定：
   - `create`：从论文/记录新建单页摘要；
   - `redraw`：依据指定原图重绘，保留原图可见科学内容；
   - `source_edit`：按任务修改已有 SVG 的指定元素；
   - 是否同时要求数据图表、PPT、特定尺寸/格式/文件名。
3. 列出实际文件、大小、类型。存在多个材料时按任务指定优先级，不根据“biological”“figure03”等标签补造内容。
4. 立即确定输出 basename；任务未指定时用 `graphical_abstract`。

### P1：阅读与定位（2–4 次请求）

优先读取 `discovery/inventory.json` 已定位的真实文本和页图。需要补页时，把下列命令中的
路径和 N 换成实际值，不能照抄占位符：

```bash
pdftotext -f N -l N -layout /input/真实文件.pdf /app/work/page-N.txt
pdftoppm -f N -l N -png -r 160 -singlefile /input/真实文件.pdf /app/work/page-N
```

- 指定 `figure03` 或类似目标时，先定位图注与图页，再读该图对应的 Results/Methods。查看真实页面图，记录每个可见实体、区室、箭头、抑制符号、分组色和数值标签。
- 生物机制以原始论文图和正文为主：细胞膜/区室只按证据绘制，激活、抑制、结合、转运不可混用；图注中的条件与限定不能因压缩而丢失。
- **quote 必须逐字复制**自 `pdftotext` 输出或数据文件实际文本，不凭记忆改写。校验器会把实体/关系/narrative 的 quote 回查被引用文件，逐字对不上会直接 FAIL（允许忽略空格与标点差异）。仅能从原图看到的图元或箭头不写虚构 quote，改用 `mode=figure`、真实 `figure`、`page` 和 `observation`（所见元素的客观描述）。
- 无法读图或 OCR 不可靠时，只使用可确认文字证据并登记视觉限制；不得猜测原图细节。
- CSV/TSV 读取真实列名、单位、全部目标行，计算文件 SHA256。正文数值与数据文件冲突时按任务指定事实源处理并记录冲突。
- 编辑任务解析真实 SVG XML，确认目标 ID、文本节点和待改属性，不先重建整张图。

### P1.5：facts.md（1 次请求，证据先行）

把全部提取结果写入 `/app/work/facts.md`，模板见 `assets/facts_template.md`：问题一句话、
方法主线（≤6 步）、结果数值表（每个数值带单位/条件/页/原文摘录）、结论与条件、
实体表（≤12 个）、关系表（≤14 条，逐条写原文方向动词）、图表列与图例、不确定性、
任务视觉约束。**plan.json 只允许使用 facts.md 中出现过的内容**；这样重复运行时结构
一致，修改时只需改动一处。无法确认的项在 facts.md 直接写 UNKNOWN，不进图面。

### P2：编写 plan.json（1–2 次请求）

严格按 `references/plan-schema.md` 写入，内容只取自 facts.md。几何规则按操作类型区分：

- `create`：可省略 `rect`/`waypoints`，由 `layout.py` 确定性补齐；结果面板自动加宽，
  面板底部显示四要素正文，图表与实体分区，连线避开中间实体。
- `redraw`：**必须依据真实页图写显式 `rect` 和必要的 `waypoints`**，保留原图可见
  拓扑、相对位置、层级与阅读方向；不得用四等分自动布局替代原机制结构。四要素是
  辅助摘要，不得覆盖原图的科学空间关系。坐标只需忠实表达相对布局，不从图上目测
  补造精确数值。
- `source_edit`：不重排原图，只写编辑操作及必要的证据计划。

图面预算：实体 ≤12、关系 ≤14、文本摘录 ≤60 字、图表系列 ≤4；超出预算的先删非主线
内容，不靠缩小字号。一次写完整 plan.json，避免分多次响应拼接导致 JSON 截断。

- `narrative` 四要素各自有来源；结论保留研究条件、对象和适用范围。布局器会自动把四要素正文写入对应面板（`narrative-*` 文本），不要再添加重复文本。
- `panels` 默认按 question→method→results→conclusion 排列。结果区放最强证据，方法区只保留理解主线所需步骤。
- `entities`/`relations` 名称照材料术语；一个实体一个稳定 ID；关系逐条核对方向。
  生物机制图：膜/区室按证据用 `cell` 形状与膜内实体表达，激活=箭头、抑制=抑制符号、
  结合=无箭头连线；分子层级（受体/激酶/转录因子）名称照原文。可参照
  `examples/mechanism_plan.json` 的合成样式（示例，非正式答案）。
- `charts` 给出真实 CSV 路径、`x_column` 与各系列 `column`；数值由布局器从 CSV 逐单元格读入
  （也可显式给出，但与 CSV 不符会被拒绝）。视觉通道、图例和单位一一对应。
- `texts` 中的结论、图注、比例尺、样本量、统计标记只写材料明确支持的内容。
- 所有不确定项进入 `uncertainty`。不能用“不确定”掩盖本应省略的无依据内容。

布局由脚本按 1600×900 px、240×135 mm 默认画布完成：四面板横排，实体在面板内自上而下排布，
关系自动路由为最近边界正交连线。任务指定其他尺寸时把尺寸写入 `meta.canvas_px/canvas_mm`。
颜色采用色觉友好色板，并辅以文字/线型；不要为填满画布添加无证据图标。

### P3：一键构建（1 次请求）

新建/重绘：

```bash
python3 "$SKILL_DIR/scripts/run_all.py" /app/work/plan.json \
  --out-dir /app/output --case /input/case.json --mode deck --dpi 300 \
  --change-log /app/work/change_log.jsonl
```

一次完成：确定性布局（含 CSV 取值）→ 分层 SVG → 真实 PNG/PDF → deck PPTX（总览页 +
每面板一页 + 每图表一页，备注含逐元素证据）→ LibreOffice/pdftoppm 真实预览 →
机械校验（含确定性重渲染）→ `result.json`。内部步骤命令见 `references/export-and-pptx.md`。

先出早期版本可用：

```bash
python3 "$SKILL_DIR/scripts/layout.py" /app/work/plan.json --out /app/output/plan.json
python3 "$SKILL_DIR/scripts/render.py" /app/output/plan.json --out-dir /app/output --only svg
```

出现 overflow 时缩短文字、扩大区域或减少非关键元素后重跑，不用缩小到不可读字号解决。

来源保持编辑：

```bash
python3 "$SKILL_DIR/scripts/run_all.py" /app/work/plan.json \
  --out-dir /app/output --case /input/case.json --basename graphical_abstract --dpi 300 \
  --edit-source /input/original.svg --edit-operations /app/work/edit_operations.json \
  --change-log /app/work/change_log.jsonl
```

此路径不运行 `layout.py`/`render.py`，不改动原计划或重画 SVG；依次完成来源保持编辑、
真实 PNG/PDF、未定向 ID 哈希校验和 `result.json`。操作规范见导出文档。计划若只覆盖
局部编辑，不生成看似完整的 PPT；在 limits 说明。

### P4：机械与语义复核（2–4 次请求）

新建、重绘和来源保持编辑的机械校验均已在 P3 内完成；本阶段先读
`check_report.json`。非 PASS 时按具体失败项修 `plan.json` 或 `edit_operations.json`
后重跑同一 P3 命令（最多两轮集中修复，未解决项降级而非隐藏）。编辑模式的通过依据
是真实 `source_edit_report.json` 的未定向 ID 哈希，不用新建图的 `--determinism` 替代。

机械检查 PASS 后，再对照 facts.md 与材料逐项复核（不是凭记忆）：

1. 四要素是否忠实且结果区为主证据，结论是否越过研究条件。
2. 每个实体名称、层级、空间位置、数量是否一致；每条关系方向与符号是否有依据。
3. 每组数值是否来自指定行列，颜色/长度/位置编码、图例、单位是否一致；条件、误差线和样本量未提供时不补。
4. 查看主图 PNG 与 PPT 预览：无遮挡、无截断、无中文方框、无断头箭头、阅读顺序明确。PPT 中各图元可选中编辑，备注能定位到实际页/节/记录。
5. 所有变更写入 `/app/work/change_log.jsonl`，每项含实际时间、修改内容、原因和来源。修改计划后同时重跑相关导出与校验，最多两轮集中修复；未解决项降级而非隐藏。

### P5：核对 result.json（1 次请求）

P3 的 `run_all.py` 已调用 `finalize.py` 生成 `/app/output/result.json`：真实文件
SHA256、来源映射、验证、版本、不确定性和变更记录均已汇总；缺合同字段或校验未
PASS 时自动降级。本阶段重新解析 result.json，逐项核对 `case_id`、`status`、合同
字段、哈希与 limits 与实际文件一致。合同中有通用字段以外的名称时，在 P2 记录的
真实值基础上用 `--field '原字段名={"path":"实际文件"}'` 重跑 finalize；不填占位答案。
手动修改 result.json 后必须重新解析 JSON 并更新受影响哈希。

成功交付至少包括：可编辑 SVG、真实 PNG/PDF、plan.json、deck PPTX 与来源/备注、
slides.pdf/png 真实预览、render/check 报告和 result.json。PPTX 失败但主图完整时
`partial`，不得把主图预览称作 PPT 预览。

## 4. 输出语义

- `success`：合同字段齐全，所需实物存在，机械检查 PASS，科学复核无未解决冲突。
- `partial`：有可用的真实图稿，但导出、证据、预览或合同字段存在明确缺口；`limits` 列出缺口。
- `failed`：输入无法解析、无法确认任务或没有有效主结果；只列真实保存的诊断和部分文件。
- `human_confirmation` 未实际发生时始终为 `not_performed`。示意示例、合成数据和真实案例结果严格分开。

## 5. 异常与最小示例

异常矩阵、重试边界和最小保存顺序见 `references/failure-playbook.md`。完整可运行接口见
`references/minimal-example.md`；生物机制样式见 `examples/mechanism_plan.json`。其中全部
科学内容和数值均明确标为合成示例，不是正式案例答案。

提交前最后检查：

- [ ] result.json 含真实 case_id 与全部原合同字段，JSON 可解析，状态和限制一致。
- [ ] SVG 文字与图元可编辑，PNG/PDF 同源真实导出；PPTX 为原生形状且有真实预览或明确缺失说明。
- [ ] 每个关键元素可回到实际材料；CSV 逐行列验证；没有编造的数值、引文、日志、软件状态或成绩。
- [ ] check_report 为 PASS；警告和不确定性有具体处置；重复渲染 SVG 哈希一致（新建/重绘）。
- [ ] 复跑命令使用 `/skills/weekly-skill` 与实际输出路径，不依赖作者私人文件或手工步骤。
