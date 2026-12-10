---
name: paper-to-academic-ppt
description: Turn an actual research paper, PDF, or source materials into an editable academic PPTX with a contribution-led slide narrative, per-claim/per-page evidence mapping, distinct speaker notes, template/starting-deck preservation, and real PDF/PNG render QA. Use for 论文转学术PPT、文献汇报、组会/会议答辩幻灯片、按给定母版修改科研演示. Not for a literature answer without slides, manuscript polishing, de novo scientific illustration, poster creation, or a deck unconstrained by source evidence.
---

# Paper to academic PPT: evidence before layout

把论文转成能够讲解、逐页追溯、继续编辑且通过真实渲染检查的学术演示。核心不是摘要分页，而是先建立**贡献主线与证据台账**，再把这些映射到实际母版和讲稿。

## Deterministic run order (follow this, do not skip)

The steps below are the minimal path. The Agent does the scientific reading and writes two files; everything else is one deterministic command. Every step writes recoverable state so a timeout still leaves a valid `result.json`.

1. `check_runtime.py` → real installed tools/deps (stdlib only; never crashes on missing packages).
2. `paper_index.py index/render/crop` → page-level text/blocks/captions plus source page images for actual reading.
3. Write `/app/work/narrative.md` then `/app/work/slide_plan.json` (contribution-first, evidence-bound, template-faithful). This is the only scientific-authoring step.
4. Run the whole deterministic chain with **one** command (bootstrap → evidence precheck → build → render → QA → finalize):

```bash
python3 /skills/weekly-skill/scripts/run_pipeline.py \
  --plan /app/work/slide_plan.json \
  --paper-index /app/work/paper_index/index.json \
  --input-dir /input --work /app/work --output /app/output \
  --finalize
```

Read `pipeline_summary.json`, the QA report and the rendered PNGs afterward. If a step failed, repair the plan or the affected input and re-run only that step with the individual script named in `references/workflow.md`; the earlier partial state stays recoverable.

`run_pipeline.py --finalize` chooses `status=complete` only when the deck built, the real render produced `rendered/presentation.pdf`, QA reached `pass` or `pass_with_warnings`, and every original contract field is present; otherwise it finalizes `status=partial` with exact `missing_outputs`. A zero-failure exit is never a substitute for actually reading the rendered pages.

## When to invoke and nearest non-trigger

- Invoke when the input contains a paper/research material and the requested result is a slide deck, especially when a PPTX template, starting deck, fixed audience/time/count, or evidence trace is required.
- Do not invoke for pure literature Q&A, experimental/mechanism figure design, manuscript writing, or a request that explicitly excludes slides. A diagram embedded in a paper may be cropped faithfully; this Skill does not redraw scientific mechanisms.
- For the Harbor weekly task, always read `/input/case.json` and `/input/task.md` in full. All actual original sources override filenames, domain labels, and these generic defaults.

## Non-negotiable rules

1. **真实来源**：只从本次 `/input` 的实际论文、材料、模板和任务说明建立内容。不得把标题相似论文的记忆、文件名标签或领域常识当作本论文结果。
2. **证据先于文案**：经验性标题、要点、数字、单位和图题，先在 plan 中绑定 `claim → evidence(source_path, PDF物理页, 图表/章节定位, exact_quote)`，再写入 PPT。导航页没有经验主张时也要在证据表标明其作用。
3. **事实与推断分层**：`supported` 是直接支持，`inferred`/`uncertain` 必须在页面限定语或备注中明确。计算得到的新值写 `transformation=calculated`、完整 `calculation` 和原始输入。不得把他人工作、示意图、预测值写成本文实验结果。
4. **数字不改写**：保持符号、精度、单位、分母/样本量、条件与比较方向。百分数与百分点、误差条与标准差/标准误不得混用。找不到依据就缩窄或删去主张，不能用更流畅的句子掩盖证据缺口。
5. **模板不重建**：使用实际 master/layout PPTX。若任务要求 edit/adapt 起始 deck，按 `update / retain / append` 操作，保留正确原页、母版、配色、页脚和可编辑对象。禁止以默认空白 deck 静默替代模板。
6. **讲稿不复读**：每页备注含讲解、过渡、强调点和问答补充证据；备注解释页面而非复制 bullets。时间配额之和不得超过 task.md 的时长。
7. **导出必须真实**：从本次 PPTX 用 LibreOffice 导出 PDF，再由该 PDF 生成逐页 PNG。创建成功不等于检查通过；必须读渲染图或如实记录无法查看的部分。
8. **禁止虚构状态**：未安装软件、未运行 OCR、未查看图片、未验证字段或未完成渲染，都不得写成已通过。缺证据、材料不可读和工具失败分别进入 `uncertainty` / `missing_outputs`。
9. **不接触隐藏信息**：不寻找固定测试答案、白板、隐藏评分脚本或他人非公开材料；不提交预制正式答案，不自报评测分数。
10. **先保底再完善**：启动时写 partial 结果，先形成完整可打开版本，再修复证据和版面问题。不要直到预算末尾才第一次保存。

