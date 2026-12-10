---
name: academic-slide-evidence
description: 将真实论文或科研材料与指定 PPTX 模板或起始演示稿组织成证据可追溯、可编辑并经真实 PDF/PNG 渲染复核的学术汇报；适用于论文汇报、论文加模板改版，以及需保留原生图表的起始 deck 适配。不要用于无来源材料的通用 PPT 美化、海报设计，或只需要提纲而不生成文件的任务。
---

# Academic Slide Evidence

以 Agent 负责科研作者工作、脚本负责确定性排版与审计的分工完成“论文/材料 + 模板或起始 deck → editable PPTX + PDF/PNG + 页级证据 + 讲稿 + 可复核记录”。

## 必须遵守

1. 先读 `/input/case.json`、`/input/task.md` 和运行时声明的 `environment/resources.yaml`。实际文件与原始 `output_contract` 是事实依据；页数、受众、语言、时长、生成/适配、保留对象和不确定性要求不得用默认值覆盖。
2. 读取真实 PDF/研究材料及实际 PPTX，不从文件名、领域标签或预置答案补造内容。正式案例通过 `/input/case.json`、`/input/material.json` 与 `/input/artifacts/slide-workorder.json` 给出材料清单和逐页改版工单；平台未提供正式答案，本目录的合成示例不是正式案例。
3. 不从空白默认 Presentation 仿造模板。每页保留可检查的 `slide → layout → master → theme` 关系，正文写入真实占位符；fallback 必须披露。
4. 每个事实性页面主张、项目符号、图、表和重绘图表关联到所引页、图/表/章节定位与逐字引文。保留原文限定条件、数值、单位和不利结果；不能核验的内容写入不确定性，不静默补全。
5. 最终 PPTX 必须 round-trip 可打开、可编辑并含讲稿/备注；从最终保存文件真实导出 PDF 和逐页 PNG。文本估算、结构检查或示意图均不能替代真实渲染与 Agent 目视复核。
6. 最终 `/app/output/result.json` 保留 `case_id` 和原始 `output_contract` 全部字段，并写明主产物、证据/来源、真实状态、检查、不确定性和修改记录。二进制运行产物留在 `/app/output`，不写入 Skill 目录。

## 执行前加载

完整阅读以下文件，按实际任务选用其中规则：

- `references/runtime-and-failures.md`：依赖、预算、CLI 参数、异常恢复、结果契约。
- `references/authoring-and-evidence.md`：论文主线、行动式标题、讲稿、证据锁、科学复核。
- `references/template-rendering.md`：模板继承、原生对象迁移、字体/图表/溢出、真实渲染。
- `assets/slide_plan.schema.json`：整册页面计划的字段约束。
- `examples/INVOCATION.md`：完整最小调用；`examples/minimal-plan.json` 与 `examples/minimal-result.example.json` 仅为合成接口示例。

## 工作流

### 1. 冻结约束、盘点输入并保存 honest partial

在 `/app/work` 工作，最终产物写入 `/app/output`。不得修改 `/input` 或在 Skill 目录生成缓存。

除 `case.json`、`task.md` 外，正式案例还会提供 `/input/material.json`（研究材料清单与路径）和 `/input/artifacts/slide-workorder.json`（编辑案例的逐页改版工单）。`probe` 会把两者写入 inventory：`material_file_present`、`material_top_level_keys`、`workorder_file_present`、`workorder_operations`。工单里的 operations 是必须完成的编辑指令，不是可选样式建议。

```bash
SKILL=/skills/weekly-skill
python3 "$SKILL/scripts/slideflow.py" probe \
  --input-dir /input --work-dir /app/work --output-dir /app/output
python3 "$SKILL/scripts/slideflow.py" inspect-pptx \
  --pptx ACTUAL_TEMPLATE.pptx --out /app/work/template.json
```

如有起始 deck，也检查其 master/layout/placeholder、notes、原生表格/图表与对象关系。把实际模板、起始 deck、受众、语言、时长、页数和 output contract 记入工作简报。识别：`from_template` 或 `adapt_start_deck`；不要仅由文件名决定，须结合任务指令。

尽早建立部分结果，随后以完整版本替换：

```bash
python3 "$SKILL/scripts/slideflow.py" finalize \
  --case /input/case.json --output-dir /app/output --status partial
```

缺少 `python-pptx` 时停止 PPTX 编译；不得联网静默安装或改用空白 deck。LibreOffice、Poppler、Pillow、PyMuPDF、fontconfig 的可用性以 inventory 为准，缺少某项只使对应步骤 skipped/unavailable，不能写成 pass。

### 2. 提取全文证据并检查必要源页

