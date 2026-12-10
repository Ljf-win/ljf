---
name: sourcebound-chart-studio
description: Create or revise publication-oriented scientific charts from actual source tables, PDFs or editable SVGs with frozen raw cells, source hashes, bidirectional field-row-value-to-mark mapping, exact units/scales/error bars/legends, font and layout checks, editable vector text, real SVG/PNG/PDF exports, rendered previews and reviewable change records. Trigger for source_value_chart workorders, table-to-bar/line/scatter/band/box/violin/histogram/heatmap or multi-panel charts, chart data/style revisions, annotation verification and source-preserving chart edits. Do not trigger for statistical-method selection, new significance calculations, experimental design, non-data mechanism/apparatus diagrams, graphical abstracts, slides without a data chart, or decorative graphics.
---

# Sourcebound Chart Studio

Deliver a chart whose visible encodings can be traced back to actual source cells and independently rendered again. The goal is not merely a plausible picture. Preserve scientific entities, category/spatial relations, data encoding, labels/legends, editable source and export validity. Read [references/method.md](references/method.md) before extraction and [references/spec-schema.md](references/spec-schema.md) before writing the specification. Use [references/rubric-checklist.md](references/rubric-checklist.md) as the final gate. No resource in this Skill contains an official-case answer.

## Mandatory runtime contract

1. The official Skill location is `/skills/weekly-skill`. Inputs are `/input/case.json`, `/input/task.md` and the actual supplied materials/artifacts. Also locate and read `environment/resources.yaml` using the candidates checked by `init`; do not assume a resource or renderer that was not observed.
2. Inspect actual file contents, not filenames or domain labels. Inventory all of `/input`. For a PDF, use actual text extraction and page rendering; there is no pre-extracted answer layer. For an editable original, inspect its actual XML/data/IDs. Record unreadable or unsupported material explicitly.
3. Work only under `/app/work`; put final actual results under `/app/output`. Never alter `/input`. Do not use undeclared personal files, network installation or precomputed answers.
4. Copy the exact `case_id`. Preserve **every original `output_contract` field**, its original name and expected shape; keep the verbatim snapshot at `/app/work/output_contract.snapshot.json`. Additive generic keys do not replace contract-specific fields. Missing values are `null` or `[]` as appropriate, never invented.
5. Write a legal partial `/app/output/result.json` before extraction/rendering and update it atomically after every material change. Keep honest `status`, `sources`, `evidence`, `uncertainty`/`uncertainties`, `change_records`, `errors`, `degradations`, `pending_human`, actual artifact paths/hashes and limitations.
6. Save partial deliverables early. Budget is 900 seconds and 64 model requests: target inventory and a draft frozen spec by 120 seconds/8 calls; a built SVG plus real requested exports by 600 seconds/44 calls; reserve the final 180 seconds for visual review, verification and contract reconciliation. If short of time, retain honest partial outputs rather than adding unsupported detail.
7. Never invent data, scientific names, source versions, tool availability, visual approval, human confirmation, comparison runs, whiteboards, test scores or logs. Platform cases and comparisons are authoritative. A partial result must name its exact limits.

## 1. Initialize and inspect — always run first

```bash
python3 /skills/weekly-skill/scripts/chartkit.py init --input /input --output /app/output --work /app/work
```

This writes the contract-complete partial result, input inventory with SHA-256, environment report, task/case snapshots and `/app/work/extraction.template.json`. The template contains placeholders and synthetic structure only; **never build it unchanged**. Read the task and case in full, then inspect all relevant materials. Reconcile `task.md` constraints with `case.json`; actual source files and original paper outrank domain labels.

For PDFs, use the observed tools (typically `pdftotext -layout` and `pdftoppm`) and inspect relevant pages, tables, figures, captions, legends and footnotes. Record page/table/figure/row/column locators and literal text. For CSV/TSV/XLSX, record exact column letters and row numbers. If a source table exists, do not digitize a plotted image as exact data. Digitization, if explicitly allowed and unavoidable, must be labeled as estimated with method and uncertainty.

