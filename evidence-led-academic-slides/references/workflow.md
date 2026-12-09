# Scientific slide workflow

## Input authority and routing

Task instructions and the actual files govern. In precedence order, read the case-specific `task.md`, `case.json`, `slide-workorder.json`, `material.json`, supplied decks/templates and source documents. Resolve conflicts explicitly; do not infer a scientific domain or fact from a filename.

Use `generate` when a new narrative deck is requested. Use `edit` when an existing deck receives bounded changes. Use `adapt` when the starting deck supplies required source material or slides but the work order requests a new audience, order or full narrative. In `adapt`, preserve required source objects and record new slide order; do not claim untouched-page preservation for pages intentionally changed.

## Generation and adaptation

1. Inventory all files and hashes. Inspect the work order's exact mode, total slide count, audience, time, language, required sections, preservation rules and output contract. Inspect actual template layouts and placeholders.
2. Extract source text page-wise. Read every task-designated evidence section, figure/table caption and limitation, not only the abstract. Review original pages when extraction is garbled or a visual carries information.
3. Build a source ledger before writing slides: research question; method and conditions; each main result with exact values and units; negative results; limitations; conclusion scope. Link each ledger item to a locator and verbatim excerpt.
4. Allocate slides by audience and time. The default arc is question → gap/objective → method → results in causal or comparison order → limitations → bounded conclusion. A review uses taxonomy and comparative evidence instead of pretending to have new experiments. Theory uses assumptions, derivation logic, predictions and checks instead of fictitious experiments.
5. Give every page one claim and one role. Prefer a result figure or native data table over repeated prose. Use short visible bullets and put derivation, conditions, transitions and source details in speaker notes. A statement title should survive on its own when the bullets are removed.
6. Preserve source qualifiers, unfavorable findings and uncertainty. Do not average, round, normalize, infer statistics or turn correlations into causes. Quote original figures unless complete underlying values, units and visual semantics are available for a redraw. Native chart creation is permitted only from explicit data values and must retain the raw-value mapping.
7. Fit exact slide count by content selection: cut duplicated background, merge minor results, move detail to notes or an appendix only if appendices are allowed, or shorten language. Do not solve overflow by reducing text below readable size, removing evidence or silently dropping pages.
8. Assemble into the real template. Use its master/layouts, dimensions, theme, placeholder geometry and footer conventions. Never replace the template with a default deck. Do not modify master/layout parts. Use slide-level placeholders for text and contain-fit source visuals.
9. Embed notes and create the content map before rendering. Save an initial coherent version early, then improve in place with version records.
10. Export the exact PPTX to PDF and PNG. Inspect all slides in a contact sheet and inspect dense/figure slides individually. Recheck titles, numeric tokens, captions, labels, units, line breaks, fonts, clipping and source footers. If a change is made, rerender the changed delivery file; an earlier preview is not evidence for a later deck.

## Local editing

Use `/app/work/ops.json`; the original deck is read-only. Supported operations:

- `replace_text`: requires `slide`, `shape` (shape name or numeric placeholder idx), `expected`, `replacement`. Replaces at the target only and rejects missing or multiple matches unless `replace_all: true` is explicitly set for that shape.
- `set_text`: requires `slide`, `shape`, `text`. Replaces an entire text frame; use only when whole-frame replacement is intended.
- `append_bullets`: requires `slide`, `shape`, `bullets`. Appends native paragraphs and preserves existing text.
- `set_notes`: requires `slide`, `text`; `mode` is `replace` or `append`.
- `add_textbox`: requires `slide`, `text`, `bounds`; `font_size` is optional. Use for slide-level additions only.
- `add_image`: requires `slide`, `path`, `bounds`; `caption` and `alt_text` are optional. Uses contain-fit unless `crop: true` is explicitly requested and reviewed.
- `replace_image`: requires `slide`, `shape`, `path`. Preserves the old object's region while contain-fitting the replacement.
- `add_slide`: requires a one-based `position`, `layout_index` or `layout_name`; optional `title`, `bullets`, `notes`.
- `delete_slide`: requires `slide` and `expected_title` as a guard.
- `move_slide`: requires `from` and `to` positions.

Each operation can carry `reason` and `change_id`. Record every addition and deletion in the final content map. After editing, raw bytes of non-target original slide XML and master/layout/theme parts are restored where package consistency permits, then compared with the source. A mismatch is an error, not something to describe away. Reordering or deleting changes `presentation.xml`, so compare both part identity and final slide position.

For complex work orders not representable by these operations, write a small case-specific OOXML/python-pptx transformation under `/app/work`, run it atomically on a copy, and run the same preservation, evidence, rendering and audit gates. Do not weaken a requested operation just to fit the helper.

## Revision records

For each revision, append a JSON object to `change-records.jsonl` with UTC timestamp, revision ID, reason, changed slide numbers, changed objects, evidence changes, source/output hashes, validation result and rollback path. Use `diff_decks.py` to produce page-level text/notes/layout/raw-hash comparisons. Keep versions under `/app/work/versions`; the only delivery pointer is `/app/output/presentation.pptx`.

## Completion conditions

The delivery is complete only when all of these are true:

- Requested mode, slide count, order, audience, language and duration are satisfied.
- PPTX opens as a valid ZIP/OOXML deck, remains editable and uses the supplied master/layout/theme.
- Each slide has its required role, claim, actual embedded notes and source mapping.
- Every displayed number, chart/table value, figure caption and source number is supported verbatim by relevant evidence.
- Required figures are real source figures or explicitly data-bound native reconstructions; no placeholders or fabricated curves remain.
- Final PDF and all PNG previews come from the final PPTX and have matching page counts.
- No unresolved clipping, unreadable text, font substitution with layout impact, image crop or placeholder remains.
- Structural, preservation, evidence, rendering and final-contract audits pass.
- Any unresolved nonblocking limits are accurately represented in `status`, `exceptions` and `uncertainty`.
