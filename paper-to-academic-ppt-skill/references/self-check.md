# Development self-check scope

本记录描述开发环境中实际执行的合成输入/异常分支测试，不是正式案例成绩、基础 Agent 对照、运行日志替代品或科学结论。固定三案例与增益评测由平台执行，本提交不附带其答案。

## Verified development environment

- Linux sandbox, Python 3.12.4
- `python-pptx 1.0.2`
- `PyMuPDF 1.26.7`
- `Pillow 12.2.0`
- LibreOffice 24.2.7.2 (headless)
- Poppler `pdftotext` / `pdftoppm`, fontconfig (`fc-match`, `fc-list`)
- Playground CLI 0.1.61

The evaluation runtime must still run `check_runtime.py`; installed state is not inferred from this development record.

## Tests actually executed

### Minimal synthetic end-to-end invocation

Input: two non-scientific toy slides from `examples/minimal/source.md`, with `example_only=true` throughout.

- Real editable PPTX built, reopened and exported through LibreOffice to two PDF pages and two PNGs.
- Embedded/separate notes, evidence map, page verification standard, change/version records produced.
- Both real pages were actually image-inspected through the contact sheet.
- Original contract fields and case ID were present in final `result.json`.
- QA completed with explicit warnings: no external template in the toy example; theme-typeface substitution candidates recorded by fontconfig.
- Final inventory paths, sizes and SHA-256 values were recomputed and checked against final files.

### Synthetic PDF, source crop, and template layout

Input: local four-page PDF with visible synthetic/test-only text, a drawn test figure and one low-text page; a real blank PPTX master/layout family.

- Per-page text, blocks, candidate captions and source hash indexed; low-text page 4 identified.
- Page 2 rendered and cropped with a sidecar storing source hash, physical PDF page and PDF-point bounds.
- A one-slide two-column deck was generated on the supplied template, with original figure crop, numeric source quote, page locators and embedded notes.
- PDF/PNG render matched the current PPTX hash; real page was image-inspected for numeric/unit visibility, clipping, source footer and aspect ratio.
- The image inspection also recorded a real presentation issue: the crop retained an original caption while the plan added a second short caption. The method documentation now tells the Agent not to duplicate a retained caption.

### Starting-deck update/retain behavior

Input: actual two-page starting PPTX with editable title/body placeholders.

- One original page was updated and the other explicitly retained; total count remained two.
- Actual master and layout counts were unchanged; embedded notes and real PDF/PNGs were checked.
- This is a technical branch test, not evidence that arbitrary complex templates are visually preserved without inspection.

### Required failure behavior

- Password-protected synthetic PDF: indexing returned exit code 3 and an `encrypted_pdf` error record, not an invented text layer.
- Template containing an unauthorized sample slide: append was refused with exit code 4 and an explicit ambiguity message.
- Payload missing `evidence_map` from the original contract: finalization returned exit code 3 and identified the missing field instead of overwriting the partial result as complete.
- Deliberately unresolved source path in an early PDF fixture: `evidence_integrity` failed and identified the exact missing source file. After correcting the path, validation passed its evidence checks.
- Initial two-column geometry used floating-point EMU values and raised `TypeError`. The builder was changed to convert computed widths/positions to integers; the same template/crop/render path then succeeded.
- A retained/update fixture initially lacked a transition on a non-final page. The plan validator rejected it; supplying the actual dependency transition fixed the test plan.

### Evidence precheck, style inheritance, and measured-state regression

- `--evidence-only` passed independently of PPTX construction for both the plain-text and synthetic-PDF plans. Synthetic positive numeric/unit tokens were matched; an intentionally different unit in a visible title produced a `requires_manual_numeric_check` finding.
- The default OOXML title/body style resolver returned 44 pt / 32 pt in the actual default master. Clean rebuilds then retained those levels; actual image review found no clipping despite conservative title-height warnings. The PDF fixture's long title was shortened to an evidence-equivalent statement rather than hiding the issue with font shrinkage.
- A fresh startup partial result retained all original contract fields. In the subsequent final result, `run_metrics` contained actual wall/renderer measurements, source hashes and slide count, while model requests and post-delivery human edits stayed `null` rather than being guessed. Final file inventory hashes were all verified.
- Static package inspection caught two import-generated `__pycache__/*.pyc` files; those generated caches alone were removed and the package was re-inventoried. No binary PPTX/PDF/PNG test output is included in the Skill resources.

### v1.4.0 changes and regression