阅读 `work/sources/` 的真实逐页文本。检查双栏顺序、图号/表号与正文引用、主要数值、方法和限制。某页文本层为空或异常时运行 `slideflow.py ocr-pdf --pdf PAPER.pdf --pages N --out-dir /app/work/ocr`：有文本层则标 `text_layer_present`，无 OCR 引擎则如实标 `ocr_unavailable` 并改用渲染页目视阅读；OCR 成功的文本仍须对照源页图像核对数值。证据记录中声明实际提取方式。

```bash
python3 "$SKILL/scripts/slideflow.py" render-pdf \
  --pdf ACTUAL_PAPER.pdf --pages 1,3-5 --dpi 150 --out-dir /app/work/source-pages
python3 "$SKILL/scripts/slideflow.py" crop-pdf \
  --pdf ACTUAL_PAPER.pdf --page 7 --bbox 0.08,0.12,0.88,0.65 \
  --units normalized --dpi 220 --output /app/work/figures/figure-3.png
```

crop sidecar 记录来源页、bbox、DPI 和哈希。打开源页与 crop，检查面板、坐标轴、图例、误差线、对照及图题；crop 操作本身不证明图号或主张正确。

### 3. 一次写完整册 plan.json，再执行证据锁

按 `assets/slide_plan.schema.json` 写 `/app/work/plan.json`。同时确定每页：role、行动式 title、title_evidence_ids、实际 layout 请求、正文/图表、逐项 evidence_ids、notes、duration_seconds、uncertainty 和 changes。所有内容页标题连读应构成论文论证链，不以“方法/结果/讨论”等泛标签代替主张。

每页证据必须有 `evidence_id/source_file/page/locator/quote`。派生数值写 `allow_derived_numbers` 和可复算的 `derivation`。重绘表格/图表使用原生 table/chart 字段并保留源值；起始 deck 的迁移页填写真实 `source_slide` 和审阅后的 `migration`。

```bash
python3 "$SKILL/scripts/slideflow.py" validate-plan \
  --plan /app/work/plan.json --inventory /app/work/inventory.json \
  --input-dir /input --slide-count EXACT_REQUIRED_COUNT \
  --strict-editorial --out /app/work/plan-validation.json
```

返回码非零时修正具体页码、引文、数值或计划结构后继续。通过只表示机械证据检查通过；Agent 仍须核对引文是否以相同样本、条件和单位支持标题与图表解释。

### 4. 从真实模板编译

从指定模板生成：

```bash
python3 "$SKILL/scripts/deck_compiler.py" \
  --plan /app/work/plan.json --template ACTUAL_TEMPLATE.pptx \
  --mode from_template --output /app/output/presentation.pptx \
  --report /app/work/build.json
```

将起始 deck 适配到目标模板：

```bash
python3 "$SKILL/scripts/deck_compiler.py" \
  --plan /app/work/plan.json --template ACTUAL_TEMPLATE.pptx \
  --start-deck ACTUAL_STARTING_DECK.pptx --mode adapt_start_deck \
  --output /app/output/presentation.pptx --report /app/work/build.json
```

编译失败时保留上一有效 checkpoint。不得通过无限缩字、整页截图化、删除必需证据或伪造原生对象来绕过错误。适配模式的保存后检查会比较原生表格单元格、图表类别/系列、图片和工作簿；失败时根据 build report 的 source_shape/rId 定位修复。

### 4b. 编辑路线：按工单做受保护修改

先把 `/input/artifacts/slide-workorder.json` 机械翻译成守卫 ops，再逐条核对语义：

```bash
python3 "$SKILL/scripts/slideflow.py" translate-workorder \
  --workorder /input/artifacts/slide-workorder.json \
  --output /app/work/edit-ops.json --report /app/work/translate-report.json
python3 "$SKILL/scripts/slideflow.py" edit \
  --deck CURRENT_DECK.pptx --ops /app/work/edit-ops.json \
  --output /app/output/presentation.pptx --report /app/work/edit-report.json \
  --backup-dir /app/work/checkpoints
```

`translate-workorder` 容忍常见字段名（op/type/action、slide/page、old_text/new_text 等），无法识别或缺必填字段的操作列入 blocked 并说明原因，绝不猜测语义；`--strict` 在有 blocked 时非零退出。Agent 必须逐条复核翻译结果与工单原文一致后才执行 edit。

