# Source-bound chart method and review protocol

## Evidence hierarchy

The actual `/input` files and original paper are authoritative. A filename, domain label, figure thumbnail, task category or expected biological mechanism is not data. Never fill a missing number or scientific entity from domain expectations.

Use the strongest available source:

1. An actual source table or editable chart data embedded in the supplied artifact.
2. A clearly readable original PDF table, figure annotation, caption or note, with page and element locator.
3. A text/material record with line or section locator.
4. Image digitization only when the task permits it and no exact source exists. Mark every such value as a digitized estimate, describe method/uncertainty, and never mix it silently with exact cells.

If PDF text extraction and visible page rendering disagree, preserve both observations and open an uncertainty. Inspect PDF tables, figures, legends, captions and footnotes; a text-only extraction can miss multiplier headings, panel labels, error definitions and sample sizes.

## Source ledger

`init` inventories every regular file under `/input`, hashes actual bytes, records available tools and writes a partial `result.json` before rendering. Use stable IDs such as `S1`, `T1`, `R1`, `P1` and `SER1`. Do not infer file content from its name.

A useful locator is one of:

- `sheet 'Results', row 7, column C`;
- `CSV data record 7, column C (response)`;
- `paper.pdf, page 4, Table 2, row Control, column Mean`;
- `paper.pdf, page 6, Figure 3b legend and y-axis`;
- `notes.md, lines 18-24`.

Retain the literal cell in `raw` and the typed value in `value`. Preserve source column headings, category order, series names, units, scale multipliers, footnotes, error definitions, sample sizes and statistical significance definitions. Exact quotes belong in source locators where applicable; a numeric cell quote is its raw literal.

Keep three evidence states distinct: directly supported and plotted; unresolved/missing/conflicting; deliberately not applicable. Missing material, inability to judge and execution failure are different outcomes and must be reported separately.

## Build path

1. Run `init`; read actual `task.md`, `case.json`, inventory, environment report and every relevant material.
2. Re-read the original `output_contract` and keep `/app/work/output_contract.snapshot.json` unchanged.
3. Create one source-supported `chart_spec.json`. Use `references/spec-schema.md`; never copy example values. For CSV/TSV/XLSX, `freeze-table` mechanically preserves actual raw cells, typed values, source locations and hashes; supply reviewed units with repeated `--unit FIELD=UNIT`, then define panels from the task. It never infers scientific meaning. PDF-derived literals are verified with `check-pdf-quote` against actual extracted page text and the evidence is retained.
4. Run `build`. It validates the spec, rereads actual CSV/TSV/XLSX cells, constructs source-cell↔mark indexes, draws with Matplotlib, exports real files, checks containers and performs a semantic rerender.
5. Inspect `figure.png` and `figure_pdf_preview.png` using an actual image/PDF viewing tool. Also inspect the SVG structure and source table. A container pass is not scientific approval.
6. Repair the frozen spec/style when needed and rebuild. Do not patch a visible number only in the SVG.
7. Record the actual visual review with `review`, run one `lookup` in each direction as a spot check, then run `verify`.
8. Re-read `result.json` and the task contract. All referenced paths must exist; open uncertainties and exclusions must remain visible. Only `verify` after a current visual review should produce final `status:"ok"`.

## Source-data and style revisions

For any data update:

1. Preserve the previous spec and output hashes under `/app/work`; never modify `/input`.
2. Re-read the changed actual source cell and update its source SHA-256, raw literal, typed value, unit and status in a new spec.
3. Run `diff-spec` with repeated `--allow-cell TABLE|ROW|FIELD` for each authorized data change. Unauthorized changes fail.
4. Rebuild from the new frozen spec. This regenerates mapping indexes, geometry and all exports together.
5. Compare before/after source maps and rendered figures, inspect the new previews, record a new visual review, and rerun `verify`.
6. Keep both spec hashes and the actual change log. Do not claim that a changed chart is identical to the previous version.

For a style-only change to a generated chart, edit only visual fields in a new spec, rebuild, and record the changed paths with `diff-spec`. For a supplied original SVG, use the conservative `edit-svg` path described in `SKILL.md`; it never authorizes source-data geometry changes.