## Required resources and reading order

Resolve paths relative to the installed Skill root (officially `/skills/weekly-skill`).

1. **Now**: `scripts/check_runtime.py`, then the full task/case/resources supplied by the case. The one-command orchestration is `scripts/run_pipeline.py`.
2. **Before planning**: `references/workflow.md` and `assets/slide_plan.schema.json`.
3. **Before assigning scientific evidence**: `references/evidence-method.md`.
4. **For template problems**: `references/troubleshooting.md`; inspect actual placeholders rather than relying on layout names.
5. **Before writing result.json**: `references/output-contract.md`.
6. **For a runnable interface demonstration only**: `examples/minimal/README.md`; `examples/native-data/` additionally demonstrates source-bound editable tables/charts. Every example is synthetic and is not a formal case answer.

## Runtime interface

Official evaluator layout:

```text
/skills/weekly-skill/       this Skill and its text resources
/input/case.json            original case, case_id, output_contract
/input/task.md              frozen audience/time/count/edit requirements
/input/...                  actual PDF(s), template, starting deck, materials
/app/work/                   indexes, plans, logs and intermediate state
/app/output/                 final editable/rendered/auditable deliverables
```

Dependencies: Python 3.10+, `python-pptx==1.0.2`, Pillow, and LibreOffice for a complete real render. Use `pymupdf==1.26.7` for PDF indexing/rendering when available. If PyMuPDF is absent but Poppler is installed, `render_deck.py` uses real `pdftoppm` PNG conversion and independent `pdfinfo` page-count verification; it records the engine and does not fabricate a preview. `pdftotext` is a degraded text-only extraction fallback. PyYAML is optional for resource inventory. The tested runtime versions are recorded in `references/self-check.md`; if dependencies are already installed, do not reinstall them.

```bash
python3 /skills/weekly-skill/scripts/check_runtime.py \
  --input-dir /input --out /app/work/runtime.json
# Only if missing and package installation is permitted:
python3 -m pip install python-pptx==1.0.2 pymupdf==1.26.7
```

If installation or the renderer is unavailable, follow `references/troubleshooting.md`; do not fabricate a successful render.

## Procedure

### 1. Inventory and freeze hard constraints

Read the complete `task.md`, `case.json`, and `environment/resources.yaml` when provided. Extract explicitly:

- original `case_id`, every `output_contract` field and type;
- actual source paths and which file is the primary paper;
- template path, starting-deck path, whether sample slides may be removed;
- audience, language, duration, exact slide count, required aspects, source/uncertainty rules;
- required filenames, renderer and any additional artifacts.

Then initialize the honest state:

```bash
python3 /skills/weekly-skill/scripts/case_io.py bootstrap \
  --input-dir /input --work /app/work --output /app/output
```

Inspect the actual base deck. Do not assign scientific roles from filenames alone.

```bash
python3 /skills/weekly-skill/scripts/inspect_deck.py \
  --deck /input/ACTUAL_TEMPLATE_OR_STARTING_DECK.pptx \
  --out /app/work/deck_inspection.json
```

If `task.md` is ambiguous about the real file roles, read its referenced materials again. If a required file truly is absent, retain partial status and name it; do not invent a substitute.

### 2. Build the paper index before drafting prose

For each actual PDF that will support slide claims:

```bash
python3 /skills/weekly-skill/scripts/paper_index.py index \
  --pdf /input/ACTUAL_PAPER.pdf --out /app/work/paper_index

# Render only pages needed for reading figures/tables/checking extraction.
python3 /skills/weekly-skill/scripts/paper_index.py render \
  --pdf /input/ACTUAL_PAPER.pdf --out /app/work/source_pages \
  --pages 1,2,3 --dpi 160
```

Read abstract, introduction's final contribution paragraphs, method definitions, result captions and nearby body text, and discussion/limitations. Establish:

- question/gap: what was unresolved and why it matters;
- own contribution: what this paper, not prior work, actually does;
- method chain: inputs, assumptions, operations, outputs/evaluation;
- decisive evidence: which figures/tables/results support each contribution;
- boundaries: limitations, confounders, conditions, uncertainty and what remains unproven.

Write `/app/work/narrative.md` before slide layout: one-sentence research problem, one-sentence own solution, 2–4 contribution/evidence pairs, and one conclusion bounded by the discussion. The slide sequence follows these contributions, not PDF section order.