Before freezing any PDF-derived literal into the spec, verify it against the actual extracted page text and keep the evidence:

```bash
python3 /skills/weekly-skill/scripts/chartkit.py check-pdf-quote \
  --pdf /input/PAPER.pdf --page 3 \
  --quote 'EXACT LITERAL 1' --quote 'EXACT LITERAL 2' \
  --output /app/output/pdf_quote_evidence.json
```

Repeat `--quote` for each entity name, axis label/unit, caption fragment or table cell. Exit 0 means every literal is present on that page; exit 2 names the unmatched ones, so re-read the rendered page and correct the transcription. Never freeze an unmatched PDF literal without an explicit uncertainty. The `init` environment report also records actual font-family presence and CJK glyph-coverage probes.

## 2. Route the actual workorder

- **Create a new chart:** extract source cells and constraints → write frozen spec → source audit → build → inspect → review → verify.
- **Data update:** preserve the old spec/outputs → reread changed actual cells → `diff-spec` with explicit authorized cells → rebuild all marks/mappings/exports → inspect and verify. Never patch only the SVG number.
- **Style update to a generated chart:** change only visual fields in a new spec → rebuild → compare and review. Data stay frozen and source-audited.
- **Presentation/text edit to a supplied SVG:** preserve original bytes and IDs → `edit-svg` → real `export-svg` from the final edited SVG → visual review → `finalize-edit`. For data/geometry changes, use the frozen-spec rebuild path instead.
- **Generate and then edit in one workorder:** complete both stages. Keep `figure.svg` and the original mapping evidence, create `edited.svg` from that exact original, export and review the edited files, then run `finalize-edit`. The final `result.json` must retain generation mappings plus edit evidence; array-type editable-source contract fields include both `figure.svg` and `edited.svg`. Do not stop after the initial build or overwrite the generation evidence with the edit log.
- **PDF/raster-only original:** original layers cannot be recovered by renaming the file. Retain it as evidence; reconstruct only source-supported content, disclose the lost editability, or return a partial result.
- **Missing/ambiguous material:** omit unsupported marks, record exclusions and uncertainties, and remain partial. Do not fill gaps from domain expectations.

Choose the requested chart kind rather than a generic fallback. The builder supports bar, line, scatter, band, heatmap, box, violin, histogram and multi-panel grids. One panel has one x and one y scale. Unsupported dual-axis/arbitrary diagrams must be disclosed, not silently approximated.

## 3. Freeze actual data and evidence

Create `/app/work/chart_spec.json` using [references/spec-schema.md](references/spec-schema.md). The included [examples/synthetic_spec.json](examples/synthetic_spec.json) demonstrates the interface with invented values only. Every actual source needs its real path and SHA-256; every plotted value needs a table/row/field, raw literal, typed value, unit and present/missing status.

For actual CSV/TSV/XLSX, mechanically freeze cells instead of hand-transcribing them:

```bash
python3 /skills/weekly-skill/scripts/chartkit.py freeze-table \
  --source /input/ACTUAL_DATA.csv --output /app/work/chart_spec.json \
  --source-id S1 --table-id T1 \
  --unit 'group=unitless' --unit 'response=nM' --unit 'response_sem=nM'
```

Use the actual normalized field names printed by the command, `--sheet` for multi-sheet workbooks, and one reviewed `--unit FIELD=UNIT` per column. The command preserves raw literals, typed values, missing states, source rows/columns and hashes. It deliberately does not infer units, chart type or series. Any `REVIEW_REQUIRED` unit blocks building; resolve the corresponding uncertainty only after reviewing evidence. Add panels/series and task constraints to the resulting spec. PDFs/images still require evidence-guided transcription with page/region locators.

Retain source table headings, footnotes, multipliers, category order, series labels, units, error definitions, sample size and significance definitions. Add source locators for axes, series, legends and annotations as well as cells. Axis labels must contain the reviewed unit literally; for localized displays add `unit_label` (for example label `合成响应（任意单位）` with `unit:"a.u."` and `unit_label:"任意单位"`). Copy gene/protein/species/compound names verbatim. Do not choose statistical methods, recompute SD/SEM/CI or invent significance. Box/violin/histogram aggregation is descriptive display of supplied raw observations only.

