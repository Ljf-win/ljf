# Frozen chart specification

This file defines `chart_spec.json`. It contains an interface specification only, not official-case data. Start from `/app/work/extraction.template.json` produced by `init`, or copy `examples/synthetic_spec.json` and replace every value with source-supported content. The example values are invented and must never appear in an actual case answer.

## Root object

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | string | Use `1.0`. |
| `case_id` | string | Exact `case_id` from the actual `/input/case.json`. |
| `sources` | array | Actual source paths, SHA-256 hashes and kinds. A hash is the immutable source version. |
| `tables` | array | Frozen cells with raw literals, typed values, units and source locators. |
| `requirements` | object | Requested canvas, formats, DPI, language, caption and panel layout. |
| `panels` | array | One or more actual chart panels. |
| `annotations` | array | Source-supported sample sizes, notes and significance marks. Never calculate significance here. |
| `uncertainties` | array | Open or resolved scientific/source/rendering limitations. |
| `style` | object | Reusable visual settings; never a second copy of data values. |

## Sources and tables

An actual source record needs `source_id`, absolute `path`, `kind` and `sha256`. `kind` is normally `table`, `pdf`, `image`, `svg`, or `text`. Only the bundled interface example may use `kind:"synthetic"` and a `synthetic:` URI. Do not mark an actual case source synthetic.

A table has `table_id`, `source_id`, `locator`, `columns` and `rows`. For XLSX with multiple sheets, add `sheet:"Actual sheet name"`. For actual CSV/TSV/XLSX, `chartkit.py freeze-table` can mechanically generate this structure and source hash; its normalized field names are printed for review. Supply reviewed units with repeated `--unit FIELD=UNIT`. Any remaining `REVIEW_REQUIRED` unit deliberately blocks `build`. Each column needs:
```json
{"name":"response", "source_column":"C", "label":"Response", "unit":"nM"}
```

`name` is the stable internal field; `source_column` is the actual CSV/XLSX column letter. `label` and `unit` are taken from evidence or the task, not inferred from a domain label. Use `unit:"unitless"` for categories and genuinely dimensionless quantities.

Each row has a stable `row_id` and actual `source_row`. For CSV/TSV, `source_row` is the one-based data-record number excluding the header (first data record is `1`). For XLSX it is the physical one-based worksheet row. Each field cell has this form:

```json
{"raw":"1.50", "value":1.5, "unit":"nM", "status":"present"}
```

- `raw` preserves the source literal, including decimal precision or scientific notation.
- `value` is the typed string or finite JSON number used by the renderer.
- `unit` must agree with the reviewed column/scale unit.
- `status` is `present`, `missing`, or `not_applicable`. Missing cells use `value:null`; zero remains a present number.
- Do not put NaN or Infinity into JSON. Do not convert blank/NaN/missing cells to zero. Remove an unplottable row from a series only with an explicit exclusion and uncertainty.

For actual delimited text and XLSX, `build` rereads every frozen cell and checks source hash, raw literal, typed value and missing status. PDF/image/manual transcriptions cannot be mechanically reread by this version: their `locator` and visible source evidence must be inspected directly. Do not claim automatic verification for those sources.

## Requirements

```json
{
  "title":null,
  "caption":"State n, supplied error meaning, abbreviations and any exclusions here when requested.",
  "width_in":7.0,
  "height_in":4.5,
  "dpi":300,
  "formats":["svg","png","pdf"],
  "language":"source",
  "layout":{"cols":2}
}
```

Use literal dimensions/DPI/formats from `task.md` or `case.json`; task requirements override defaults. `width_in` and `height_in` are physical inches. `formats` accepts `svg`, `png`, `pdf`. `language:"source"` preserves source labels. `layout.cols` controls a multi-panel grid. No preset certifies a journal's compliance.

## Panels and series

Supported `kind` values:

| Kind | Required series fields | Additional supported fields |
|---|---|---|
| `bar` | `x_field`, `y_field` | `error`; grouped series share category order |
| `line` | `x_field`, `y_field` | `error`; numeric or categorical x |
| `scatter` | `x_field`, `y_field` | `error` |
| `band` | `x_field`, `y_field`, `low_field`, `high_field` | `interval.kind` and `interval.meaning_source` are strongly recommended |
| `heatmap` | `x_field`, `y_field`, `value_field` | `colorbar_label`, `cmap`, `value_labels` |
| `box`, `violin` | `y_field` | optional `x_field`; raw observations are retained |
| `histogram` | `y_field` | `bins`; raw observations are retained |