### 3. Locate and export source-faithful visuals

Inspect candidate captions **and their rendered pages**. Candidate captions from extraction are not automatically correct evidence.

```bash
python3 /skills/weekly-skill/scripts/paper_index.py crop \
  --pdf /input/ACTUAL_PAPER.pdf --out /app/work/assets/Fig2.png \
  --page 2 --bbox 60,90,520,520 --dpi 220
```

The coordinates above illustrate syntax only; use bounds from the actual page. Keep relevant axes, units, legends, panel letters and conditions. If the source caption is inside the crop, do not repeat the same caption below it. When the figure cannot support the intended claim, replace the claim or use a text/table page—not an invented illustration.

When the source explicitly supplies all values, `visual.kind=native_table` or `native_chart` creates editable PowerPoint cells or a categorical chart with an embedded workbook. Bind `visual.source_id` to same-page evidence and populate `columns/rows` or `categories/series`; preserve displayed precision with string table cells. Supported chart types are `column`, `bar`, `line`, `area`, and `pie`; categorical values are not an XY scatter. Native numeric values absent from the bound quote are blocking errors. Derived values require `transformation=calculated` plus an explicit calculation and still require independent recomputation. If values exist only in a bitmap, retain the source image instead of guessing data. See the synthetic `examples/native-data/slide_plan.json` interface example.

### 4. Author the evidence-first slide plan

Create `/app/work/slide_plan.json` following `assets/slide_plan.schema.json`. Page count, audience and duration are hard constraints. A compact contribution-led sequence normally needs question → own method → decisive evidence → limitations → conclusion; cover/agenda/section pages count only when task rules allow them. Do not spend scarce pages on generic background or an unparsimonious outline.

For each content page:

- write a defensible claim-first title and one takeaway, not a section name such as “Results 2”;
- use concise, speakable phrases rather than paragraphs, with 3–5 bullets as a default density guide rather than a reason to omit decisive evidence; omit font-size overrides to inherit actual master styles, and use explicit overrides only as documented layout adaptation within the case rules;
- bind every bullet to existing `claim_ids`; bind the visual to a same-page `source_id`;
- keep source notes visible on the slide and full exact quotes in notes/evidence map;
- distinguish `experimental_data`, `schematic`, `method_diagram`, `table`, and `photo`;
- add page-specific uncertainty and enough Q&A detail to answer what the page deliberately leaves out.

For a starting deck, inspect existing slides and retain correct content. `update` and `retain` reference original 1-based slide numbers; appending without deciding how to treat pre-existing template sample slides is rejected. Any removal must be explicit and explained in `remove_slide_numbers` / `removal_reasons` and the change record.

### 5. Build once early, then repair from reports

先做不依赖 PPTX 的证据快检，`evidence_precheck.json` 失败时先修 plan，不让错误进入排版与渲染：

```bash
python3 /skills/weekly-skill/scripts/validate_outputs.py \
  --plan /app/work/slide_plan.json \
  --paper-index /app/work/paper_index/index.json \
  --work /app/work --output /app/work/evidence_precheck --evidence-only

python3 /skills/weekly-skill/scripts/build_deck.py \
  --plan /app/work/slide_plan.json --work /app/work --output /app/output
```

This writes the editable `presentation.pptx` plus `outline.md`, `speaker_notes.md`, `evidence_map.json/.csv`, `page_gold_standard.json`, template/version records and a payload draft. Check `build_error.json` or `slide_plan_errors.json` on failure. A content claim without evidence, missing visual, wrong count, excessive planned time or unbound bullet is a hard build error.

### 6. Really render and inspect every page

```bash
python3 /skills/weekly-skill/scripts/render_deck.py \
  --pptx /app/output/presentation.pptx \
  --work /app/work --output /app/output --dpi 140
```

Inspect `rendered/contact_sheet.png` for global consistency, then each page with small text/dense figures. Check clipping, overflow, overlaps, tiny text, replaced fonts/glyphs, image aspect ratio, figure/panel identity and source footers. Successful LibreOffice conversion alone is not a visual check.

After actually viewing all pages, write `/app/output/visual_review.json`:

```json
{
  "schema_version": "rendered-visual-review/v2",
  "deck_sha256": "COPY_THE_CURRENT_PRESENTATION_PPTX_SHA256",
  "actually_viewed": true,
  "method": "Name the actual image/PDF viewer used and the files viewed",
  "reviewed_pages": [1, 2],
  "page_observations": [
    {"slide": 1, "observation": "Page-specific visible evidence, geometry and font checks"},
    {"slide": 2, "observation": "A distinct observation from the actual second rendered page"}
  ],
  "issues": [{"page": 2, "issue": "Actual remaining issue or empty list if none"}],
  "reviewer": "runtime_agent"
}
```

