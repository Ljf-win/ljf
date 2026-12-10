# selftest.md — synthetic self-test report

All cases use synthetic demo material only (examples/); none is a formal
competition case. Pass means the Skill pipeline behaves as documented.

| case | result | detail |
|---|---|---|
| normal | PASS | mechanism pipeline: model->SVG->PNG+PDF->check->finalize OK, deterministic |
| chart | PASS | chart pipeline: model->SVG->PNG+PDF->check->finalize OK, deterministic |
| autolayout | PASS | auto-layout: coordinate-free model -> positioned SVG + exports + check OK |
| empty | PASS | empty input -> legal partial result.json, exit 0 |
| bad-json | PASS | bad case.json tolerated (regex fallback), exit 0 |
| missing-material | PASS | missing material/workorder detected and reported, exit 0 |
| oversize-file | PASS | oversize file skipped and recorded, exit 0 |
| bad-quote | PASS | bad-quote: paraphrased quote flagged; finalize degraded to partial (1 flagged) |
