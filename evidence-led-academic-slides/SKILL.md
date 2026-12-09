---
name: evidence-led-academic-slides
description: Generate, adapt, or locally edit native academic PowerPoint decks from actual research materials under a required template, audience, duration and slide count, while preserving per-slide claim/evidence mappings, exact numerical claims, speaker notes, change records and real rendered previews. Use for paper-to-slides, research presentations, template-filling, scientific figure/table insertion, or source-preserving deck edits. Not for standalone literature review, prose polishing, data-visualization research, or presentations made without inspecting the actual source/template files.
---

# Evidence-led academic slides

把真实科研材料组织为可讲、可编辑、可复核的演示稿，或只对现有稿执行授权的局部变化。脚本负责确定性转换、包级保护、导出与审计；Agent 负责科学判断、内容取舍、页序、证据定位和渲染页检查。

## 权威输入与边界

1. 先读实际 `/input/case.json`、`task.md`、`material.json`（如提供）、`artifacts/slide-workorder.json`、实际论文/数据和 PPTX。任务专用要求覆盖通用说明；不可用文件名或领域标签代替阅读。
2. 全程在 `/app/work` 工作，最终文件写入 `/app/output`。平台安装后 `SKILL_DIR=/skills/weekly-skill`；若实际安装位置不同，解析当前 Skill 目录，不能使用开发者个人路径。
3. 正式案例给定的模板、起始稿、受众、时长、语言、总页数、页序、来源保护和输出契约均为硬约束。不得用默认模板替代必需模板，不得提交预制案例答案。
4. 本 Skill 不负责独立文献综述、科学写作润色、无演示交付的绘图算法研究，也不从位图臆造数据。

开始前完整阅读 `references/output-schema.md` 与 `references/workflow.md`。执行前按 `references/dependencies.md` 检查真实工具；异常时读 `references/exceptions.md`；收尾前完整阅读 `references/quality-gates.md`。

## 0. 盘点并保存保底结果

```bash
python3 "$SKILL_DIR/scripts/inspect_case.py" \
  --input /input --work /app/work --output /app/output
```

读取 `input-inventory.json`，确认真实 `case_id`、`output_contract`、模板布局/占位符、起始稿形状和约束。脚本只给出路线候选，Agent 必须根据 work order 确认：

- `generate`：没有需要局部保留的起始稿，围绕材料新建叙事。
- `edit`：对指定页面/对象做有边界的修改；未授权对象不变。
- `adapt`：起始稿是必须利用的来源，但整体受众、结构或页序需要调整；只声明实际保持的对象。

`result.json` 已在早期以 `partial` 初始化并保留原契约字段。后续只补充真实结果，不删除失败痕迹。若必需输入缺失，按异常表记录 `material_missing`，停止依赖该输入的步骤。

检查 `environment/resources.yaml` 的实际位置和其中可用工具。若 `python-pptx==1.0.2` 缺失，仅按运行时政策安装并记录；Poppler 和真实 Office 渲染器不可用不得伪造导出。

## 1. 建立来源账本

```bash
python3 "$SKILL_DIR/scripts/parse_sources.py" --input /input --out /app/work
```

读取 `sources.json` 和 `source-text/` 中实际相关页；不要只读摘要。核查研究问题、方法条件、主要与不利结果、图/表编号及图注、限制与结论范围。复杂栏、公式或图上数值要回看原页。需要原始页面或明确裁剪时：

```bash
python3 "$SKILL_DIR/scripts/render_pdf_pages.py" \
  --pdf /actual/paper.pdf --pages 3,4 --outdir /app/work/assets \
  --crop 4:0.08:0.12:0.92:0.62
```

裁剪坐标是整页归一化坐标，必须打开结果检查标签/图注完整性。不得用占位图、无关网络图或生成式曲线代替科研证据。

在写页面前建立逐项来源记录：事实或数值、准确单位与限定、原始文件哈希、PDF 页/节/图表/数据行或起始稿页/形状、逐字摘录。文本无法提取且必须依赖视觉/OCR 时，在 evidence 中写明 `verification: visual|ocr|manual` 和 `verification_note`，同时记录不确定性。

## 2. 编写页级计划

按 `references/output-schema.md` 创建 `/app/work/outline.json`；编辑路线也要维护代表**最终交付状态**的 content map。

每页必须有：一基连续页码、叙事 `role`、单页主张 `claim`、信息型标题、简短页面要点、证据列表、实际 `notes`、`time_seconds` 和不确定性。封面/任务说明页以任务或论文标题信息为证据，不虚构实验结果。

科学叙事遵循问题 → 方法 → 关键证据 → 限制 → 有界结论，但按指定受众和材料类型调整：综述呈现分类与跨研究比较，理论稿呈现假设、推导、预测和验证，不伪写实验。方法压缩不得删去理解结果必需的条件。

- 数字、有效位、符号、区间、单位和因果/相关限定保持原意；不四舍五入“美化”。
- 原图保持真实来源身份和比例。只有完整显式数据、单位、类别和比较关系已知时才重绘为原生 chart/table，并把原始字符串值留在 content map。
- 以取舍解决页数/空间约束：合并次要结果、减少重复背景、把细节放入讲稿；不得通过超小字、隐藏证据或私自增页解决。
- 时间分配逐项相加必须等于规定总时长。`decisions` 记录保留、删除、合并、重排与限定的原因。

