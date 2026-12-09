# Dependencies and execution

## Tested profile

Development validation used Python 3.12, `python-pptx 1.0.2`, Pillow, lxml, Poppler (`pdftotext`, `pdfinfo`, `pdftoppm`), LibreOffice 24.2, fontconfig (`fc-match`, `fc-list`), and standard Python modules. Do not claim those versions are present in a different runtime without checking.

At execution start, read `environment/resources.yaml` where supplied and inspect the actual tools:

```bash
python3 --version
python3 -c 'import pptx, PIL, lxml; print(pptx.__version__)'
command -v pdftotext pdfinfo pdftoppm libreoffice fc-match
```

The core Python dependency is `python-pptx >=1.0,<2`, with its Pillow/lxml dependencies. If missing and installation is permitted:

```bash
python3 -m pip install --disable-pip-version-check 'python-pptx==1.0.2'
```

Install only under the runtime's policy, preferably into `/app/work/venv` if a virtual environment is required. Record success or the actual error. Do not create a fake PPTX/PDF or report a successful render when dependencies are unavailable.

Poppler is required for PDF page text and PNG rendering. LibreOffice headless is the default Office renderer. If a documented Office renderer in `resources.yaml` is available instead, use that renderer and preserve its actual logs. No network service, private file, personal GitHub repository, account token or manual GUI step is a Skill dependency.

## Scripts

Resolve `SKILL_DIR` to the installed folder, normally `/skills/weekly-skill`:

```bash
python3 "$SKILL_DIR/scripts/inspect_case.py" --input /input --work /app/work --output /app/output
python3 "$SKILL_DIR/scripts/parse_sources.py" --input /input --out /app/work
python3 "$SKILL_DIR/scripts/render_pdf_pages.py" --pdf /actual/paper.pdf --pages 3,4 --outdir /app/work/assets
python3 "$SKILL_DIR/scripts/build_deck.py" --outline /app/work/outline.json --template /actual/target-template.pptx --out /app/output/presentation.pptx --report /app/work/assembly-report.json
python3 "$SKILL_DIR/scripts/edit_deck.py" --source /actual/starting-deck.pptx --ops /app/work/ops.json --out /app/output/presentation.pptx --report /app/work/edit-report.json
python3 "$SKILL_DIR/scripts/diff_decks.py" --before /actual/starting-deck.pptx --after /app/output/presentation.pptx --out /app/output/validation/slide-diff.json
python3 "$SKILL_DIR/scripts/render_preview.py" --pptx /app/output/presentation.pptx --pdf /app/output/presentation.pdf --outdir /app/output/rendered --log /app/output/validation/render-log.json
python3 "$SKILL_DIR/scripts/audit_delivery.py" --case /input/case.json --workorder /input/artifacts/slide-workorder.json --content-map /app/output/content-map.json --deck /app/output/presentation.pptx --pdf /app/output/presentation.pdf --render-dir /app/output/rendered --result /app/output/result.json --template /actual/target-template.pptx --out /app/output/validation/delivery-audit.json
```

Use only paths that exist in the case. All scripts write nonzero exits on fatal errors; technical exit codes do not certify scientific quality.

## Limits

- PDF extraction preserves reading order best effort; complex columns and mathematical notation require page-image checks/OCR.
- The build helper handles common academic claim/bullet/image/table/chart layouts. Complex template-specific compositions may require case-specific OOXML work in `/app/work` while preserving the same schemas and audits.
- LibreOffice rendering can differ from Microsoft PowerPoint. A successful export is evidence only for the renderer actually used; suspected font substitution remains an uncertainty until the affected page is inspected.
- Native source pictures are editable as picture objects, not as underlying chart data. Do not describe them as data-editable charts.
- Heuristic overlap/font checks supplement, rather than replace, inspection of real rendered pages.
