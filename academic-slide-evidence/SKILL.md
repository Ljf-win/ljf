---
name: academic-slide-evidence
description: 将真实论文或科研材料与指定 PPTX 模板或起始演示稿组织成证据可追溯、可编辑并经真实 PDF/PNG 渲染复核的学术汇报；适用于论文汇报、论文加模板改版，以及需保留原生图表的起始 deck 适配。不要用于无来源材料的通用 PPT 美化、海报设计，或只需要提纲而不生成文件的任务。
---

# Academic Slide Evidence

以 Agent 负责科研作者工作、脚本负责确定性排版与审计的分工完成“论文/材料 + 模板或起始 deck → editable PPTX + PDF/PNG + 页级证据 + 讲稿 + 可复核记录”。

## 必须遵守

1. 先读 `/input/case.json`、`/input/task.md` 和运行时声明的 `environment/resources.yaml`。实际文件与原始 `output_contract` 是事实依据；页数、受众、语言、时长、生成/适配、保留对象和不确定性要求不得用默认值覆盖。
2. 读取真实 PDF/研究材料及实际 PPTX，不从文件名、领域标签或预置答案补造内容。平台未提供正式答案；本目录的合成示例不是正式案例。
3. 不从空白默认 Presentation 仿造模板。每页保留可检查的 `slide → layout → master → theme` 关系，正文写入真实占位符；fallback 必须披露。
4. 每个事实性页面主张、项目符号、图、表和重绘图表关联到所引页、图/表/章节定位与逐字引文。保留原文限定条件、数值、单位和不利结果；不能核验的内容写入不确定性，不静默补全。
5. 最终 PPTX 必须 round-trip 可打开、可编辑并含讲稿/备注；从最终保存文件真实导出 PDF 和逐页 PNG。文本估算、结构检查或示意图均不能替代真实渲染与 Agent 目视复核。
6. 最终 `/app/output/result.json` 保留 `case_id` 和原始 `output_contract` 全部字段，并写明主产物、证据/来源、真实状态、检查、不确定性和修改记录。二进制运行产物留在 `/app/output`，不写入 Skill 目录。

## 执行前加载

完整阅读以下文件，按实际任务选用其中规则：

- `references/runtime-and-failures.md`：依赖、预算、CLI 参数、异常恢复、结果契约。
- `references/authoring-and-evidence.md`：论文主线、行动式标题、讲稿、证据锁、科学复核。
- `references/template-rendering.md`：模板继承、原生对象迁移、字体/图表/溢出、真实渲染。
- `references/verification-and-benchmark.md`：评分细则与产物对应、合成基准协议与复跑协议。
- `assets/slide_plan.schema.json`：整册页面计划的字段约束。
- `examples/INVOCATION.md`：完整最小调用；`examples/minimal-plan.json` 与 `examples/minimal-result.example.json` 仅为合成接口示例。

## 工作流

### 1. 冻结约束、盘点输入并保存 honest partial

在 `/app/work` 工作，最终产物写入 `/app/output`。不得修改 `/input` 或在 Skill 目录生成缓存。

先在任何慢提取之前建立部分结果，随后以完整版本替换；即使 probe 或渲染耗尽预算，也已有诚实交付记录。

```bash
SKILL=/skills/weekly-skill
python3 "$SKILL/scripts/slideflow.py" finalize \
  --case /input/case.json --output-dir /app/output --status partial
python3 "$SKILL/scripts/slideflow.py" probe \
  --input-dir /input --work-dir /app/work --output-dir /app/output --max-probe-seconds 90
python3 "$SKILL/scripts/slideflow.py" inspect-pptx \
  --pptx ACTUAL_TEMPLATE.pptx --out /app/work/template.json
```

如有起始 deck，也检查其 master/layout/placeholder、notes、原生表格/图表与对象关系。把实际模板、起始 deck、受众、语言、时长、页数和 output contract 记入工作简报。识别：`from_template` 或 `adapt_start_deck`；不要仅由文件名决定，须结合任务指令。

