# Quality gates and honest completion

## A. Scientific and narrative checks

- The page sequence answers a research question for the specified audience. Method compression does not remove conditions needed to interpret results.
- Each title states the page's supported claim. Each result is followed by its source evidence and limitations before a general conclusion.
- Read actual source figures/tables; compare figure number, subplot label, axes, units, caption and cited result. Preserve uncertainty and unfavorable results.
- Re-open every source during the audit. A displayed number not found verbatim in the relevant excerpts is blocking. A purported verbatim excerpt not found in source text is blocking unless visual/OCR/manual verification and its reason are explicitly recorded.
- A chart/table uses actual explicit values. If only a bitmap exists, use the source picture and describe it as such. Do not fabricate editable underlying data.

## B. Real rendered visual review

Inspect the final contact sheet and every slide needing detailed review (dense text, figures, tables, charts, formulas, changed slides). Record only observations made on the new PNGs:

```json
{
  "deck_sha256": "SHA256_FROM_RENDER_LOG",
  "reviewer": "Agent direct inspection of final rendered PNG files",
  "review_scope": "Contact sheet plus detailed list of dense/changed pages actually opened",
  "slides": [
    {"slide": 1, "status": "pass", "issues": []}
  ],
  "uncertainty": []
}
```

There must be one record per delivered slide. `status: pass` means no visible clipping, missing glyphs, unreadable text, overlap, distorted/cropped visual, placeholder, incorrect caption, or template/footer corruption on that rendered page. An unresolved issue is not passed; repair and rerender, or record partial status. A hash mismatch invalidates the review.

The font audit lists requested and fontconfig-matched families. Substitution is a layout risk, not automatically a scientific or rendering failure. Inspect substituted-font pages and record any remaining metric/compatibility uncertainty. Technical checks never certify scientific quality or Microsoft Office fidelity beyond the renderer used.

## C. Two-stage final audit

First materialize a partial result and run technical/scientific checks:

```bash
python3 "$SKILL_DIR/scripts/finalize_result.py" \
  --case /input/case.json \
  --content-map /app/output/content-map.json \
  --output /app/output --status partial

python3 "$SKILL_DIR/scripts/audit_delivery.py" \
  --case /input/case.json \
  --workorder /input/artifacts/slide-workorder.json \
  --content-map /app/output/content-map.json \
  --deck /app/output/presentation.pptx \
  --pdf /app/output/presentation.pdf \
  --render-dir /app/output/rendered \
  --result /app/output/result.json \
  --template /actual/template-or-starting-deck.pptx \
  --out /app/output/validation/delivery-audit.json
```

For edit/adapt add `--edit-report /app/work/edit-report.json`. If any error is reported, repair the actual cause and rerender/review as necessary. Only when this first audit passes, materialize `complete` and rerun with `--require-complete`:

```bash
python3 "$SKILL_DIR/scripts/finalize_result.py" \
  --case /input/case.json --content-map /app/output/content-map.json \
  --output /app/output --status complete \
  --audit /app/output/validation/delivery-audit.json

python3 "$SKILL_DIR/scripts/audit_delivery.py" [same actual arguments] \
  --require-complete --out /app/output/validation/delivery-audit.json
```

Do not write placeholder shell text literally: expand only documented arguments with actual paths. An empty `exceptions: []` is valid when no unresolved exception exists. An empty `content_map` or `compliance_checks` is not. A failed audit may still support an honest partial delivery; never change its status to pass by hand.

## D. Final manual cross-check

- Confirm the exact requested slide total and source-preservation rules from the work order, not merely the helper defaults.
- Compare final PPTX notes with `speaker-notes.md`, which `finalize_result.py` exports from the actual deck.
- Confirm `result.content_map` and `content-map.json` represent the same final page order and text after edits.
- Confirm every change record has real hashes and a rollback path when an earlier delivery existed.
- Keep sources, uncertainty and failure states distinct. Missing source material, ambiguous science and unavailable software are not interchangeable.