The script generates `chart_data.json`, `mapping.json` and both indexes from this single representation:

- **cell → mark:** `TABLE|ROW|FIELD` → mapping IDs → mark/series SVG IDs and channels;
- **mark → cell:** mark ID → mapping IDs → exact source cells/raw values/units/locators.

Zero is a present value. Blank/NaN/Infinity/missing values are not zero and cannot be mapped. Actual delimited text and XLSX cells are reread automatically; PDF/image/manual transcriptions still require direct visual source review. Source-hash or raw-literal mismatch is a stop condition, not something to bypass.

## 4. Build and export real artifacts

```bash
python3 /skills/weekly-skill/scripts/chartkit.py build --spec /app/work/chart_spec.json --output /app/output --work /app/work --stem figure
```

The builder validates fields, units, series and scales; rereads actual tabular cells; constructs marks/mappings; draws deterministic Matplotlib geometry; and writes:

- `figure.svg`: editable vector source with real `<text>`, stable panel/axis/legend IDs, per-bar evidence groups and series-level evidence on collection/line/error/vector-heatmap artists;
- `figure.png` and `figure.pdf` when requested: real exports from the same final figure;
- `figure_pdf_preview.png`: independent rendered PDF page via `pdftoppm` when available;
- `chart_spec.json`, `chart_data.json`, `mapping.json`, `style.json`, `source_map.md`, `geometry.json`;
- `source_audit.json`, `mapping_audit.json`, `render_info.json`, `export_checks.json`, `rerender_check.json`;
- `versions.json`, `change_log.json`, `manifest.json`, delivered `plot_chart.py` and `scripts/chartkit.py`, and contract-complete `result.json`.

Task requirements override [references/style_presets.json](references/style_presets.json); no preset claims journal compliance. The engine rejects missing mapped cells, non-finite values, unknown fields, duplicate legend labels/categories, out-of-domain values/error endpoints and nonpositive log-scale endpoints. It measures text bounds and tick collisions, resolves actual font files, checks visible Unicode coverage and records renderer warnings. Heatmap cells are vector quadrilaterals, not an `imshow` raster wrapper.

A nonzero build exit with partial artifacts is meaningful: read `result.json` and the actual audit files. Do not claim success because a file merely exists. `--skip-source-audit` is only for an explicitly degraded reproduction when original inputs are unavailable; never use it to evade a source mismatch.

If the original `output_contract` names specific artifact paths, place identical copies of the canonical `figure.*` artifacts under those names, record each copy in `result.json` evidence with the canonical hash, and point the contract fields at the copies. The canonical files remain the single source of truth and are never edited to match a filename.

## 5. Inspect real previews, then record review

Open the final PNG and the independent PDF-page preview with an actual image/PDF viewing capability. Compare each series and all extreme/zero/error-bearing marks with the source. Check entity spelling, category/panel relations, values, axes/ticks/units/multipliers, error meaning/direction, legend-series alignment, sample size/significance annotations, clipping, overlap, tofu/garbled CJK or Greek text, and editable/export completeness. Also inspect the SVG text/IDs and the human-readable `source_map.md`.

Only after actually doing that inspection, record concrete notes:

```bash
python3 /skills/weekly-skill/scripts/chartkit.py review --output /app/output --stem figure --status pass \
  --check scientific_entities --check spatial_and_category_relations \
  --check data_encoding --check axes_units_errors \
  --check legend_labels_annotations --check editable_source_and_exports \
  --notes 'State what was actually opened and compared; name any remaining limitation.'
```

Use `pass_with_limitations` plus repeated `--issue` for specific residual defects, or `fail` when unresolved. If no image viewer is available or the source cannot be judged, do not record a passing review; keep the result partial and name the missing capability. Review hashes bind the record to the exact current artifacts; any rebuild makes review mandatory again.

Spot-check both directions and run final verification:

