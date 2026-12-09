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

## What was not established by these tests

- No organizer-fixed case, starting scientific material, whiteboard or hidden rubric was accessed.
- No DeepSeek Harness quality score, baseline improvement, end-to-end time gain, score above any threshold, or percentage of reduced manual edits is claimed.
- No formal evaluation log is included as a Skill resource. Raw development actions and tool outcomes are preserved separately for the submission trace, with credentials excluded.
- General font portability, complex grouped artwork preservation, Chinese OCR and malformed real-world PDF handling are not exhaustively certified. They must be checked on each actual runtime input.

## Maintenance guidance

For subsequent changes, run Python compilation, every script's `--help`, the synthetic minimal invocation, real image inspection, a template/start-deck branch, encrypted-PDF handling and a contract-missing-field refusal. Before packaging, reject binary files, symlinks, non-UTF-8 resources, caches, credentials and sandbox-specific paths. Respect the Harbor limits of at most 50 UTF-8 text files, 500 KB per file and 2 MB total.
