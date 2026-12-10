# Synthetic minimal invocation — example only

This two-slide example is deliberately **not** a research result, formal contest case, baseline, or whiteboard. It checks the calling interface with a short toy source. A real case must use its actual PDF, actual template/starting deck, fixed audience/time/count, and original `output_contract`.

## Inputs

- `case.json`: synthetic `case_id` and a direct field-map output contract.
- `task.md`: synthetic two-slide, one-minute task.
- `source.md`: all permitted content, explicitly synthetic.
- `slide_plan.json`: an already evidence-bound plan for this toy source.
- `result_payload.example.json`: illustrative payload used only after the artifacts have really been produced.

## Invoke from the installed Skill root

```bash
cd /skills/weekly-skill
RUN="$(mktemp -d)"
mkdir -p "$RUN/work" "$RUN/output"

python3 scripts/check_runtime.py \
  --input-dir examples/minimal --out "$RUN/work/runtime.json"

python3 scripts/case_io.py bootstrap \
  --input-dir examples/minimal \
  --case examples/minimal/case.json \
  --task examples/minimal/task.md \
  --work "$RUN/work" --output "$RUN/output"

python3 scripts/validate_outputs.py \
  --plan examples/minimal/slide_plan.json \
  --work "$RUN/work" --output "$RUN/work/evidence_precheck" \
  --evidence-only

python3 scripts/build_deck.py \
  --plan examples/minimal/slide_plan.json \
  --work "$RUN/work" --output "$RUN/output"

python3 scripts/render_deck.py \
  --pptx "$RUN/output/presentation.pptx" \
  --work "$RUN/work" --output "$RUN/output" --dpi 140

python3 scripts/validate_outputs.py \
  --plan examples/minimal/slide_plan.json \
  --pptx "$RUN/output/presentation.pptx" \
  --pdf "$RUN/output/rendered/presentation.pdf" \
  --png-dir "$RUN/output/rendered/png" \
  --work "$RUN/work" --output "$RUN/output"
```

Open or image-inspect `$RUN/output/rendered/contact_sheet.png` and the individual PNGs. If every page was actually viewed, write `$RUN/output/visual_review.json` with the current PPTX `deck_sha256`, `actually_viewed: true`, the real inspection method, `reviewed_pages: [1, 2]`, one distinct `page_observations` entry per slide, and all observed issues. Do not mark pages viewed through a copied example or by inference from a zero LibreOffice exit code. A deck edit requires a new render, review and hash.

The example intentionally uses no supplied template, so `master_layout_preservation` remains a warning. A real template-mandated run must not set `allow_no_template: true`.

## Finalize and verify the original contract

The sample payload is usable only after the files above really exist. The second validation checks `case_id` and all original contract fields; the final `finalize` refreshes the inventory after the QA report has been rewritten.

```bash
python3 scripts/case_io.py finalize \
  --work "$RUN/work" --output "$RUN/output" \
  --payload examples/minimal/result_payload.example.json \
  --qa "$RUN/output/qa_report.json"

python3 scripts/validate_outputs.py \
  --plan examples/minimal/slide_plan.json \
  --pptx "$RUN/output/presentation.pptx" \
  --pdf "$RUN/output/rendered/presentation.pdf" \
  --png-dir "$RUN/output/rendered/png" \
  --work "$RUN/work" --output "$RUN/output" \
  --result "$RUN/output/result.json" --require-result

python3 scripts/case_io.py finalize \
  --work "$RUN/work" --output "$RUN/output" \
  --payload examples/minimal/result_payload.example.json \
  --qa "$RUN/output/qa_report.json"
```

## Illustrative output tree

```text
output/
├── presentation.pptx              # editable source
├── outline.md
├── speaker_notes.md               # same talk tracks also embedded in PPTX
├── evidence_map.json              # claim-level exact quotes and locators
├── evidence_map.csv
├── page_gold_standard.json        # runtime per-page verification standard
├── template_version_record.json
├── change_records.json
├── qa_report.json
├── numeric_audit.json
├── visual_review.json             # only if pages were actually viewed
├── rendered/
│   ├── presentation.pdf
│   ├── contact_sheet.png
│   ├── render_manifest.json
│   └── png/slide_001.png ... slide_002.png
└── result.json
```

`result.example.json` is a compact **schema excerpt marked as an example**, not a claimed platform score or a formal case output. A new run creates its own full artifact inventory and timestamps.

If LibreOffice is unavailable, stop before `status=complete`: retain the startup `partial` result and editable artifacts, and name the missing renderer and absent previews in `uncertainty` / `missing_outputs`. Never substitute a hand-drawn or renamed preview.
