# Exception handling

Fail atomically: preserve the last coherent version and identify the affected slide, source, field and attempted action. Do not silently substitute material or declare success.

| Condition | Required handling |
|---|---|
| `case.json`, work order, material or designated PDF missing | Distinguish missing material from extraction failure. Save partial `result.json`, list exact missing path and dependent outputs. Do not infer content from labels. |
| PDF has no usable text | Use the provided OCR tool or actual OCR command if available; render affected pages. Record OCR uncertainty and verify scientific notation visually. |
| Figure missing or referenced file absent | State the missing figure and remove dependent claims. Never use a placeholder, generated scientific curve or unrelated web image as if it were the source. |
| Figure is a bitmap and values are unavailable | Reuse the original figure with intact axes/caption; do not digitize unless the task allows it and uncertainty is quantified. Do not invent a data-bound chart. |
| Caption/figure number mismatch | Reopen the original page and resolve using visual evidence. If unresolved, keep the original figure and mark the ambiguous locator; do not guess. |
| Numeric token absent from evidence excerpt | Block completion. Correct the value, add the actual source excerpt/locator, or remove the claim. No rounding to make a match. |
| Template missing | In a formal template task this is blocking/material-missing, not permission to use a default template. Save the partial result and report it. |
| Layout has insufficient slots | Choose an existing suitable layout, use a slide-level native shape within the layout, or restructure content. Record the adaptation. Do not edit the master or hide an overflow. |
| Font missing | Discover with `fc-match`; prefer a metrically suitable available font only if task rules permit. Record substitution and rerender. If preservation forbids substitution, mark unresolved rather than claiming fidelity. |
| Slide count exceeded | Cut/merge/reorder content according to narrative importance; never deliver extra slides silently or shrink all text to fit. |
| Slide count below requirement | Add substantive evidence, limitations or required context only from sources; do not pad with repeated text. |
| Target slide/shape/text not found in edit | Stop that operation with nonzero exit. Recheck one-based indices and actual shape inventory; do not apply to a fallback target. |
| Untouched slide/master/theme changed | Reject the edited file or restore untouched package parts, rerun diff, and roll back to the last coherent version if unresolved. |
| LibreOffice export failure | Preserve the editable PPTX and actual stderr. Try the documented alternative renderer if available; otherwise `status: partial`, `export_artifact: null`, and an execution-failure exception. Never manufacture a PDF. |
| PDF/PNG count mismatch or missing title after export | Treat as a rendering failure. Inspect the affected page, repair source layout/font and rerender the final deck. |
| Deadline/time budget nearly exhausted | Keep partial artifacts and result fields honest. Prioritize valid PPTX, content map, notes and actual exceptions over unchecked polish; do not mark complete. |

Use exception codes such as `material_missing`, `source_unreadable`, `evidence_unresolved`, `template_constraint`, `font_substitution`, `render_failed`, `preservation_failed`, `contract_incomplete`, and `unsupported_operation`. Scientific uncertainty is not an execution failure; record it separately and scope the related claim.
