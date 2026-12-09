# Output contract and result lifecycle

## Canonical state before projection

Maintain one actual run state rather than asking the model to retype a result at the end:

- original `case.json` and `input_manifest.json` define identity and field names;
- `slide_plan.json` defines scientific/narrative intent and actual base-deck operations;
- PPTX + evidence map + notes define editable content;
- real render manifest defines which PPTX hash produced which PDF/PNGs;
- QA report defines executed checks and unresolved warnings;
- payload defines human/Agent-facing summary, sources, uncertainty and changes;
- finalizer produces the original contract projection and inventory atomically.

`result.json` is not an independent narrative answer and must not assert files or checks that do not exist.

## Lifecycle

1. **Bootstrap** inventories input and writes an early `status=partial` result. All discoverable original contract fields are retained; unavailable values are `null` rather than invented. Existing results are not overwritten by a later bootstrap invocation.
2. **Build** writes `result_payload.draft.json` with standard artifact links, sources, changes and any known limitations. Its status remains partial because render/contract QA is unfinished.
3. **Render and QA** produce physical PDF/PNG artifacts and a QA report tied to the current PPTX hash.
4. **Payload preparation** copies the draft to `result_payload.json`, adds every case-specific field from actual results, and changes status only when justified. Do not keep output-contract descriptions as result values.
5. **Finalize** merges the original `case_id` and payload, checks all contract/provenance fields, declared artifact paths and QA consistency, and records every current output file with path, size and SHA-256.
6. **Final-result validation** rechecks the contract after result generation.
7. **Inventory refresh** runs finalizer once more after QA has been rewritten. No QA artifact may be modified after this refresh unless it is followed by another refresh.

## Supported contract discovery

`case_io.py` reads the original contract recursively; it does not replace it with a generic schema. `contract_field_names` supports:

- a direct field map such as `{"presentation": "...", "evidence_map": "..."}`;
- a list of field names or objects containing `name`, `field`, or `key`;
- `required_fields` / `requiredFields` plus optional fields;
- `fields` as a list or map;
- JSON Schema-style `properties`;
- a contract wrapped as `{"result.json": {...}}`.

The extraction mode is recorded in `input_manifest.json`. If the actual structure is different, read it directly and construct the payload so that every original field still appears. Do not assume that the helper's list is complete when it reports `unsupported_contract_type` or `schema_metadata_without_fields`.

The finalizer requires all discovered fields plus:

- `case_id`: exactly the original value;
- `status`: `complete`, `partial`, or `failed`;
- `sources`: real original files, paths and hashes when available;
- `uncertainty`: named limitations, or an honestly empty list if none remain;
- `change_records`: actual run/decision/build/render changes, not benchmark score claims.

Never change a contract key to a preferred synonym merely because the canonical payload uses `presentation` or `evidence_map`. Additional audit fields can coexist with the original fields unless the case schema explicitly forbids them; when it does, project exactly its allowed keys while retaining detailed evidence in the other output files.

## Status semantics

| Status | Appropriate condition | Required statement |
|---|---|---|
| `complete` | Required editable deck, sources/notes/evidence and real required render exist; QA has no blocking fail | Include actual artifacts and complete source/change records; residual warnings remain visible |
| `partial` | Some useful artifacts exist but one or more required aspects cannot be produced/verified | Exact `missing_outputs` and why; null is acceptable for unavailable contract values |
| `failed` | No valid case deliverable can be produced or the run is not recoverable | Actual failure stage/error; retain any diagnostic artifact without mislabeling it as a result |

A partial result is not permission to omit all contract field names. The finalizer preserves them and requires a meaningful limit explanation. Material missing, scientific undecidability and software failure should be separate uncertainty/error entries.

A `pass_with_warnings` QA state is not an unconditional complete certificate. It means no blocking mechanical failure was found. Resolve scientific/numeric/source warnings or document the actual remaining limits. A successful conversion must not hide unviewed pages or absent scientific verification.

## Paths, sources, and inventory

Standard deck payload links are relative to `/app/output`:

```text
presentation.pptx
rendered/presentation.pdf
rendered/png/slide_001.png ...
evidence_map.json
page_gold_standard.json
speaker_notes.md
outline.md
```

Original source paths remain `/input/...` or the case's real source locations. Source hash, PDF page, printed label and locator live in the evidence map, not only in a generic `sources` array.

The output inventory includes text and binary runtime artifacts because the Harbor contract permits retained runtime binaries. The **submission package itself** is different: only Skill text resources, no PPTX/PDF/PNG fixtures.

The inventory covers every current output file except `result.json` itself. Use paths relative to `result.json` for portable review. Hashes must be refreshed after the last QA write. Stale PPTX previews are rejected by `validate_outputs.py` when the render manifest source hash differs.

`result.json.run_metrics` retains measured bootstrap-to-finalize wall time, measured renderer CLI time, input/template hashes, slide count and QA status. Model requests and post-delivery human-edited pages remain `null` when the package cannot measure them. `references/evaluation-protocol.md` defines how to compare conditions without treating these single-run values as a baseline result.

## Final checks before completion

- Can `presentation.pptx` be reopened and do all required pages retain editable text/notes?
- Does the PDF page count equal the required slide count and does every current PNG come from that PDF?
- Does every result contract field have an actual value appropriate to the run status?
- Are sources original and all file-backed evidence links valid?
- Do visible path declarations and QA records refer to the same PPTX/PDF hash?
- Are unresolved limitations explicit rather than silently normalized into pass statements?
- Is the final inventory newer than every artifact it describes, and do hashes match?

Do not include evaluation scores, baseline improvements, fixed-case labels or unsupported claims about DeepSeek Harness behavior in `result.json`. Platform scoring occurs outside this artifact.
