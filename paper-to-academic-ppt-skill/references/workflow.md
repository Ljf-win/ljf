# Runtime workflow and narrative design

This is a deterministic execution guide, not an answer template. Every scientific choice must be derived from the current case.

## Budget checkpoints (900 seconds, at most 64 model requests)

Produce useful files at each checkpoint. These are allocation bounds, not claimed timing measurements.

| Wall-clock target | Required recoverable state | Main risk to avoid |
|---|---|---|
| 0–60 s | `runtime.json`, `input_manifest.json`, startup `result.json`, deck inspection | Reading generic Skill text while ignoring actual case constraints |
| 60–220 s | Paper text/block/caption indexes, selected source-page renders, `narrative.md` | Treating captions or abstract fragments as the complete contribution |
| 220–400 s | Complete `slide_plan.json`, `evidence_precheck.json`, evidence and notes for every required page | Spending one model call per slide or drafting prose before evidence |
| 400–500 s | First complete editable PPTX and text evidence artifacts | Refining wording before a recoverable deck exists |
| 500–650 s | First real PDF and every PNG preview | Assuming a zero renderer exit means no clipping |
| 650–790 s | Evidence repairs followed by layout repairs, updated render/QA | Repeated whole-deck rewrites or unsupported new claims |
| 790–850 s | Original-contract projection, final-result validation, final inventory | A valid PPTX but stale/invalid result.json |
| Last 50 s | Freeze; record any unresolved limitation honestly | Starting a new design or deleting the last valid version |

Use deterministic scripts for extraction, XML construction, file inventory, hashes and rendering. Use model requests to read several related source pages together, decide the contribution hierarchy, and resolve actual QA reports. Do not repeatedly request progress summaries.

## Hard-constraint ledger

Before writing `narrative.md`, make a compact ledger in the work directory:

```text
case_id                 exact original value, never inferred from a filename
primary_sources         actual source paths and SHA-256 from input_manifest
output_contract          exact field names/types, including variant spellings
base_deck               template vs starting deck; sample-slide rule
slide_count              exact final count, including cover/outline/section pages
audience/language        explicit wording from task.md
 time budget             minutes and per-page allocation
required_aspects         task-defined items, not guessed generic headings
required_files           names and formats, with real render expectations
source/uncertainty      verbatim-source, allowed-inference and limitation rules
```

Resolve any conflict explicitly using the case's own precedence. The official runtime contract and original task take priority over generic Skill defaults. Never silently choose a more convenient slide count, template, or output field.

## Contribution-driven narrative, not section compression

### A. Read for decisions

1. **Research question:** identify the unresolved problem and the condition under which it matters.
2. **Own contribution:** locate the authors' explicit contribution, design, dataset, proof, experiment, or analysis; do not promote cited prior work into an own result.
3. **Method chain:** reconstruct inputs → assumptions/operations → outputs → evaluation. A method diagram should answer how the study could possibly establish its claim.
4. **Decisive evidence:** for each claimed contribution, select the figure/table/argument that most directly tests it. Prefer a few decisive sources over many weakly related panels.
5. **Discussion boundary:** distinguish what the data demonstrate from the authors' interpretation, speculation, or future work. Record named limitations and conditions.

Write `narrative.md` with this reusable, source-neutral structure:

```markdown
# Run-specific narrative
- Research problem (one sentence): ...
- Own solution/contribution (one sentence): ...
- Claim–evidence pairs (ordered by contribution, not paper pagination):
  1. Claim: ...
     Source support: actual PDF page / locator / short exact quote
     Why decisive: ...
     Boundary: ...
- Required methodological bridge: ...
- Bounded conclusion: ...
- Candidate pages to omit and why their evidence is secondary: ...
```

If three contributions cannot be supported independently, narrow them. Do not manufacture a “three-part contribution” merely because a template has three boxes.

### B. Allocate pages by argument function

Use the frozen slide count first. The following functions are candidates, not a new required count:

- **Cover:** paper title, authors/venue if present, presenter only if supplied, complete short paper citation; no unsupported result teaser.
- **Problem and gap:** what cannot be explained/solved by the starting condition; often ends with the precise research question.
- **Own approach:** the mechanism or designed procedure that addresses that question; include only assumptions needed to understand the evidence.
- **Evidence pages:** one claim per page; a result title states the supported relation/comparison rather than “Experimental results”.
- **Synthesis/limitations:** what the combined evidence licenses, and the strongest remaining qualification.
- **Conclusion:** answer the original question using the same scope as the paper; future work remains distinct from completed contribution.

