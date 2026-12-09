# Fair comparison and measurement protocol

This protocol helps another researcher measure benefit without turning one example into an unproven improvement claim. The organizer remains responsible for the official baseline and fixed cases.

## Comparable conditions

For a baseline/Skill comparison, hold constant:

- original case ID and SHA-256 of every paper/material;
- starting deck/template SHA-256, slide master/layouts and required page count;
- task statement, audience, language and duration;
- model, Harness, agent prompt apart from Skill exposure, tools, dependency versions and external-service availability;
- model-request/wall-clock/token budgets and retry policy;
- official repetitions and treatment of failed/paused service runs.

Use at least the organizer's three repetitions per condition when assessing stability. No baseline answer is included in this Skill package.

## Measured fields

`result.json.run_metrics` records a single run's actual observations:

- `bootstrap_to_finalize_wall_seconds`: from case bootstrap through the latest finalizer run; not a controlled efficiency comparison by itself;
- `renderer_cli_command_seconds`: measured subprocess durations only, excluding reasoning and PDF-to-PNG processing;
- input/template hashes, slide count, Skill version and QA status;
- `model_request_count=null` and `human_modified_page_count_after_delivery=null` because this package cannot measure those reliably by itself.

Platform-native traces supply model/Harness identity and actual requests. Human effort must be collected from review/diff records after delivery, not assumed to be zero because generation was automated.

For each condition retain:

```text
case/source/template hashes
model/harness/Skill version
start/end and service-failure intervals from actual traces
valid/invalid output_contract outcome
PPTX/PDF/PNG presence and matching hashes
per-page source/quote/figure/numeric findings
number and location of actual post-delivery human edits
all visual review issues and their page IDs
```

## Claims supported by different evidence

- **Technical validity:** files really open, render and preserve required contracts. Supported by mechanical QA and actual previews.
- **Page correctness:** page facts/units/figures agree with source within the frozen evidence scope. Requires source/presentation review, not quote replay alone.
- **Narrative quality:** contribution-led mainline fits audience/time. Requires presentation/scientific judgment with the same rubric for both conditions.
- **Efficiency:** compare full measured run time, actual model/tool requests and recorded manual repair pages under identical conditions.
- **Stability:** compare distribution across all valid repetitions, including partial/failed outcomes; do not retain only the best run.

A comparison has meaning only for the same criterion and condition. A faster partial deck is not better than a slower complete one, and more pages/figures are not quality improvements by themselves.

## Reporting rule

If no controlled baseline has actually been executed, report technical self-check results and explicitly say that quality/efficiency gains remain to be measured by the platform. Never convert the public leaderboard, a self-assigned score, a synthetic fixture, or intended rubric coverage into a claimed benchmark result.