`replace_text` 必须提供 `expected` 原文；在该页找不到或命中多处时非零退出且源 deck 一个字节都不改。`set_notes` 支持 `append`/`replace` 和可选 `expected` 守卫。`delete_slide` 用 `expected_title` 守卫并拒绝删除最后一页；`reorder` 用 `position` 和可选 `expected_title` 守卫，只改顺序不改部件内容；`replace_picture` 按 `shape_name`（可省略表示唯一图片）定位，校验新图与现有框的纵横比（偏差 >2% 拒绝）且媒体格式必须与现有部件后缀一致，原位替换图片数据不改几何。操作按原 deck 的页号解释，同一页不要在同一批 ops 里重复结构操作。保存后命令自动验证：除 `touched_slides` 与删除页外的 `ppt/slides/*` 部件必须与原包逐字节相同，否则非零退出。编辑后重新 `audit` 并同步更新证据、讲稿与 change records；改动页面声称的内容必须仍被源材料支持。适配模板仍走 `adapt_start_deck` 保留原生图表/表格，不能把工单编辑降级为截图替换。

### 5. 真实渲染、逐页审计与一轮定向修复

```bash
python3 "$SKILL/scripts/slideflow.py" audit \
  --deck /app/output/presentation.pptx --plan /app/work/plan.json \
  --template ACTUAL_TEMPLATE.pptx --render-dir /app/output/preview \
  --out /app/output/qa_report.json --min-font-pt ACTUAL_FLOOR
```

检查 QA、contact sheet 和异常页大图；至少覆盖文字最多、图表最多、迁移、标题换行及任何告警页。核对：精确页数、完整性、图号/正文、讲稿、溢出/遮挡、缺字/字体替换、图片比例、表格/图表、页脚页码和跨页一致性。技术检查不认证科学质量。

需要修改时回到 plan，保存上一轮可用 checkpoint，再执行 validate → build → audit。只保留与最终 deck 哈希一致的报告与预览；余量不足时优先修复科学错误、错误图号、缺图、不可读和契约缺失，不扩展新功能。

### 6. 最终化与独立复核

按原始 output contract 的精确字段和嵌套类型写 `/app/work/result-draft.json`，填入真实 sources、changes、uncertainty 和要求的演示/证据字段。导出与最终 deck 绑定的讲稿记录，再运行 finalize：

```bash
python3 "$SKILL/scripts/slideflow.py" export-notes \
  --deck /app/output/presentation.pptx --output /app/output/speaker-notes.md \
  --report /app/work/notes-report.json --require-notes
python3 "$SKILL/scripts/slideflow.py" finalize \
  --case /input/case.json --output-dir /app/output \
  --deck /app/output/presentation.pptx --audit /app/output/qa_report.json \
  --draft /app/work/result-draft.json --status complete
```

`export-notes --require-notes` 在任何一页备注为空时非零退出，防止把无讲稿 deck 当作完成品。

`complete` 请求遇到 PPTX/PDF/PNG 缺失、结构/几何/渲染失败、预览或 deck 哈希失配时会降为 `partial`。JSON Schema 类型不符或必需字段未解决也会标记 partial；修复草稿后重新 finalize，不能删除原始契约字段。公开七字段契约 `case_id/status/editable_source/export_artifact/content_map/compliance_checks/exceptions` 由 finalize 用真实产物默认填充：`editable_source` 为 PPTX 相对路径，`export_artifact` 为 PDF 相对路径，`content_map` 为 evidence_map 的逐页记录，`compliance_checks` 为 QA 报告，完整且无阻塞异常时 `exceptions=[]`；Agent 显式草稿值优先。确认 `/app/output` 至少包含：

- `presentation.pptx`；可打开、可编辑、母版版式真实继承、讲稿存在；
- `preview/presentation.pdf`、逐页 `slide-N.png` 与 `contact-sheet.png`；
- `evidence_map.json`、`qa_report.json`、`delivery_manifest.json`；
- `timing-plan.json`（逐页时长与总时长）与 `change-records.jsonl`（按时间追加的修改记录）；
- `speaker-notes.md`（从最终 deck 实际导出的逐页讲稿）；
- `result.json`；含 case_id、原始契约字段、真实 sources/status/uncertainty/changes/checks。

## 异常处理

分类记录材料缺失、无法判断、软件失败与科学未核验，不把它们合并成“成功但略过”。模板损坏、指定继承不可实现、图片源失效、文本在字号下限仍溢出、迁移工作簿失配、真实渲染失败和契约未解析的处理见 `references/runtime-and-failures.md`。渲染失败最多用独立 LibreOffice profile 重试一次；仍失败则保留 editable partial，不生成假 PDF/PNG。

## 维护与验证

`python3 scripts/selftest.py` 只使用临时合成材料，覆盖正向编译/渲染、伪造数值、错页、溢出、图片拉伸、旧审计、篡改预览、原生图表/表格迁移、类型化 output contract、公开七字段 result 契约、计时与修改记录，以及受保护编辑（文字/备注/删页/重排序/图片替换）的成功与守卫失败路径。测试报告须写明 synthetic scope；不得把通过次数、地方样例或公开他人成绩转述为本作品的正式案例成绩、基础 Agent 增益或比赛分数。