Do not automatically consume a page for outline, related work, acknowledgements, or generic future prospects when count is tight. If they are explicitly required, reduce lower-value background rather than dropping decisive evidence or limitations.

### C. Adapt density to the audience

For domain experts, define only nonstandard notation and prioritize assumptions/comparisons/ablations. For a broader scientific audience, first establish what the measured/computed quantities mean and why the comparison is fair. For decision-makers, retain quantitative effect and uncertainty while reducing implementation trivia. These are attention allocations, not permission to change the source's scoped claims.

A readable default is one takeaway, 3–5 short bullets, and one real figure/table per evidence page. This is a density heuristic, not a reason to omit a required condition. Rework a crowded page by selecting a stronger claim or splitting only if the hard count permits.

## Template and starting-deck strategy

1. Use `inspect_deck.py` on the actual base; record slide dimensions, layouts, placeholder indices/types, existing titles, notes and object boxes.
2. Render the starting deck when its visual state matters. Opening the object model does not reveal every grouped background shape or font issue.
3. Choose a layout by actual placeholder geometry, title/footer position and visual inspection—not only names such as “Content”.
4. For each original slide:
   - `retain` only when its scientific content, evidence note, layout and notes are already correct and mapped in the new plan;
   - `update` when its claim/evidence/layout needs revision but its master/layout remains appropriate;
   - `append` only for an additional page permitted by the fixed count and base-deck rules.
5. Do not remove pre-existing template sample slides unless task semantics and inspection support that removal. `build_deck.py` refuses ambiguous deletion.
6. On update, keep background art, footer/date/slide-number placeholders and non-placeholder structures unless an explicit, documented change is needed. Recheck for old text boxes now overlapping the new body.

The builder inherits theme fonts/master colors and resolves the actual master title/body/other text styles instead of assuming fixed 28/20 pt defaults. Omit font-size overrides to retain that hierarchy; use page-level `title_font_size` / `body_font_size` only as a documented layout adaptation within the case rules, never by shrinking below 18 pt to hide excessive text. Any manual OOXML edit outside this path must be independently reopened and rendered.

## Speaker-note design

Each note has four distinct duties:

- **Talk track:** explain why the figure/statement matters, articulate the relation between bullets, and provide conditions not readable from the visual alone.
- **Transition:** state the logical dependency to the next page (“the method requires X; the next page tests X”), not merely “Next…”.
- **Emphasis:** tell the presenter where to look and what not to over-interpret.
- **Q&A backup:** give a nearby source-backed condition, denominator, definition, alternative explanation or limitation that is not already on the slide.

Time allocation should reflect evidence complexity. Do not give every page identical duration by default. A note repeating the title/bullets in complete sentences is a failed note even if it is fluent.

## Rendered-page repair order

Fix scientific/evidence failures before pixels, because a claim change may alter layout:

1. Replace wrong/missing sources, quotes, units or figure IDs and rebuild the affected plan.
2. Remove or narrow ungrounded prose rather than decorating it with a citation.
3. Rebuild, rerender, and verify PDF/PNG hashes and page counts.
4. Confirm actual overflow/overlap on PNGs. Prefer editing content, choosing a real template layout, or changing the crop/fit; do not solve density by shrinking below readable text.
5. Check figure conditions and legends at presentation scale. A high-resolution original can still be unreadable after a two-column fit.
6. Recheck all transitions after any page removal or retargeting.

Use bounded repair rounds. Keep the last valid PPTX/PDF until the replacement has actually reopened and rendered.

## Output map

| Artifact | Authoritative content |
|---|---|
| `presentation.pptx` | Editable per-slide text/pictures and embedded notes in the supplied master/layout family |
| `evidence_map.json` / `.csv` | Atomic claim statements, source file, physical PDF page, printed page if any, locator, quote, transformation, visual linkage |
| `page_gold_standard.json` | Run-specific desired takeaway/evidence/visual per actual output page; not a precomputed official answer |
| `speaker_notes.md` | Readable export of the notes embedded in PPTX |
| `template_version_record.json` | Base deck identity, SHA-256, dimensions, available and used layouts |
| `rendered/render_manifest.json` | Exact source hash, real renderer command/version, PDF hash/page count, PNG hashes, font resolution |
| `qa_report.json` / `numeric_audit.json` | Executed checks and residual manual-review warnings; no inferred scientific pass |
| `result.json` | Original case projection with status, sources, uncertainty, change records and final file inventory |
