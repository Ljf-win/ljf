# Export specification — editable source, PNG, PDF, fonts, QC

## 1. Deliverables per case

| file | requirement |
|---|---|
| figure.svg | canonical EDITABLE source: layered `<g>` groups (compartments / entities / relations / legend / notes), real `<text>` labels, id on every element, `data-evid="locator|quote"` on every entity/edge/data mark |
| figure.png | real raster export, 1600×1000 px (200 dpi at 8×5 in), white background, non-blank |
| figure.pdf | real vector PDF, starts with `%PDF-`, 1 page, text layer extractable |
| result.json | the 7 contract fields (see SKILL.md §4) |
| edit_record.json | element-level source/change record (evidence_rules.md §5) |
| figure_model.json | the semantic model that drove rendering (single source of truth) |
| chart.svg/chart.png/chart.pdf | same three formats when the case is a data chart |

## 2. Export pipelines (in preference order)

1. **Browser render of the SVG itself** (browser-automation tool): open the SVG,
   screenshot at 1600×1000 → PNG; print to PDF. Exact fidelity: the PNG/PDF are
   literal renders of the submitted SVG. Try at most 2 times.
2. **`scripts/render_mpl.py`** (always available with scientific-python):
   draws the SAME figure_model with matplotlib → PNG (dpi=200, 1600×1000) +
   PDF. Not pixel-identical to the SVG but semantically identical by
   construction (same model, same coordinates, same colors, same arrowheads).
3. Record which pipeline produced each export in
   `result.json.export_artifact[].pipeline` and its parameters (dpi, size,
   renderer). Never ship a PNG/PDF from a DIFFERENT model than the SVG.

## 3. Fonts

- Default font-family everywhere: `DejaVu Sans` (present on all target Linux
  images) with CJK fallbacks in the SVG: `DejaVu Sans, Noto Sans CJK SC,
  WenQuanYi Zen Hei, sans-serif`.
- Prefer English labels in the figure; keep the Chinese original in
  content_map quotes. If Chinese labels are required by the task, first run
  `fc-list :lang=zh` (font-discovery); if no CJK font exists, keep English
  labels and record `{type: font_missing_cjk}` in exceptions.
- After export, INSPECT the PNG: labels must render as glyphs, not empty boxes
  (tofu). If tofu appears, switch that label to English and note it.

## 4. QC after every export (do not skip)

1. Open/read figure.png: check arrowheads (triangle/bar/circle/open), edge
   direction, compartment placement, legend text, and label overlap. Fix the
   MODEL, not the image.
2. `scripts/check.py` must report zero FAILs (warns are acceptable with an
   exception entry).
3. Re-run the builders once and confirm byte-identical SVG (determinism).
4. Confirm every legend item corresponds to an encoding actually used in the
   figure and vice versa (no orphan legend entries, no unexplained colors).