## 3A. 生成：使用真实模板装配

```bash
python3 "$SKILL_DIR/scripts/build_deck.py" \
  --outline /app/work/outline.json \
  --template /actual/target-template.pptx \
  --out /app/output/presentation.pptx \
  --report /app/work/assembly-report.json
```

优先使用已盘点的 layout 和 placeholder idx。脚本只改 slide 层对象，母版/版式/主题不得改写；图片默认 contain-fit，表格和图表为原生对象，证据与讲稿嵌入 notes。报告在 `/app/work/assembly-report.json`，主映射、备注、时间、来源和修改记录写到输出目录。读取报告并修复实际错误。

模板槽位不足时，选合适的现有 layout 或在 slide 层使用原生对象，不编辑 master，不隐藏溢出。复杂版式可在 `/app/work` 编写案例专用 OOXML 转换，但必须沿用相同 content map 和全部审计。

## 3B. 编辑/适配：守卫式局部修改

按 `references/workflow.md` 写 `/app/work/ops.json`。所有定位均用一基页码和实际 shape 名或 placeholder idx；删除需 `expected_title`，替换需 `expected` 旧文本。操作按当前稿顺序执行。

```bash
python3 "$SKILL_DIR/scripts/edit_deck.py" \
  --source /actual/starting-deck.pptx --ops /app/work/ops.json \
  --out /app/output/presentation.pptx --report /app/work/edit-report.json
python3 "$SKILL_DIR/scripts/diff_decks.py" \
  --before /actual/starting-deck.pptx --after /app/output/presentation.pptx \
  --out /app/output/validation/slide-diff.json
```

读取 edit report 与逐页 diff。`preservation_pass` 必须为 true，非目标原始 slide XML、master/layout/theme 不得改变。匹配失败或操作不支持时修复定位/实现，不得静默改到替代目标。起始源稿始终只读；输出与源路径不得相同。

编辑后同步最终 content map、证据、讲稿和时间。若修改的是含义、图表或数值，必须复验来源；不能只替换页面文字而沿用不再支持它的证据。

## 4. 真实导出并逐页查看

```bash
python3 "$SKILL_DIR/scripts/render_preview.py" \
  --pptx /app/output/presentation.pptx \
  --pdf /app/output/presentation.pdf --outdir /app/output/rendered \
  --log /app/output/validation/render-log.json
```

只有从当前 PPTX 真实得到的 PDF/PNG 才算预览。检查日志中的 PPTX/PDF 哈希、页数和实际 stderr。打开 `contact-sheet.png`，并逐页打开文字密集、公式、图表及发生修改的页面。检查缺字、字体替代影响、断行、溢出、遮挡、图片拉伸/裁切、图注/单位、模板页脚和页序。

按 `references/quality-gates.md` 写 `/app/output/validation/visual-review.json`，绑定当前 deck SHA-256，每页有真实观察结果。任何修改都会使旧预览与旧视觉复核失效，必须重新导出并复核受影响页面；最终以当前整稿审计为准。

## 5. 两阶段审计与交付

先运行 `finalize_result.py --status partial`，再按 `references/quality-gates.md` 运行 `audit_delivery.py`。编辑/适配必须传 `--edit-report`。审计将重新打开实际来源核对逐字摘录，并检查：

- 页级 role/claim/evidence/notes/time 与显示数字的逐字来源；
- PPTX 可编辑结构、实际讲稿、形状边界和总页数；
- 模板 master/layout/theme，编辑保源矩阵及逐页 diff；
- 字体匹配、当前 PPTX→PDF→PNG 哈希链、PDF 页标题与全部 PNG；
- 真实视觉复核以及原始 `output_contract` 的所有字段。

修复所有错误后，以通过的预检文件运行 `finalize_result.py --status complete --audit ...`，再用相同参数加 `--require-complete` 做最终审计。不得手改审计结论或把 `partial` 改成 `complete` 绕过失败。

最终至少保留：`presentation.pptx`、`presentation.pdf`、`rendered/slide-*.png`、`content-map.json`、`speaker-notes.md`、`timing-plan.json`、`sources.json`、`change-records.jsonl`、`validation/` 下的渲染/视觉/diff/审计记录，以及含 `case_id`、主结果、来源、状态、不确定性和修改记录的 `result.json`。

## 6. 时间与失败纪律

在 64 次模型请求、900 秒、单次 16384 输出 token 的预算下，优先尽早得到一版真实 PPTX、content map 和 partial result，再迭代高风险页。避免无依据地反复换题材、读无关全文、重复导出同一哈希或手工重写已验证页面。

软件缺失、源材料缺失、科学不确定和执行失败分别记录。导航级错误可修复后重试；同一策略连续两次失败即停止并报告。预算不足时保留真实部分交付，列明未完成页、缺失依赖和剩余风险。完成状态仅用于强制性门禁全部通过且无未解决阻塞异常的稿件。

最小合成接口与示意输出见 `examples/minimal-example.md`；它不是正式案例、对比实验或成绩证据。
