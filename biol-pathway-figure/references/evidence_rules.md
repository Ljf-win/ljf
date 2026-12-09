# Evidence rules — traceability, quotes, conflicts, uncertainty

Every element in the figure is a scientific claim and must be checkable back
to the input material. These rules define the evidence fields used in
figure_model.json and mirrored into result.json content_map.

## 1. Locator format

`<relative material path>#<page or anchor>` — the anchor is what the source
file provides:

- PDF: `materials/x.pdf#p4` (page 4 of the PDF as numbered by pdftotext page
  breaks; if a figure panel is relevant, append it: `#p4-fig3b`).
- Markdown/text: `materials/x.md#p2` (the paragraph/section marker used in the
  file; if the file has none, use `#L<line>`).
- Data file: `data/x.csv#row3` or `#sheet1!C7` for spreadsheets — the exact
  row/column holding the value.
- Rendered figure page images are for spatial understanding only; do NOT use
  "the figure shows ..." as evidence for chart VALUES. Values must come from
  data files or the text/table layer.

## 2. Quote rules

- `quote` is verbatim from the source, ≤ 200 characters, unchanged wording,
  punctuation and units. Truncate with "…". Never paraphrase into quote.
- The quote must actually support the element: for an entity, the quote names
  it; for a relation, the quote states the interaction AND its direction/sign;
  for a data value, the quote (or the evidence.value field) carries the number.
- If the quote does not support the element, the element must not be drawn —
  fix the model instead.

## 3. Conflicts and unknowns

- Same fact, two disagreeing sources → keep both in evidence (evidence[] may
  hold more than one entry), set `evidence_strength: uncertain`, and add an
  exception `{type: source_conflict, item: <id>, detail: ...}`. Never silently
  pick one.
- Missing from source (e.g. direction not stated) → draw the minimal honest
  representation (`bind` without direction, or `unknown` semantics), and add an
  exception `{type: missing_direction, item: <id>, detail: ...}`.
- Not reported ≠ absent. If the workorder requires an element the material does
  not mention, draw it with evidence `{locator: "workorder", quote: "<workorder
  requirement>"}` and exception `{type: not_in_source, ...}`.
- Data-figure contradiction (a rendered figure and a data table disagree): use
  the data table, record the disagreement as `source_conflict` including both
  values.

## 4. content_map structure (goes into result.json)

```json
{
  "entities": [{"id":"E1","type":"protein","label":"SMAD1","locator":"materials/s1.pdf#p4",
                "quote":"...","uncertainty":null,"synonyms":["BSP-1"]}],
  "relations": [{"id":"R1","source":"E1","target":"E2","semantics":"phosphorylate",
                 "evidence_strength":"direct","locator":"materials/s1.pdf#p4",
                 "quote":"...","uncertainty":null}],
  "compartments": [{"id":"C1","name":"cytoplasm","locator":"...","quote":"..."}],
  "data_encodings": [...],
  "legend": [...]
}
```

`uncertainty` values: null (none), "name_ambiguity" (gene/protein not
distinguished by source), "synonym_uncertainty", "direction_unknown",
"strength_inferred", "source_conflict".

## 5. Edit record (source-preserving edits)

When the task is to EDIT an existing editable source (SVG/PPTX): open the
original, change ONLY what the task requires, keep every untouched element
byte-identical where possible, and record in edit_record.json:

```json
{"case_id":"...","base_file":"<original path>",
 "edits":[{"element_id":"node-E3","action":"edited","change":"label SMAD2->SMAD3",
           "before":"SMAD2","after":"SMAD3","locator":"...","quote":"...","human_confirmed":false}],
 "kept_untouched": "<count of unchanged elements>"}
```

For newly drawn figures, the edit record lists every element as
`action: "added"` with its source, plus any elements REMOVED from the source
figure (with reason) — the judge must be able to see what was deliberately
omitted.

## 6. Honesty rules

- Never fabricate locators, quotes, values, or DOIs.
- A partial result must state exactly which elements are missing and why
  (exceptions), and status must be `partial` or `failed`, never `complete`.
- Model/source versions: record the sha256 of each input file used, in
  content_map.sources.