`deck_compiler.py --backend auto` 优先使用已验证的 `python-pptx` 后端；缺少该依赖时调用同目录的 `oxml_deck.py`，使用 Python 标准库直接处理真实模板 ZIP/OPC/OOXML。不得联网静默安装依赖或改用空白 deck。`inspect-pptx`、`audit` 也能在无 `python-pptx` 时读取最终包的母版、版式、占位符、文本、备注、关系和原生对象。构建报告记录实际 backend、plan/PPTX 哈希和不支持项。

标准库后端保留实际 master/layout/theme 及其资源，支持真实占位符、PNG/JPEG 图片、原生表格、图注、讲稿备注，以及现有图片、图表、表格、组合与相关 OPC 部件的迁移和工作簿复制。它**不创建新的原生 chart**，图片 `fit` 只支持 `contain`。若计划确实需要新原生图表，应在编译前依据 inventory 调整证据呈现方式或如实标记不支持，直到有合适的可用后端；不能把缺失图表替成截图后声称已重建。未知 OLE/媒体类型、动画、切换、宏和 PowerPoint 应用级修复不因 ZIP 可打开就视为已验证；如任务必需，按异常处理。

真实成品渲染始终优先使用 LibreOffice/PDF 工具链。无 Pillow 时，`audit` 从同一份真实 PDF 再次生成缩略图，以标准库合成带页码联系表，不能把计划文字或示意画面伪装成预览。Pillow、PyMuPDF、fontconfig、jsonschema 的可用性以 inventory 为准，缺少某项只使对应检查 skipped/unavailable，不能写成 pass；这些限制不豁免逐页真实 PNG 审核。

### 2. 提取全文证据并检查必要源页

阅读 `work/sources/` 的真实逐页文本。检查双栏顺序、图号/表号与正文引用、主要数值、方法和限制。扫描页或文本层异常时，只使用实际 OCR/PDF 工具产生的输出，并对照源页图像；在证据记录中声明 `text_extraction`。

```bash
python3 "$SKILL/scripts/slideflow.py" render-pdf \
  --pdf ACTUAL_PAPER.pdf --pages 1,3-5 --dpi 150 --out-dir /app/work/source-pages
python3 "$SKILL/scripts/slideflow.py" crop-pdf \
  --pdf ACTUAL_PAPER.pdf --page 7 --bbox 0.08,0.12,0.88,0.65 \
  --units normalized --dpi 220 --output /app/work/figures/figure-3.png
```

crop sidecar 记录来源页、bbox、DPI 和哈希。打开源页与 crop，检查面板、坐标轴、图例、误差线、对照及图题；crop 操作本身不证明图号或主张正确。

### 3. 一次写完整册 plan.json，再执行证据锁

写 `/app/work/fact-base.md`，逐条记录待用于页面的事实、支持它的 `page/locator/quote`、样本/条件/单位、相应图表或段落，以及允许的论断强度和限制。区分论文结果、所引前人工作、作者解释与 Agent 推断，并写明实际研究问题。接着写 `/app/work/argument-chain.md`：封面研究对象、待解释问题、回答问题的设计、关键结果、作者边界与结论之间的先后依赖。核对各内容页标题连读即可复述该链，再进入版式；不得用文件名、领域标签或模板装饰倒推科研主张。

按 `assets/slide_plan.schema.json` 一次写完整册 `/app/work/plan.json`。同时确定每页：role、行动式 title、title_evidence_ids、实际 layout 请求、正文/图表、逐项 evidence_ids、notes、duration_seconds、uncertainty 和 changes。每个主要结果页指定一项承担核心证据的真实图、表或原生对象，正文解释它与本页结论的关系；没有相应证据对象时，不以整页概括或装饰替代原文结果。辅助图不得与核心图等权挤占主要证据区域。

每页证据必须有 `evidence_id/source_file/page/locator/quote`。派生数值写 `allow_derived_numbers` 和可复算的 `derivation`。重绘表格/图表使用原生 table/chart 字段并保留源值；起始 deck 的迁移页填写真实 `source_slide` 和审阅后的 `migration`。以 `source_shape` 引用源图/表/图时，该 ID 或名称必须存在且确实迁移，不能只写入声明而省略对象。数值锁也覆盖标题、讲稿、字幕、占位符文本、表头、类别与科学计数法；编辑性页码/步骤计数若被误判，应改写说明，而不是把事实性数值标为免检。

