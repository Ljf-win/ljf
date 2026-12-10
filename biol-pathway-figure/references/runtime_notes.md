# Runtime notes — budget, status semantics, failure playbook

## 1. Runtime contract (per case run)

- Budget: 64 model requests, 900 seconds wall clock, 16384 output tokens per
  response. Three cases × three repetitions; failures are paused, not retried
  by us.
- Paths: input `/input` (case.json, task.md, materials/, artifacts/,
  data/), skill `/skills/weekly-skill`, work `/app/work`, output `/app/output`.
- Skill resources shipped with this Skill: text files only (≤500KB each,
  ≤2MB total, no symlinks). All scripts are pure stdlib + matplotlib/numpy/PIL.
- Tools available at runtime (per challenge resources): scientific-python,
  pdf-text-tool, pdf-render-tool, ocr-tool, latex-compiler, office-renderer,
  browser-automation, font-discovery, official-deepseek-harness. Never assume
  network access or pip install.

## 2. Phase budget (proportions of 64 requests / 900 s)

| phase | requests | actions | fallback on overrun |
|---|---|---|---|
| S0 ingest | ≤3 | run scripts/ingest.py (scans /input, extracts ALL PDF text into work/extracted/*.txt with PAGE markers, writes partial result.json); read work/inventory.json | proceed with what parsed |
| S1 read sources | ≤12 | read work/extracted/*.txt in ~1500-token offset chunks (page anchors from PAGE markers); render only needed figure pages / scanned pages; read data files | read only workorder-named sources |
| S2 model | ≤14 | scaffold with model_template.py; fill figure/chart model with locator+quote; model_validate until clean | keep partial model; mark gaps as exceptions |
| S3 build | ≤5 | build_svg / build_chart_svg (coordinates optional: auto-layout); render PNG/PDF | matplotlib fallback always |
| S4 inspect+fix | ≤8 | view PNG; evidence_check.py verifies quotes verbatim; fix model; re-render (≤2 rounds) | accept last render; note defects |
| S5 finalize | ≤6 | check.py; edit_record.json; finalize.py assembles result.json | finalize with status=partial before budget ends |

Reserve ≥5 requests and the last 60 s for writing result.json and listing
output files. Save after every phase (result.json partial is written by S0
already). Never hand-write result.json: finalize.py mirrors the model into
content_map and the check report into compliance_checks, so the contract can
neither drift nor be malformed; the agent only reviews and sets the honest
status/exceptions.

## 3. status semantics (result.json)

- `complete` — all contract fields filled, sources+evidence complete, exports
  verified by visual inspection and check.py has no FAILs.
- `partial` — deliverables exist but some element is missing/uncertain, or a
  check failed and is honestly reported in exceptions/compliance_checks.
- `insufficient_material` — required source material is absent or unreadable
  and no scientifically honest figure can be drawn (empty figure is NOT a
  substitute; describe exactly what is missing).
- `failed` — unrecoverable error (no usable input, all exports failed);
  exceptions carries the real error text. Never use `failed` for a fixable
  quality issue — that is `partial` with the issue listed.

## 4. Failure playbook

| symptom | action |
|---|---|
| case.json/task.md unreadable | ingest still writes partial; derive case_id from file name; exception input_error |
| PDF text layer empty (scanned) | use ocr-tool on rendered pages; mark locators with `#pN-ocr` |
| source lacks direction for an edge | `bind` no head, or `unknown` semantics; exception missing_direction |
| gene/protein ambiguity | keep source spelling; uncertainty name_ambiguity |
| data table contradicts rendered figure | use data table; exception source_conflict with both values |
| CJK font missing | English labels; exception font_missing_cjk |
| browser render fails twice | render_mpl.py fallback; record pipeline change |
| matplotlib import fails | SVG-only delivery + honest partial; exceptions list the missing export |
| >40 nodes unreadable | split into panel A/B figures |
| repeated non-determinism | keep the last build; exception non_deterministic_render |

## 5. Anti-patterns (cost points)

- Copying pixel content of the source figure instead of re-extracting entities
  and relations from text evidence.
- Drawing unmentioned pathway members "for completeness".
- Hand-writing legend entries instead of letting the builder generate them.
- Shipping only a bitmap with no editable source, or an SVG with all text
  converted to paths.
- Reporting `complete` when checks failed or evidence is missing.
- Fabricating quotes, locators, scores or benchmark logs.
