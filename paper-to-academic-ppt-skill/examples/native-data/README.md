# Synthetic native-data interface example

This example tests editable PowerPoint objects only. Every value is synthetic; it is not a research result, formal-case material, or prepared benchmark answer.

From the Skill root, with runtime dependencies installed:

```bash
python3 scripts/run_pipeline.py \
  --plan examples/native-data/slide_plan.json \
  --work /tmp/native-example-work \
  --output /tmp/native-example-output
```

The first slide creates an editable categorical column chart with an embedded workbook. The second creates an editable native table. Both visuals bind `source_id` to same-slide evidence; no values are digitized from an image. `validate_outputs.py` reopens the saved PPTX and compares every table cell and chart series with the plan, while the ordinary evidence audit checks the numeric values against the exact synthetic source quote.

For a real case, use the actual template/starting deck and sources. Replace the entire example plan; do not copy its scientific-looking statements. Categorical series are not an XY scatter. If only a source bitmap is available, use the real image rather than inventing native data.
