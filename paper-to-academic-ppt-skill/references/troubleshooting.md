# Troubleshooting and failure handling

Work from the specific error and the actual files. Do not retry an unchanged failing strategy more than twice. Save the last valid artifact and update uncertainty/change records with what actually happened.

## Dependency and tool failures

| Symptom | Diagnosis/action | Honest output state |
|---|---|---|
| `python-pptx` or Pillow missing | Run `check_runtime.py`; install pinned packages if network/install permission exists; otherwise record exact missing dependency | Do not claim a built deck or inspected contact sheet if it was not produced |
| `pymupdf` missing | Install the pinned package when permitted for indexing/source rendering. For final deck PNG export only, `render_deck.py` can use actual Poppler `pdftoppm` and verify page count with `pdfinfo` | Record the real fallback engine; if no actual PDF-to-PNG engine works, required previews remain missing |
| `soffice` and `libreoffice` absent | Locate the case's declared `office-renderer` in `environment/resources.yaml`; do not assume a command name | Editable artifacts may be partial; required PDF/PNG are explicitly missing |
| Renderer hangs or crashes | Inspect `rendered/render_manifest.json` and actual exit code/time; avoid concurrent LibreOffice profiles; reduce only unnecessary rendering load | Old previews do not prove the current PPTX renders; rerender after a real fix |
| OCR executable/resource absent | Check resources.yaml and `check_runtime.py`; retain source page renders for inspection | Mark low-text/unread pages and unsupported claims; do not invent OCR text |
| Network unavailable | All essential scripts are local; source materials must come from `/input`; package install/special services may be unavailable | Report unavailable dependency rather than pretending a service ran |

## PDF extraction and scientific evidence

### Encrypted or damaged PDF

`paper_index.py index` returns exit code 3 and `index_error.json` with `error=encrypted_pdf` for a password-protected file. It does not silently return an empty paper.

- If the case explicitly supplies a legitimate decrypted artifact or password workflow, use that actual resource and record the method without exposing any secret.
- Otherwise retain source identity and failure record; only produce claims from other genuinely provided materials.
- Without readable primary evidence, do not reconstruct the paper from title/domain knowledge. A full academic deck cannot be marked complete.

### Scanned pages or images of equations

Low-text pages are listed in `low_text_pages_requiring_visual_or_ocr`. Render the page, use declared OCR if available, and verify labels visually. Formula image ≠ machine-readable formula: preserve a faithful crop when necessary, distinguish visual transcription/OCR from PDF text, and do not invent equation LaTeX or numeric values. If undecipherable, remove the dependent claim or mark the deliverable partial.

### Figure/table cannot be extracted

Embedded raster inventory is not a complete figure inventory; vector figures may have no image entry. Use `render`, inspect, then `crop`. Retain axes/legends/panels. A caption candidate is only a locator candidate until seen on the page.

### Exact quote mismatch

Open `paper_index/text/page_XXXX.txt` and verify source/page first. Normalization handles whitespace, ligatures, minus variants and line-break hyphenation, not paraphrase. Replace a mismatched quote with a genuinely contiguous passage from that page; if no such support exists, narrow/delete the statement. Do not disable quote validation.

### Figure number mismatch or wrong ownership

Return to rendered source pages and locate the actual caption. Check prior-work/result attribution and figure vs supplemental figure numbering. A same-page textual reference to “Fig. 3” is not proof that the adjacent crop is Fig. 3. Record panel and source explicitly. Correct the claim and image together, then rerender.

## Template and edit problems

### `.ppt` or `.potx` cannot be opened by python-pptx

These are not interchangeable with `.pptx`. If LibreOffice is available, convert a copy into `/app/work/base_conversion/` using the actual office renderer, then inspect and render the converted PPTX. Record the conversion in the template/version/change records and compare visual structure. Do not rename the extension as a conversion. If conversion fails, keep partial status and use only other case-authorized templates.

### Ambiguous existing sample slides

The builder rejects `append` when a template already contains slides and no explicit sample-slide decision exists. Inspect `task.md` and `deck_inspection.json`:

- If these are a starting deck to adapt, set `starting_deck` and use `update` / `retain`.
- If they are explicitly removable samples and only the master/layout family is needed, set `discard_template_sample_slides=true` and explain the removal.
- If they are valid required content, never discard them just to reach a simpler build.

### Insufficient or unsuitable placeholders