For a generate-then-edit workorder, keep the original `figure.svg`, mappings, build evidence and `review.json`; write the edited SVG and `review_edited.json` separately. `finalize-edit` requires both current reviews when the generated original is part of the delivery and appends edit evidence instead of replacing generation evidence. Array-type editable-source contract fields contain both the original and edited SVG.

## Scientific and visual review

Compare at least one mark per series and every extreme/zero/error-bearing mark against the actual source. Then check:

- **Scientific entities:** gene/protein/species/compound and condition names are verbatim, with capitalization, Greek letters and subscripts preserved as supported by the renderer.
- **Spatial/category relations:** panel assignment, category order, line ordering, grouped-bar offsets and heatmap row/column mapping agree with the source.
- **Data encoding:** bar heights/baselines, point positions, line order, color values, band bounds and error endpoints use the intended frozen fields. Zero is plotted; missing is not zero.
- **Axes/units/errors:** scale type, domain, tick units/multipliers, error-bar direction and supplied SD/SEM/CI meaning agree with the evidence. No new significance test is performed.
- **Legends/annotations:** each series label, color, marker, dash and hatch agrees with its series; sample size and significance annotations have source locators; no label is clipped, overlapping or garbled.
- **Editable source/exports:** SVG text remains editable; data/layer IDs are present; no raster screenshot substitutes for a vector chart; PNG dimensions/DPI and PDF page/render are usable at the requested target.

`render_info.json` reports actual font files, visible-character coverage, renderer warnings, text extents and tick collisions. `export_checks.json` records file signatures, hashes, dimensions, DPI, PDF structure and the independent `pdftoppm` page preview. These checks do not establish scientific truth, statistical validity, aesthetic quality or journal compliance.

## Honest result states

- `ok`: requested work and exports exist; source/mapping/export/rerender checks pass; current visual review is recorded; remaining limitations are disclosed.
- `partial`: a usable artifact or audit exists, but some requested work, evidence, export or review is unresolved. Identify exactly what is missing.
- `input_error`: required case/task input is absent or unreadable. No scientific result is claimed.

Do not invent a baseline, elapsed-time improvement, whiteboard, comparison run, human approval, test score or evaluation log. Only the platform supplies the fixed cases and comparison. If an actual same-input comparison was not run, do not quantify a gain.

## Dependencies and boundaries

- Python 3.10+; Matplotlib and NumPy are required for `build` and are used only when actually importable.
- `openpyxl` is optional and needed only for automatic XLSX rereads.
- `pdftoppm` is optional but required for an independent PDF-page preview. If unavailable, retain the PDF and disclose that preview limitation rather than creating a placeholder.
- Final-SVG rendering after `edit-svg` discovers CairoSVG, `rsvg-convert`, Inkscape, or LibreOffice plus `pdftoppm`. Actual renderer and commands are recorded. No network installation is performed at runtime.
- PDF text/page tools listed in `environment/resources.yaml` may be used when actually available. Always reconcile extracted text with rendered pages.
- The builder supports the documented common chart types and one x/y scale per panel. Dual axes, arbitrary path diagrams, automatic OCR/digitization, CMYK certification and journal-specific preflight are not claimed. Build separate panels or disclose unsupported work.
- Box/violin/histogram displays use supplied raw observations and Matplotlib's descriptive aggregation. The Skill does not choose inferential methods, compute significance or replace source uncertainty.
- Structural validators detect consistency and file-format errors, not whether the underlying scientific interpretation is correct. Native agent/LLM scientific judgement and rendered-image review remain required.

## Reuse and independent reproduction

The output includes frozen `chart_spec.json`, `chart_data.json`, `mapping.json`, `style.json`, a self-contained `plot_chart.py` plus `scripts/chartkit.py`, human-readable `source_map.md`, source/export/version/change records and real previews. Run the delivered entry point into a new output directory with the original inputs available. If original inputs are intentionally unavailable, `--no-source-audit` is an explicitly degraded reproduction, not a source-verified rerun.
