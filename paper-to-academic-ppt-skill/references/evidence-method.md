# Evidence and claim method

## Typed chain: source → claim → slide object → rendered page

Every content page must be reviewable in both directions:

- Forward: original source and exact locator → atomic claim → visible bullet/title/visual and notes → rendered page.
- Backward: rendered page → plan slide ID → claim ID → original quote/figure coordinates → source hash.

This chain does not make a claim scientifically true; it makes an incorrect or overextended claim discoverable.

## Source identity and locators

`source_path` is always the **original** PDF/material, never the exported crop. `source_sha256` protects against silent file replacement. Use:

- `pdf_page`: 1-based physical page in the PDF viewer;
- `printed_page`: the paper's printed page label, when present;
- `section`: actual section title/number if available;
- `locator`: verified Figure/Table/Equation/Section plus panel, such as the paper's own numbering;
- `bbox_points`: crop coordinates in PDF points when useful for replay;
- `exact_quote`: verbatim supporting text copied from the corresponding source page;
- `extraction`: `pdf_text`, `pdftotext`, `ocr`, `visual_transcription`, `plain_text`, or `manual_material_reading`;
- `support`: `direct`, `caption_only`, `figure_pixels`, or `section_summary`.

Do not confuse physical and printed page numbers. If both exist, storing both is cheaper than correcting every citation later.

## Exact quote rules

Copy a short contiguous passage from the indexed page, normally one to three sentences. It may be a real caption when the claim is limited to what that caption states. Use the source's wording, not a quotation synthesized from memory.

`validate_outputs.py` normalizes whitespace, line-break hyphenation, common ligatures, NBSP and Unicode minus signs. It still expects the same characters otherwise. Normalization is not permission to paraphrase inside `exact_quote`.

When text is embedded only in an image:

1. Render and inspect the original at adequate resolution.
2. Use the declared OCR tool if available and retain its actual output.
3. Mark `extraction=ocr` and record residual recognition uncertainty.
4. If labels cannot be resolved, do not invent values or formula contents; narrow the claim or omit the derived number.

A failed OCR pass or a visually unreadable equation is not evidence for a guessed LaTeX expression.

## Claim classes and allowed wording

| Claim class | Required evidence | Wording/discipline |
|---|---|---|
| Direct observation/result | Body sentence, real table/figure with conditions | Preserve scope, conditions, metric and comparison group |
| Method mechanism | Method paragraph/equation/algorithm or method figure | Keep assumptions and operation order; do not infer unmentioned modules |
| Caption-supported description | Actual figure/table caption | State only what the caption licenses; do not invent trend significance |
| Calculated value | Source operands plus explicit `calculation` | Keep precision justified by source; cross-check % vs percentage points |
| Agent interpretation | One or more evidence entries plus `transformation=interpretation` | Use measured wording such as “This suggests…” and disclose alternatives |
| Uncertain/unresolved | Best available source and a named gap | State what cannot be determined; do not turn missing evidence into a negative result |

If a caption and body disagree, stop and resolve with the original figure/context. Do not select whichever sounds stronger.

## Numeric/unit preservation

For every observed or derived value, verify:

- sign and exponent;
- exact digits/precision retained by the source;
- unit and normalization (per sample, per area, per atom, relative/absolute, etc.);
- denominator/sample size and experimental/computational condition;
- comparison direction and baseline;
- uncertainty type (SD/SEM/CI/error bar) and multiple-testing scope when stated;
- percentage vs percentage-point difference, and log vs linear scales.

Use the paper's original units whenever possible. Unit conversion or a new ratio is a calculated transformation, not verbatim extraction. In `calculation`, name the operands, their values/units/sources, operation and any rounding.

The numeric audit flags statement tokens absent from attached quotes. A derived token must have `transformation=calculated` or `interpretation`; a textual numeric token that cannot be matched requires an actual source check. The regex is a review aid, not a unit-semantics engine.

## Visual evidence fidelity

1. Verify the figure/panel number and caption **on the rendered source page**, not only on an extracted caption candidate.
2. Prefer a faithful crop from the primary paper over a regenerated illustration.
3. Keep axes, units, legends, panel letters and necessary experimental conditions. When a panel is cropped out of a multi-panel figure, state its panel identity in the slide caption.
4. Retain the original caption in the crop if it is essential; otherwise keep the image tight and put a concise source caption below. Do not display the same caption twice.
5. Declare `visual.role` explicitly. A schematic illustrates a proposed mechanism; it is not direct experimental evidence. A schematically drawn predicted curve is not a measured curve.
6. Bind `visual.source_id` to a same-page claim evidence entry. A beautiful image without that link is not admissible source evidence.
7. Do not stretch images to fill a box; the builder fits by aspect ratio. Do not crop away contradictory conditions or error bars merely to improve composition.

When a crop cannot be extracted faithfully, retain the source page reference and write a text-only page with an explicit limitation, or use another genuine source. Never substitute a fabricated figure.

## Ownership and attribution

Keep explicit boundaries among:

- this paper's authors' actual result;
- cited prior work;
- benchmark/reference/baseline values;
- model prediction vs measurement;
- simulated vs physical experiment;
- Agent synthesis for explaining relationships.

An attribution cue must remain with the claim, not only in general notes. If a page combines results from two sources, each bullet/evidence row identifies its own source; do not use one footer to imply both are the present paper's work.

## Uncertainty is substantive

A page limitation might cover sample size, distribution shift, fixed conditions, assumed model structure, surrogate targets, external baseline mismatch, OCR uncertainty or unavailable supplementary evidence. Do not append generic phrases such as “more research is needed” as a substitute.

`uncertainty: []` means no additional run/page uncertainty was recorded, not that the research is limitation-free. Paper limitations still belong in the narrative and corresponding slide. If a required source cannot be accessed, state that particular gap and its effect on the deck; never describe the paper's unobserved content as definitely absent.

## Reviewer replay

A reviewer should be able to select any row in `evidence_map.csv`, open the source path to `pdf_page`, find `locator` and `exact_quote`, and understand why `statement` has its stated strength. The visual/crop sidecar, notes, PPTX slide ID and PNG link complete the replay path. Fields that were not actually established must remain explicit unknowns rather than invented metadata.