Replace the page list and observations with every actual page; each observation must describe that page, not a repeated generic sentence. Copy the deck hash from `template_version_record.json.output_sha256` or hash the final PPTX directly. A stale/mismatched hash is a QA failure; missing pages or observations remain an explicit warning. Any later deck edit invalidates the review: rerender, view the new pages and replace the hash/observations. If image viewing is unavailable, set `actually_viewed: false`, list unviewed pages and leave a visible limitation; never copy a purported review record from an example.

### 7. Run mechanical and evidence QA

Repeat `--paper-index` for every indexed PDF. Plain-text sources can be checked without a PDF index.

```bash
python3 /skills/weekly-skill/scripts/validate_outputs.py \
  --plan /app/work/slide_plan.json \
  --paper-index /app/work/paper_index/index.json \
  --pptx /app/output/presentation.pptx \
  --pdf /app/output/rendered/presentation.pdf \
  --png-dir /app/output/rendered/png \
  --work /app/work --output /app/output
```

Repair in this order:

1. source missing, quote mismatch, wrong page, unbound claim/visual, notes/count failure;
2. incorrect numeric/unit/condition or unsupported interpretation;
3. missing/stale PDF/PNG and out-of-bounds/overflow/overlap;
4. readability, captions, transitions and remaining template issues.

`object_geometry_text_fit` and overlap are heuristics: confirm them on rendered PNGs rather than automatically shrinking fonts. `numeric_unit_audit` lists tokens that need source verification. Known font substitutions may remain a warning after actual review if the render is faithful; document the residual limitation instead of editing the report.

### 8. Project into the original output contract

Edit `/app/work/result_payload.draft.json` after a successful build:

- preserve actual artifact paths, original sources, uncertainties and change records;
- fill **every original output_contract field** using actual results—do not leave contract descriptions as values;
- set `status=complete` only if the required deck and render exist and QA has no blocking failure;
- if incomplete, use `status=partial`, explicit `missing_outputs`, and exact limits. A failed run is not a partial successful deck.

Finalize, recheck the final result, then refresh the inventory after QA is rewritten:

```bash
python3 /skills/weekly-skill/scripts/case_io.py finalize \
  --work /app/work --output /app/output \
  --payload /app/work/result_payload.json --qa /app/output/qa_report.json

python3 /skills/weekly-skill/scripts/validate_outputs.py \
  --plan /app/work/slide_plan.json \
  --paper-index /app/work/paper_index/index.json \
  --pptx /app/output/presentation.pptx \
  --pdf /app/output/rendered/presentation.pdf \
  --png-dir /app/output/rendered/png \
  --work /app/work --output /app/output \
  --result /app/output/result.json --require-result

python3 /skills/weekly-skill/scripts/case_io.py finalize \
  --work /app/work --output /app/output \
  --payload /app/work/result_payload.json --qa /app/output/qa_report.json
```

The finalizer refuses absent contract fields, case ID mismatch, missing declared files and complete status without QA. Resolve those errors rather than bypassing validation. Do not run another write operation on QA artifacts after the last inventory refresh unless you refresh it again.

## Output checklist

`/app/output` should contain, at minimum:

- `presentation.pptx`: editable slide objects, actual master/layouts, embedded notes;
- `rendered/presentation.pdf`, `rendered/png/slide_*.png`, `rendered/render_manifest.json`;
- `evidence_map.json` and `.csv`: claim/page/source locators and verbatim support;
- `page_gold_standard.json`: per-page intended claim, evidence, visual and render linkage created during this run;
- `speaker_notes.md`, `outline.md`;
- `template_version_record.json`, `change_records.json`;
- `qa_report.json`, `numeric_audit.json`, and an honest visual review when viewable;
- `result.json`: original `case_id`, all original output_contract fields, status, sources, uncertainty, change records and artifact inventory.

## Scope, limitations and maintenance

- Judgment of scientific meaning is performed by the runtime Agent on the actual sources. Scripts check structure, exact quote replay, explicit evidence relationships and rendering; they do not prove a paper's conclusions or certify scientific quality.
- Original raster figures remain images within an otherwise editable deck. Native tables and categorical charts are available only from explicit source-bound values; scientific mechanism redraws, XY-scatter reconstruction from categories, figure beautification and publication-poster design remain outside scope.
- A template with broken fonts, a scanned PDF without OCR, an encrypted PDF, or a missing renderer can prevent a complete result. Report the precise boundary instead of simulating output.
- Versions, independent invocation, synthetic example and development self-check scope are documented under `references/` and `examples/minimal/`. No benchmark score or hidden-case gain is asserted by this Skill package.