原生 chart 支持 column、bar、line、area、pie 和真正的 XY scatter。scatter 每个系列必须提供独立、等长且有限的数值 `x_values` 和 `values`，禁止用文本类别轴伪造 X 坐标；X/Y 和轴题数值均参与证据锁。保留原图仍适用于复杂标记、误差线或原文明确不可重建的对象。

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

编译失败时保留上一有效 checkpoint。不得通过无限缩字、整页截图化、删除必需证据或伪造原生对象来绕过错误。适配模式的保存后检查会比较原生表格单元格、图表类别/系列、图片和工作簿；失败时根据 build report 的 source_shape/rId 定位修复。跨包迁移递归克隆并唯一命名相关 OPC 部件，防止模板 layout 的 `image1.png/chart1.xml` 与源资源同名时互相覆盖；重复 partname 或 ZIP 条目仍应阻止交付。

正文与默认图/表共享同一容器时，显式坐标和已声明占位符优先，其余对象按网格分区。普通图片/表格/图表的 `caption` 优先写入真实 `caption_placeholder`，否则在对象区域内预留独立文本框，不可只存入备注或 evidence_map；容量不足时显式失败。原生 `source_shape` 迁移保持原相对位置，另有图注需求时按真实占位符或审阅后排版安排。该机制不替代科学性布局判断；layout/master 上的对象、讲稿内容与实际导出仍须逐页查看。

### 5. 真实渲染、逐页审计与一轮定向修复

```bash
python3 "$SKILL/scripts/slideflow.py" audit \
  --deck /app/output/presentation.pptx --plan /app/work/plan.json \
  --template ACTUAL_TEMPLATE.pptx --build-report /app/work/build.json \
  --render-dir /app/output/preview \
  --out /app/output/qa_report.json --min-font-pt ACTUAL_FLOOR
```

`audit` 核对 build report 与实际 plan/PPTX 哈希，并绑定编译器的保存后迁移记录。适配任务必须显式传入该报告；报告缺失、引用旧 PPTX 或 source_shape 与实际迁移不一致时结构检查失败。这能证明本次计划—编译—审计对应，不能替代重新读取源论文与实际渲染。

完成整册首个真实渲染后，先看封面、信息最密页、核心结果页、迁移页和任何告警页，再决策一轮定向修复；最后复核每一页。核对：精确页数、主证据对象是否来自正确论文/图表、图号/正文、讲稿、溢出/遮挡、缺字/字体替换、图片比例、表格/图表、页脚页码和跨页一致性。技术检查不认证科学质量，layout/master 上的几何对象也不能仅靠页内形状扫描排除遮挡。

完成逐页复核后写 `/app/work/review-record.json`，并从 QA 复制确切 deck 哈希。`pages` 必须覆盖每页，每页 note 写实际核对的证据、源页和渲染对象，不得复制同一句空泛结论。

```json
{
  "deck_sha256": "COPY_EXACT_DECK_SHA256_FROM_QA",
  "reviewer": "ACTUAL_REVIEWING_AGENT",
  "reviewed_at": "ACTUAL_ISO8601_TIME",
  "scientific_review": {"status": "reviewed"},
  "visual_review": {"status": "reviewed"},
  "pages": [
    {"slide": 1, "scientific_status": "not_applicable",
     "visual_status": "reviewed", "note": "ACTUAL_SOURCE_AND_RENDER_REVIEW_NOTE"}
  ]
}
```

内容页的 `scientific_status` 应为 `reviewed`；仅无事实主张的封面/节页可用 `not_applicable`，但仍须检查 visual。对已查看并可解释的 blank-page、title-extraction 或 overlap finding，在 record 中加入 `resolved_findings`：`kind/slide/reason`；未解决项不可用笼统声明覆盖。随后绑定该记录重跑最终 audit：

