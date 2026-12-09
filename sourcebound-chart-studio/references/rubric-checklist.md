# Final review against the public rubric

This is a delivery checklist, not a predicted score. The official fixed cases, baseline and judge remain authoritative. Do not write a numerical estimate into `result.json`.

## Actual effect — 40 points

- **Task completion (15):** Re-read `task.md`, `case.json` and the frozen `output_contract`. Map every requested panel, format, dimension, style and edit to an existing output. Missing requested work keeps the result partial. The chain is actual source → frozen cells → mappings → editable figure → real exports → review.
- **Result correctness (15):** Compare values/marks, categories, series, scales, unit multipliers, error endpoints/meaning, significance annotations, sample sizes and scientific entity spelling with the actual material. `source_audit.json`, `mapping_audit.json` and `geometry.json` support but do not replace this judgement.
- **Result completeness (5):** Cover the six checkpoints: scientific entities; spatial/category relations; data encoding; legends/labels; editable source; export format. Check every panel, tick, unit, legend, supplied annotation and requested file.
- **Verifiability (5):** Deliver source hashes/versions, exact cell locators/raw values, bidirectional `mapping.json`, readable `source_map.md`, delivered plot script, resolved style, renderer commands, export parameters, change log, actual previews and residual limitations. An independent rerun must use these files, not undeclared personal modules.

## Use gain — 25 points

- **Quality gain (15):** The Skill should improve source fidelity, annotation completeness and editability through mandatory frozen cells, source rereads, vector marks, font/layout checks and visual review. Let platform case results demonstrate this; do not self-assert improvement.
- **Efficiency gain (5):** Reuse one spec/build path and deterministic rerender instead of manually redrawing marks. Record actual commands and hashes. No unmeasured time or redraw-count reduction is claimed.
- **Gain verifiability (5):** Only a genuinely executed same-input/same-version/same-export comparison may be reported. Otherwise state that the platform provides the comparison and no local baseline was run.

## Innovation gain — 15 points

- **New capability (5):** Check that bidirectional cell↔mark lookup, exact source reread, vector heatmaps, series-level evidence on Matplotlib collections, font-codepoint coverage and source-preserving SVG edits are actually present in the outputs.
- **Method improvement (5):** The builder generates both indexes from one frozen representation, rejects missing-as-zero and out-of-domain clipping, couples data/style revisions to rebuilds, and separates structural from scientific approval.
- **Innovation evidence (5):** Use `mapping.json`, `source_map.md`, `lookup` results, `source_audit.json`, `rerender_check.json`, `render_info.json`, `export_checks.json` and source/edit hashes as concrete evidence. Do not claim superiority to a tool that was not run.

## Reliable experience — 10 points

- **Invocation/usability (3):** The first command is `init`; then extract, build, inspect, review, verify. Defaults are `/input`, `/app/work`, `/app/output`. The synthetic example is explicitly nonofficial.
- **Stability (4):** `selftest.py` exercises common chart types, multi-panel layout, negative values, real CSV rereads, missing data, contract retention, revisions and renderer behavior. It creates no visual approval. Check its actual exit code and output rather than assuming portability.
- **Failure handling (3):** Missing columns/material, bad JSON, blank/NaN, unknown error meaning, log-scale violations, duplicate categories/cells, domain clipping, long labels, missing glyphs, renderer absence and stale review each produce an explicit error, warning or partial state. Never fabricate a preview or silently repair science.

## Ecosystem contribution — 10 points

- **Documentation (3):** `SKILL.md`, `references/spec-schema.md`, `references/method.md`, this checklist and the labeled synthetic example document inputs, outputs, dependencies, method, applicability, limits and failures.
- **Reusable resources (4):** Reuse the engine, spec schema, style presets, validators, reverse lookup, edit/export commands and synthetic regression suite. Runtime outputs include their own engine copy and frozen inputs for reproduction.
- **Sharing value (3):** The public repository should contain only the Skill and necessary text resources, with a direct directory URL in `GITHUB_URL.txt`. No credentials, official answers, whiteboards, fabricated scores or personal runtime paths belong in the public work.

## Final stop conditions

Do not deliver as `ok` if any of these remains: contract field dropped/renamed; requested chart/panel absent; value/unit/legend/error mismatch; missing cell plotted as zero; text converted to paths or raster-wrapper vector chart; missing required export; absent/stale visual review; unresolved source hash mismatch; invented evidence, comparison or score.