A panel needs `panel_id`, `kind`, `x`, `y` and `series`. Axis objects support `label`, `unit`, `unit_label`, `scale` (`linear`, `log`, `band`, `categorical`) and optional `domain`. `unit` is the canonical reviewed unit; the label must contain `unit` literally. For localized displays, add `unit_label:"任意单位"` when the label contains that display text instead (for example label `合成响应（任意单位）` with `unit:"a.u."`); the mapping still records the canonical unit. Numeric/log domains are `[min,max]`; band domains give exact source category order. Log values and error endpoints must be positive. A log-scale axis accepts only explicit low/high error endpoints; symmetric additive errors are rejected as ambiguous on a log scale. Values or error endpoints outside an explicit domain are rejected rather than silently clipped. Do not change linear/log scale or units without task support and a change record.

Example series:

```json
{
  "series_id":"TREATED",
  "label":"Verbatim source series label",
  "table_id":"T1",
  "row_ids":["R1","R2"],
  "x_field":"condition",
  "y_field":"response",
  "error":{
    "field":"response_sem",
    "kind":"SEM",
    "representation":"symmetric",
    "meaning_source":"S1, table footnote b"
  },
  "source_locators":[{"source_id":"S1","locator":"Results table, response heading","quote":"response"}],
  "style":{"color":"#D55E00","marker":"s","line_dash":"dashed","hatch":"//"}
}
```

Error representations:

- `symmetric`: `field` is a supplied magnitude; endpoints are `y±error`.
- `bounds`: `low_field`/`high_field` are supplied absolute endpoints. With one `field` and `representation:"bounds"`, the field is the upper bound and central y is the lower bound; prefer explicit two-field bounds to avoid ambiguity.
- `magnitudes`: `low_field`/`high_field` are supplied lower/upper magnitudes.

`kind` must preserve the stated meaning (`SD`, `SEM`, `95% CI`, etc.). If meaning is absent or conflicting, use an open uncertainty; do not relabel it or calculate another statistic. This tool performs geometric rendering, not inferential statistics.

## Annotations

Text annotation:

```json
{"annotation_id":"N1","type":"text","panel_id":"P1","text":"n=6","x_axes":0.98,"y_axes":0.97,"ha":"right",
 "source_locators":[{"source_id":"S1","locator":"figure legend","quote":"n = 6"}]}
```

Significance annotation (transcribed only):

```json
{"annotation_id":"SIG1","type":"significance","panel_id":"P1","x1":0,"x2":1,"y":2.7,"height":0.08,"text":"**",
 "source_locators":[{"source_id":"S1","locator":"figure 2 and legend","quote":"** P < 0.01"}]}
```

`x1`, `x2`, `y`, `height` are data coordinates. `panel_id` must reference an existing panel, annotation IDs must be unique, visible text is required, and only `text` or `significance` types are accepted. Invalid targets/types fail validation instead of being moved to the first panel or silently omitted. The Agent must inspect the render for collision and clipping. A significance label without a supplied definition belongs in `uncertainties`.

## Style

Common `style` keys are `font_family`, `font_size`, `title_size`, `line_width`, `axis_width`, `error_width`, `error_cap`, `marker_size`, `colors`, `markers`, `dashes`, `hatches`, `grid`, `legend`, `legend_location`, `background`, `transparent`, `spines_top_right`, `value_labels`, `noncolor_cues`, `cmap`, `x_tick_rotation`, and `constrained_layout`. `x_tick_rotation:"auto"` rotates long/dense category labels. Use both color and non-color cues for related series when appropriate.

Fonts are discovered locally. Default fallbacks include Arial/Helvetica, Noto CJK, Source Han, WenQuanYi and DejaVu Sans. Actual resolved font files, uncovered Unicode characters and renderer warnings are saved in `render_info.json`; final raster/PDF inspection remains mandatory.

## Uncertainty records

Use:

```json
{"id":"U1","issue":"Exact ambiguity or missing item","impact":"Affected chart element or claim","status":"open","affected_ids":["P1","SER1"],"resolution":null}
```

Record missing columns, conflicting values, unreadable PDF regions, unknown error meaning, exclusions, digitized estimates, font substitutions, unavailable exporters and incomplete visual review. An honest partial result is preferable to a plausible invented repair.
