# Minimal synthetic calling example

**This is a synthetic interface example, not a formal case, a scientific result, a baseline comparison, or a benchmark score.** The files in this directory are the only input. No template binary is bundled because submissions are text-only; the explicit `--allow-default-template` flag is for this local example only.

## Input

- `synthetic-case.json`: case ID, four-slide/four-minute constraints and the public output fields.
- `synthetic-material.md`: conspicuously synthetic source text with two values.
- `synthetic-material.json`: source metadata.
- `synthetic-workorder.json`: concrete mode and slide work order.
- `synthetic-outline.json`: illustrative page-level claims, verbatim evidence, notes, timing and a native-chart definition.

## Call

Set `SKILL_DIR` to this Skill's installed directory, then run:

```bash
EXAMPLE="$SKILL_DIR/examples"
RUN=/tmp/evidence-slides-minimal
mkdir -p "$RUN/input/artifacts" "$RUN/work" "$RUN/output"
cp "$EXAMPLE/synthetic-case.json" "$RUN/input/case.json"
cp "$EXAMPLE/synthetic-material.md" "$RUN/input/material.md"
cp "$EXAMPLE/synthetic-material.json" "$RUN/input/material.json"
cp "$EXAMPLE/synthetic-workorder.json" "$RUN/input/artifacts/slide-workorder.json"
cp "$EXAMPLE/synthetic-outline.json" "$RUN/work/outline.json"
cp "$EXAMPLE/synthetic-material.md" "$RUN/work/synthetic-material.md"
cp "$EXAMPLE/synthetic-material.md" "$RUN/input/task.md"

python3 "$SKILL_DIR/scripts/inspect_case.py" --input "$RUN/input" --work "$RUN/work" --output "$RUN/output"
python3 "$SKILL_DIR/scripts/parse_sources.py" --input "$RUN/input/material.md" --out "$RUN/work"
python3 "$SKILL_DIR/scripts/build_deck.py" --outline "$RUN/work/outline.json" \
  --allow-default-template --out "$RUN/output/presentation.pptx" \
  --report "$RUN/work/assembly-report.json"
python3 "$SKILL_DIR/scripts/render_preview.py" --pptx "$RUN/output/presentation.pptx" \
  --pdf "$RUN/output/presentation.pdf" --outdir "$RUN/output/rendered" \
  --log "$RUN/output/validation/render-log.json"
```

Open the real contact sheet and changed/dense pages. Create `$RUN/output/validation/visual-review.json` using the schema in `references/quality-gates.md`, with the current hash from `render-log.json` and one honest observation per slide. Then run the two-stage finalization and audit from `references/quality-gates.md`, replacing `/app/output` with `$RUN/output`, `/input/case.json` with `$RUN/input/case.json`, and omitting `--template` only because this case has `example_only: true`.

## Illustrative output

Immediately after `inspect_case.py`, the output is a real partial record of this shape (formatting simplified and marked as example):

```json
{
  "case_id": "SYN-SLIDES-LOCAL",
  "status": "partial",
  "editable_source": null,
  "export_artifact": null,
  "content_map": [],
  "compliance_checks": {},
  "exceptions": [
    {"code": "not_started", "status": "open"}
  ]
}
```

After the agent has actually built, rendered, visually reviewed and audited the example, `presentation.pptx`, `presentation.pdf`, four rendered slide PNGs, `content-map.json`, embedded/exported notes, timing/change/source records and an updated `result.json` should exist. Do not copy this sentence as execution evidence; use the files and exit codes produced by the actual run.
