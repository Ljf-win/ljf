# Output and page schemas

All paths below are runtime paths, not resources bundled with the Skill. Read the actual case before choosing values.

## 1. Required runtime files

Write final artifacts under `/app/output`:

- `presentation.pptx`: native editable deck based on the supplied template or starting deck.
- `presentation.pdf`: PDF exported from that exact PPTX, not from a separate source.
- `rendered/slide-001.png`, etc.: one real rendered image per slide; `rendered/contact-sheet.png` when practical.
- `content-map.json`: final page plan and page-level claim-source mapping.
- `speaker-notes.md`: readable export of the notes actually embedded in the PPTX.
- `timing-plan.json`: audience, duration and per-slide timing.
- `change-records.jsonl`: chronological edits and rollback information.
- `sources.json`: source identifiers, paths, hashes and extraction warnings.
- `validation/delivery-audit.json`: final technical and evidence audit.
- `result.json`: structured result containing every field in the case's original `output_contract` and `case_id`.

Keep intermediate versions under `/app/work/versions`; do not confuse them with the delivery version.

## 2. `outline.json` / `content-map.json`

The generator accepts this contract. The editor can use the same structure to describe the final state. A content map has one entry per delivered slide, in final slide order.

```json
{
  "case_id": "actual-case-id",
  "route": "generate",
  "constraints": {
    "total_slides": 4,
    "audience": "actual audience",
    "duration_seconds": 240,
    "language": "actual requested language"
  },
  "sources": [
    {"source_id": "paper", "path": "/actual/paper.pdf", "sha256": "actual hash"}
  ],
  "slides": [
    {
      "slide": 1,
      "layout_index": 6,
      "layout_name": null,
      "role": "opening|question|method|result|limitation|synthesis|transition|closing",
      "title": "A specific claim, not a topic label",
      "claim": "The one proposition this slide establishes",
      "bullets": ["Short source-faithful support"],
      "visual": null,
      "evidence": [
        {
          "source_id": "paper",
          "locator": "PDF p. 4, Results, Fig. 2 caption",
          "excerpt": "Verbatim supporting text including exact values and qualifiers",
          "kind": "paper|table|figure|data|task|starting_deck"
        }
      ],
      "notes": "What the presenter says, including transitions and limitations",
      "time_seconds": 45,
      "uncertainty": []
    }
  ],
  "decisions": [
    {"action": "keep|cut|merge|reorder|qualify", "object": "...", "reason": "..."}
  ]
}
```

Rules:

- `slide` is one-based and contiguous. `title`, `role`, `claim`, `notes`, `time_seconds`, and `evidence` are required for every slide. A cover or closing slide uses task/title metadata as evidence rather than inventing a paper result.
- An evidence excerpt is verbatim source text, not a summary. Its locator must let another person reopen the exact PDF page, section, figure/table, data row, task instruction, or starting-deck shape. Use a text quote plus page/shape coordinates for material without stable line numbers.
- Keep numerical spelling, decimal places, signs, uncertainty intervals, units and qualifiers exact. Values in a visual count as slide claims and need evidence too.
- Do not silently omit an unsupported claim: remove it, make it explicitly hypothetical when the task permits, or record a blocking exception.
- `time_seconds` must sum to the requested duration unless the work order explicitly allows untimed slides.

### Visual variants

`visual: null` creates a text-only slide. Otherwise use one of:

```json
{"kind":"image","path":"/app/work/assets/figure.png","caption":"Original Fig. 2; axis labels retained","alt_text":"..."}
```

```json
{"kind":"table","columns":["Condition","Mean"],"rows":[["control","12.6"]],"caption":"Source Table 1"}
```

```json
{
  "kind":"chart",
  "chart_type":"column",
  "categories":["control","assisted"],
  "series":[{"name":"Mean time (s)","values":["12.6","8.4"]}],
  "y_axis_title":"Mean time (s)",
  "caption":"Native chart; raw values in the evidence excerpt"
}
```

Only `column`, `bar`, `line`, or `scatter` are supported by the helper. `scatter` is rejected unless the helper is explicitly extended with an XY data implementation; use a line chart only when its category semantics are valid. Tables and charts are native PowerPoint objects. An original source image remains a picture and is not falsely described as data-editable.

Optional `bounds` is `[x, y, width, height]` in inches. Optional `title_placeholder_idx`, `body_placeholder_idx`, and `visual_placeholder_idx` select actual template placeholders. Prefer these over arbitrary positioning after inspecting the template. Images use contain-fit by default; cropping requires explicit review and a record.

## 3. Edit operations

For local editing, `ops.json` contains:

```json
{
  "route": "edit",
  "operations": [
    {"op":"replace_text","slide":2,"shape":"Body 1","expected":"old exact text","replacement":"new exact text"},
    {"op":"set_notes","slide":2,"mode":"append","text":"new source locator and explanation"}
  ]
}
```

Use one-based slide numbers. `replace_text` requires an expected string and fails if it is absent or ambiguous at the requested target. Other operations are documented in `references/workflow.md`. Never choose a different target after a failed match without recording why.

## 4. `result.json`

Initialize early as partial and enrich monotonically. Preserve all original contract keys even when null. Recommended shape for the public keys:

```json
{
  "case_id": "actual-case-id",
  "status": "partial|complete|failed",
  "editable_source": "/app/output/presentation.pptx",
  "export_artifact": "/app/output/presentation.pdf",
  "content_map": [],
  "compliance_checks": {},
  "exceptions": [],
  "route": "generate|edit|adapt",
  "sources": [],
  "uncertainty": [],
  "change_records": [],
  "deliverables": {}
}
```

`content_map` in `result.json` should contain the same slide records as `content-map.json`, not merely a promise to create them. `compliance_checks` records actual observed values and pass/fail/unknown states. Each exception has `code`, `status`, `message`, and `action`; material missing, scientific uncertainty, and execution failure are different states. `status: complete` is allowed only when all mandatory checks pass and no unresolved blocking exception remains. Never put benchmark scores or formal-case conclusions into the packaged Skill.
