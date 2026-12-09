# Example outputs — SYNTHETIC DEMO ONLY (marked, not formal cases)

The files in this directory are the schematic outputs of the bundled synthetic
demo (`../demo_input/`, `../demo_model.json`). They exist to show the interface
and the complete usage flow; they are NOT organizer cases and NOT prepared
answers.

- `figure.svg` — editable layered SVG produced by `scripts/build_svg.py` from
  `../demo_model.json` (explicit coordinates; omitting x/y triggers the
  deterministic rank-based auto-layout in the same builder).
- `figure_model.json` — the semantic model (single source of truth).
- `result.json` — the contract fields filled for the demo (assembled by
  `scripts/finalize.py`, not hand-written).
- `edit_record.json` — element-level source/change record for the demo.

The binary exports (figure.png at 1600×1000 px, figure.pdf) are regenerated on
demand by `python3 scripts/render_mpl.py --model ../demo_model.json --outdir .`
or by `python3 scripts/selftest.py`; they are kept out of the text-only Skill
bundle.
