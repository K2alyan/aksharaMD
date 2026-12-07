# Conversion fidelity verification

The local Windows run used Python 3.12.2 and PyMuPDF 1.28.2. It verified **78 checks across four replays** and then matched each reported artifact hash to the generated file.

| Case | Verified | Checks covered |
|---|---:|---|
| Regional operations | 22/22 | Headings, text order, separate captioned tables, headers, and signed values in both exports |
| [LaTeX prose](latex-table-case.md) | 30/30 | Eight source text anchors, their order and source pages, and two headings |
| [LaTeX table](latex-table-case.md) | 8/8 | Caption, page, five headers, area unit, and all body cells by row and column |
| [USGS notice](real-document-case.md) | 18/18 | Nine source checks in each export, including notice structure, dates, deadline, and complete contact values |

The local targeted suite passed **227 tests**. It includes failures observed before the fixes, plus controls for valid table continuations, short form values, adjacent captions, hidden text, and ordinary prose next to lists. Ruff and the Git whitespace check passed.

## Reproduce

From the repository root with the development dependencies installed, run the two public cases against the exact PDF revisions linked in [the LaTeX case](latex-table-case.md) and [the USGS case](real-document-case.md). Save the source files as `multicolumn.pdf` and `2025-12869.pdf`, respectively, and use fresh output paths.

```bash
python -m benchmarks.conversion_fidelity --output-dir output/replay-regional
python -m benchmarks.conversion_fidelity --case latex-multicolumn --source multicolumn.pdf --output-dir output/replay-latex
python -m benchmarks.conversion_fidelity --case latex-table --source multicolumn.pdf --output-dir output/replay-latex-table
python -m benchmarks.conversion_fidelity --case usgs-fr-2025-12869 --source 2025-12869.pdf --output-dir output/replay-usgs
python -m pytest tests/test_conversion_fidelity.py tests/test_parsers/test_pdf.py tests/test_parsers/test_pdf_regression.py tests/test_parsers/test_pdf_tables.py tests/test_parsers/test_pdf_wrapped_headings.py tests/test_parsers/test_pdf_aligned_rows.py
```

Each replay writes `report.json`, the source PDF, a plain-text baseline, and the converted artifacts. The source checks cover the stated case scopes. Human lookup speed remains unmeasured.