- Restored the v1.2.0 strict exact-quote replay and explicit original-contract handling; v1.3.0's token-coverage quote tolerance and descriptive-name contract autofill are not present. This is a conservative design reversal, not a claim that either change independently caused a platform score change.
- Added `native_visuals.py` for native tables and column/bar/line/area/pie categorical charts from explicit source-bound values. The generic implementation was adapted from the user's public `academic-slide-evidence` resource under its retained MIT license. No other task's cases or answers were used.
- A two-slide synthetic native-object fixture produced one chart XML part, one embedded workbook and one native table. Reopening the PPTX and comparing every cell/series against the plan passed on both the no-template synthetic example and an actual synthetic template with one master/11 layouts. LibreOffice produced two PDF pages and two PNGs through `pdftoppm`; both final full-size PNGs were viewed.
- The first native-object render visibly exposed caption/source-note overlap. The cause was `add_source_note()` returning its bottom while layout treated it as the content ceiling. The function now returns the safe boundary above the source box. Re-render showed disjoint annotations; the old deck is rejected by the new blocking `evidence_annotation_overlap` check.
- Native-data negative controls passed: a chart value `99.9` absent from the bound quote failed `evidence_integrity`; a row with the wrong number of cells was rejected with a precise error; nonfinite data/out-of-range font sizes are rejected. Derived native values require a calculated claim and explicit calculation, with a recomputation warning.
- Visual review v2 requires the current deck SHA-256 and one distinct observation per page for a pass. The actually viewed two-page fixture passed; replacing its hash with 64 zeroes caused blocking `rendered_visual_review` failure.
- The render fallback uses real Poppler `pdftoppm` when PyMuPDF is absent and checks its page count independently with `pdfinfo`. In a fresh temporary dependency target containing `python-pptx 1.0.2` and Pillow 13.0.0 but no PyMuPDF, the minimal (`result=complete`), synthetic PDF/template and starting-deck update/retain pipelines all reached `pass_with_warnings` with no failed checks. The PDF page-count QA check used `pdfinfo_in_render_manifest`, not an assumed count.
- Re-ran strict quote and figure/table controls: lowercasing the exact quote caused blocking `evidence_integrity`; visible `Figure 1` matched the index; injected `Fig 9` produced the documented `evidence_manual_review` warning naming the missing figure. The template sample-slide guard still refused unauthorized append.

### v1.2.0 changes

- Added `scripts/run_pipeline.py`, a one-command orchestrator for bootstrap → evidence precheck → build → render → full QA → finalize, aimed at letting a 64-request/900 s harness finish every case. It chooses `status=complete` only when the deck built, the real render produced `rendered/presentation.pdf`, QA reached `pass`/`pass_with_warnings` and all contract fields are present; otherwise it finalizes `partial` with exact `missing_outputs`.
- Verified the pipeline end-to-end on the minimal example (result `complete`, inventory finalized) and on the synthetic PDF/template fixture with a paper index (build + render + full QA all exit 0). The PDF fixture lacks an `/input` case, so its finalize is expected to stop with "run bootstrap first", which the pipeline records honestly.
- Added a figure/table cross-reference audit in `validate_outputs.py`: every `Fig N`/`Table N` mentioned in a slide title, takeaway, bullet or claim statement is compared with the caption numbers the paper index actually located; a reference with no matching indexed caption is reported as a manual-review warning (not a hard fail, since caption extraction can miss one). Verified positive (existing Figure 1 / Table 1 → no warning) and negative (injected `Fig 9` → flagged) cases, and fixed the `load_paper_indices` wrapper unwrap so the audit reads `record["data"]`.
- No behaviour change to the individual build/render/finalize scripts in v1.2.0.

### v1.1.0 changes

- SKILL.md frontmatter description was flattened to a single line to match the DeepSeek Harness skill convention; the `name`/`description` pair stays valid YAML and the skill-creator check still passes.
- A compact "Deterministic run order" block was added at the top so a budget-limited harness (64 requests / 900 s) can follow the minimal path and still finalize a contract-faithful `result.json` on any early failure.
- No script behaviour changed in v1.1.0; the scripts and their real regression results from v1.0.0 remain valid. The minimal/PDF/starting-deck end-to-end tests are re-run before packaging.

## What was not established by these tests

- No organizer-fixed case, starting scientific material, whiteboard or hidden rubric was accessed.
- No DeepSeek Harness quality score, baseline improvement, end-to-end time gain, score above any threshold, or percentage of reduced manual edits is claimed.
- No formal evaluation log is included as a Skill resource. Raw development actions and tool outcomes are preserved separately for the submission trace, with credentials excluded.
- General font portability, complex grouped artwork preservation, Chinese OCR and malformed real-world PDF handling are not exhaustively certified. They must be checked on each actual runtime input.

## Maintenance guidance

For subsequent changes, run Python compilation, every script's `--help`, the synthetic minimal invocation, real image inspection, a template/start-deck branch, encrypted-PDF handling and a contract-missing-field refusal. Before packaging, reject binary files, symlinks, non-UTF-8 resources, caches, credentials and sandbox-specific paths. Respect the Harbor limits of at most 50 UTF-8 text files, 500 KB per file and 2 MB total.