```bash
python3 /skills/weekly-skill/scripts/chartkit.py lookup /app/output/mapping.json --cell 'T1|R1|response' --output /app/output/reverse_lookup.json
python3 /skills/weekly-skill/scripts/chartkit.py lookup /app/output/mapping.json --mark 'P1_SER1_R1' --output /app/output/mark_lookup.json
python3 /skills/weekly-skill/scripts/chartkit.py verify --output /app/output --stem figure
```

Replace the illustrative IDs with actual ones. `verify` rereads sources, reconstructs indexes, validates real exports and requires a current visual review. It updates `result.json`; inspect that file afterward. `--allow-pending-review` is for development-only structural tests, never final delivery.

## 6. Source-preserving data/style revisions

For data changes, copy the old spec to `/app/work/chart_spec.before.json`, write the new spec from actual reread source cells, then run:

```bash
python3 /skills/weekly-skill/scripts/chartkit.py diff-spec \
  --before /app/work/chart_spec.before.json --after /app/work/chart_spec.json \
  --allow-cell 'T1|R1|response' --output /app/output/change_log.json
python3 /skills/weekly-skill/scripts/chartkit.py build --spec /app/work/chart_spec.json --output /app/output --work /app/work --stem figure
```

Repeat `--allow-cell` for every authorized data change. Unauthorized cell changes fail. Other scale/series/annotation changes are reported and require task/evidence review. Rebuild regenerates dependent geometry, both indexes and exports. Inspect the new preview and record a fresh review before `verify`.

For a conservative presentation/text edit to an existing SVG:

```bash
cp /input/ACTUAL_ORIGINAL.svg /app/work/original.svg
python3 /skills/weekly-skill/scripts/chartkit.py edit-svg \
  --original /app/work/original.svg --output /app/output/edited.svg \
  --changes /app/work/edit_changes.json --log /app/output/change_log.json
python3 /skills/weekly-skill/scripts/chartkit.py export-svg \
  --svg /app/output/edited.svg --output /app/output --stem edited \
  --formats png,pdf --dpi 300 --renderer auto --report /app/output/edit_export_checks.json
```

The edit JSON contains `changes:[{element_id, operation:"update", text?, attributes?, reason, source_locators}]`; see [examples/synthetic_edit.json](examples/synthetic_edit.json). Only existing IDs and text/presentation attributes are supported. Original bytes and all unlisted identified elements must remain structurally unchanged. Data values, path geometry and unrecognized additions/removals are not authorized by this editor.

`export-svg` discovers CairoSVG, `rsvg-convert`, Inkscape, or LibreOffice plus `pdftoppm`; it records the actual renderer/commands/hashes and never creates placeholder previews. After opening `edited.png` and `edited_pdf_preview.png`, run `review --stem edited ...` with the same six checks and concrete notes; this writes `review_edited.json` and does not overwrite the original `review.json`. In a generate-then-edit workorder, both stem-specific reviews must be current. Then run:

```bash
python3 /skills/weekly-skill/scripts/chartkit.py finalize-edit \
  --output /app/output --work /app/work --stem edited \
  --original /app/work/original.svg --change-log /app/output/change_log.json \
  --export-checks /app/output/edit_export_checks.json
```

This final gate checks original/edited hashes, final-SVG export provenance and current visual review, then retains all original result-contract fields. When a generated figure was edited, prior mapping/axis/legend evidence and build records are preserved alongside the new edit evidence; the original generation log is embedded in the edit log instead of being discarded. Both the original `review.json` and edited `review_edited.json` must pass before the combined result can become `ok`.

## 7. Final artifact and evidence gate