Select another **actual** layout with appropriate title/body/footer geometry. A slide text box inside the usable content area is better than covering template header/footer art or altering the master. The builder checks slide/layout/master footer zones; when inspection shows a special collision, set page-level `source_note_top_inches` to an actually free location and rerender. Recheck old non-placeholder objects on updated starting slides. If no layout supports the required content within typography limits, revise content density/crop rather than erase the template identity.

### Long title, dense bullets or large table

Shorten a topic title into a narrower evidence-backed claim, remove secondary bullets, or split only when hard count allows. For tables, preserve selected source rows only with an explicit “selected rows” label and exact values, or crop the full table at readable resolution. Never summarize away units/conditions or silently change a cell.

### Native table/chart data rejection

Check that `source_id` occurs in a same-page claim's evidence and that the exact quote supports every displayed/stored number. Table rows must match `columns`; each chart series needs one finite numeric value per category. A derived native value needs a calculated claim and complete source-input calculation. Otherwise use the original sourced figure/table image. Save/reopen validation compares actual cells and chart series with the plan; it does not certify axis semantics or visual legibility, which still require rendered-page review.

### Missing fonts/substituted glyphs

`render_manifest.json` records requested typefaces, fontconfig resolution and candidates. Inspect actual PNGs for CJK tofu, bullet replacement, Greek/math glyph errors and line-wrap shifts. A metrically compatible substitute can still be usable, but this is an actual visual judgment. If task permits installing a legitimate supplied font, install and rerender; otherwise document substitution and do not change global template fonts merely to conceal it.

### Slide count overrun

Check cover/agenda/section/sample/retained original pages. Remove only explicit nonrequired redundancy; preserve decisive evidence and limitations. Put removal and reason in the plan/change records. Exact final count is validated both before and after saving.

## Layout and QA warnings

- `possible_text_overflow_estimate`: estimated from real text, font size and shape width; confirm at final render. Edit text/layout instead of simply forcing smaller fonts.
- `possible_shape_overlap`: heuristic on content-bearing shapes; intended image/caption adjacency is not an overlap, but any actual covering/clipping needs repair.
- `evidence_annotation_overlap`: blocking intersection of the named visual-caption and source-note boxes. Restore separate vertical regions and rerender; do not dismiss this as a generic overlap heuristic.
- `numeric_unit_audit`: flags tokens requiring comparison with source; inspect sign/unit/precision/condition. Derived values need a complete calculation entry.
- `font_resolution_visual_check`: common on Linux because Office theme fonts may be substituted; inspect real glyphs and wrapping rather than editing the report to remove the warning.
- `rendered_visual_review`: no credible record that every page was viewed, per-page observations are incomplete, or the review is not bound to the current deck hash. Rerender and review after every deck edit. A stale hash is blocking. If no image viewer exists, keep the limitation; never claim visual verification from object coordinates alone.

Mechanical checks cannot certify scientific correctness, speaker performance, or final appearance. Conversely, do not equate a renderer/font warning with a result-free run: retain the actual complete artifacts and explain the resolved/residual issue precisely.

## Exit codes and logs

| Tool | Typical non-zero meaning | Primary record |
|---|---|---|
| `case_io.py bootstrap` | Required original case/task/contract identity missing | `/app/work/input_manifest.json` |
| `case_io.py finalize` | Missing fields, case ID mismatch, missing declared file, or inconsistent complete status | `/app/work/finalize_errors.json` |
| `paper_index.py index` | 2 missing file, 3 encrypted, 4 extraction failure | `/app/work/paper_index/index_error.json` |
| `build_deck.py` | 3 invalid plan/count/evidence/timing; 4 base/file/library/build failure | `slide_plan_errors.json` or `build_error.json` |
| `render_deck.py` | 3 renderer missing, 4 export failed, 5 PNG export failed | `rendered/render_manifest.json` |
| `validate_outputs.py` | 1 blocking QA failure, 2 validation could not execute | `qa_report.json` |

Always read the current JSON report and its real process error before another attempt. The finalizer's refusal protects against a polished-looking but contract-invalid result; bypassing it is not a repair.

## Salvage rule

At any unrecoverable point:

1. Keep the last actual PPTX/evidence/notes artifacts that were produced.
1. Set `status=partial` if they are useful, otherwise `failed`.
1. Fill all original contract keys possible and identify the rest in `missing_outputs`.
1. State what was not read, not rendered, not viewed, or not verified, with the exact real error.
1. Refresh `result.json` and its artifact inventory. Never create a placeholder PDF/PNG merely to satisfy a file listing.