```bash
python3 "$SKILL/scripts/slideflow.py" audit \
  --deck /app/output/presentation.pptx --plan /app/work/plan.json \
  --template ACTUAL_TEMPLATE.pptx --build-report /app/work/build.json \
  --render-dir /app/output/preview \
  --out /app/output/qa_report.json --min-font-pt ACTUAL_FLOOR \
  --review-record /app/work/review-record.json --max-render-seconds 420
```

需要修改时回到 plan，保存上一轮可用 checkpoint，再执行 validate → build → audit → review。deck 改变后必须重写 review 的哈希并看新渲染；只保留与最终 deck 哈希一致的报告与预览。余量不足时优先修复科学错误、错误图号、缺图、不可读和契约缺失，不扩展新功能。

### 6. 最终化与独立复核

按原始 output contract 的精确字段和嵌套类型写 `/app/work/result-draft.json`，填入真实 sources、changes、uncertainty 和要求的演示/证据字段。再运行：

```bash
python3 "$SKILL/scripts/slideflow.py" finalize \
  --case /input/case.json --output-dir /app/output \
  --deck /app/output/presentation.pptx --audit /app/output/qa_report.json \
  --draft /app/work/result-draft.json --status complete
```

`complete` 请求遇到 PPTX/PDF/PNG 缺失或页数不符、结构/渲染失败、未解决几何错误、PPTX/PDF/PNG 哈希失配、缺少逐页 review record 时会降为 `partial`；不会从其他目录补旧预览，也不允许草稿覆盖实际状态。JSON Schema 类型不符或必需字段未解决同样标记 partial，未知必填数值/布尔/数组不补造成 `0/false/[]`。修复后重新 finalize，不能删除原始契约字段。确认 `/app/output` 至少包含：

- `presentation.pptx`；可打开、可编辑、母版版式真实继承、讲稿存在；
- `preview/presentation.pdf`、逐页 `slide-N.png` 与 `contact-sheet.png`；`evidence_map.json`、`qa_report.json`（含 `coverage_evidence` 六要素覆盖记录）、`delivery_manifest.json`、`reproducibility.json`（deck/PDF/PNG/报告哈希与规范命令）；
- `result.json`；含 case_id、原始契约字段、真实 sources/status/uncertainty/changes/checks。

## 异常处理

分类记录材料缺失、无法判断、软件失败与科学未核验，不把它们合并成“成功但略过”。模板损坏、指定继承不可实现、图片源失效、文本在字号下限仍溢出、迁移工作簿失配、真实渲染失败和契约未解析的处理见 `references/runtime-and-failures.md`。渲染失败最多用独立 LibreOffice profile 重试一次；仍失败则保留 editable partial，不生成假 PDF/PNG。

## 维护与验证

`python3 scripts/selftest.py` 只使用临时合成材料，覆盖真实继承/渲染、伪造数值与错页、CJK/fallback 与字号下限、共享容器分区、图片/表格/图表图注导出、真正的原生 XY 与工作簿、跨包媒体/图表/工作簿冲突、source_shape 验证、sections/custom shows 清理、PDF/PNG/旧审计、原生迁移、契约状态、逐页复核门控与复现清单。夹具准备依赖在实际开发环境中单独准备；正式固定案例不读这些夹具。

`python3 -S -I scripts/stdlib_selftest.py --input-dir PREPARED/input --work-dir PREPARED/work --output-dir PREPARED/output --report PREPARED/report.json` 隔离 `python-pptx`、Pillow、jsonschema 等第三方包，检查真实模板继承、标准库构建/审计、真实 PDF/PNG/联系表、图表不支持时的失败报告，以及最终契约。先用 `scripts/selftest.py --prepare-fixtures --fixtures-dir PREPARED` 在依赖完整的开发环境准备材料；夹具目录必须位于 Skill 外。`--review-record` 只在实际逐页检查该成品后提供；`--skip-render` 时报告显式跳过真实渲染和 complete 验证，不能当作通过。

合成基准协议与实测见 `references/verification-and-benchmark.md`。可用 `--report` 和独立 `--artifacts` 输出真实测试记录及联系表。测试报告须写明 synthetic scope；不得把通过次数、地方样例或公开他人成绩转述为本作品的正式案例成绩、基础 Agent 增益或比赛分数。