| Public rubric concern | Required actual evidence before delivery |
|---|---|
| Task completion | Every requested chart/panel/format/style/edit maps to an existing artifact; missing work remains partial. |
| Correctness | Actual source comparison plus passing source/mapping audits; units, scales, categories, series, errors, annotations and scientific names agree with evidence. |
| Completeness | Six checkpoints present: entities; spatial/category relations; data encoding; legends/labels; editable source; exports. |
| Verifiability | Frozen data/spec/style, source hashes, bidirectional maps, delivered script, source/change/version records, real exports and review are present. |
| Use gain/efficiency | Rebuild from frozen inputs rather than manual SVG patching. Report only actually measured same-input comparisons; otherwise make no gain claim. |
| Innovation | Check bidirectional lookup, exact reread, vector heatmaps, collection-artist evidence, font/layout audits and source-preserving edit records in actual outputs. |
| Reliability | Missing data, bad inputs, scale/unit conflicts, duplicate marks, missing fonts, export failure and stale review have explicit states and no silent repair. |
| Ecosystem | Keep the labeled example, schema, method, style presets and self-test reusable and consistent with this version. |

Re-read `/input/task.md`, `/input/case.json` and `/app/output/result.json` at the end. Confirm all original `output_contract` fields are populated with the expected types and actual paths. Ensure `result.json` points only to existing files. Preserve unresolved scientific judgement as uncertainty; structural validation is not scientific approval. Do not mark complete until both the editable source and final rendered previews have been inspected.

## Dependencies, limitations and failure handling

- Python 3.10+ standard library covers init, mapping, lookup, structural checks and conservative edits. `build` requires actually importable Matplotlib and NumPy. XLSX reread uses openpyxl when installed. `pdftoppm` supplies real PDF-page previews. Final-SVG re-export uses only discovered renderers. No package installation or network access is performed at runtime.
- **Missing column/material:** identify the exact absent field/file; omit unsupported marks, record exclusions and remain partial.
- **Bad JSON/encoding:** retain a structured input/build error. CSV decoding tries UTF-8-SIG, UTF-8 and GB18030 and records the actual encoding; unsupported formats are not guessed.
- **Blank/NaN/Infinity:** preserve raw/status with `value:null`; never coerce to zero. **Zero:** plot as a genuine value.
- **Scale/unit/multiplier mismatch:** stop the affected encoding; do not silently convert or switch linear/log scales. Requested conversions need source cells and an explicit reviewable record. A log-scale axis accepts only explicit low/high error endpoints; symmetric additive errors are rejected as ambiguous.
- **Unknown/conflicting error or significance meaning:** retain the source definition or open uncertainty; never calculate or relabel it.
- **Long labels/collisions/missing glyphs:** use actual layout/font reports, adjust canvas/style or source-supported label presentation, rebuild and inspect again. Do not hide overflow or claim CJK support without rendered evidence.
- **Renderer/export failure:** retain SVG and audit logs, record the actual error, omit nonexistent previews and remain partial. No dummy bytes or fake font-embedding/CMYK claims.
- Automated checks do not establish scientific truth, statistical validity, full visual fidelity or journal compliance. Dual axes, automatic OCR/digitization, arbitrary diagram editing and CMYK/journal certification are explicit limits.

## Clearly labeled synthetic minimal example

[examples/synthetic_spec.json](examples/synthetic_spec.json) is **SYNTHETIC — NOT AN OFFICIAL CASE, RESULT OR SCORE**. It contains invented groups/responses/SEM solely to demonstrate exact cells, grouped bars, source errors, legends, both indexes and real exports. [examples/illustrative_result.json](examples/illustrative_result.json) is an **illustrative output shape, not a run log**. Never reuse their values in an actual case.

```bash
WORK="$(mktemp -d)"
python3 /skills/weekly-skill/scripts/chartkit.py build \
  --spec /skills/weekly-skill/examples/synthetic_spec.json \
  --output "$WORK/output" --work "$WORK/work" --stem figure
python3 /skills/weekly-skill/scripts/chartkit.py verify \
  --output "$WORK/output" --allow-pending-review
python3 -B /skills/weekly-skill/scripts/selftest.py
```

The example build remains partial until a real visual review is recorded. The development-only verification flag permits structural testing without fabricating that review. `selftest.py` uses temporary synthetic inputs to exercise chart types, negative values, missing data, exact CSV rereads, output contracts, authorized revisions, source-preserving edits and real renderer behavior; its actual exit code and printed results are the only valid evidence. It does not run official cases, award a score or assert visual/scientific approval.
