# AksharaMD conversion fidelity and usefulness

> **Status:** Active product direction. The first delivery targets born-digital PDFs with prose and tables using the bundled parser.

## 1. Requirements

AksharaMD turns source documents into readable Markdown and structured data. A user should be able to follow the document, find an important value in its original context, and verify that the conversion preserved it. The product needs two independent proofs.

- **Fidelity.** Did the output retain the original text and reading order, preserve the structure that carries meaning, and keep each value connected to its correct label, unit, sign, and period?
- **Usefulness.** Can a reader find and use the right information more easily after conversion? Measure that with a concrete task and a real baseline.

Start with English, born-digital PDFs containing prose, headings, lists, and native tables. Include a multi-column case and a table with repeated labels and periods so that text and values can survive while their meaning changes. Treat OCR, charts, formulas, and other file types as separate coverage decisions. Begin with the bundled parser as an end-to-end reference and tabulate each additional parser's results separately when added. Formatting fidelity means that structure and emphasis relevant to reading survive in the output.

## 2. User experience

The starting point is `aksharamd compile report.pdf`. The user opens Markdown for reading or uses structured JSON to access table cells where available. The first demonstration supplies the source PDF, both actual outputs, and a companion report. Each checked item records its expected and observed result, source page and region or excerpt, and location in the output where available. For example, a correct result for the FY2025 operating margin links to its source page and table and checks the row, year, numeric value, sign, and percent unit together.

An unsupported page or structure shows up as unassessed. A failed or partial conversion remains visible with its reason and counts in the evaluation. A result without trustworthy source evidence stays unresolved. An accurate score on one dimension cannot cancel an incorrect financial value or other material fact.

## 3. Technical choices

**Reuse the compiler and artifact schema.** Use existing Markdown, block JSON, and structured tables where available. Verify actual emitted artifacts, since the internal block model and user-visible exports can differ. Add a small offline evaluation entry point before changing the compiler CLI or receipt schemas. Use the current PDF text extraction dependency for a plain-text baseline. Run the bundled parser separately. Each arm records exact source and output hashes, parser identity and settings, and attempts with their outcomes. Start with the synthetic financial and multi-column fixtures in [the PDF regression tests](../../tests/test_parsers/test_pdf_regression.py). Use them for development and control checks.

**Freeze source truth before collecting parser output.** Author expectations from the rendered originals, with a page and an inspectable excerpt or region for each requirement. Cover ordered spans from the start, middle, and end, reading order, heading/list relationships, and table records keyed by row and column headers. For numeric values use decimal comparison with an explicit sign, unit, and period policy. Preserve meaningful punctuation and negation. Allow documented formatting differences such as line endings and incidental whitespace. Keep missing, changed, added, misassociated, and unassessable observations visible. A header or value appearing somewhere in the document earns no credit for an incorrect relationship.

**Prove usefulness on matching lookup tasks.** Compare the original PDF in an ordinary viewer, plain extracted text with search, and structured output with equivalent search access. Give each task a source-authored answer including the relevant context, or a verified absence. Record correct answers with supporting evidence, time to a correct answer, timeouts, failures, and conversions that required manual recovery. Set the same time limit for each arm and show completion rates beside times. Rotate arm order and avoid showing the same document twice to one person for the timed comparison. Report the full paired results or use descriptive observations if independent review and counterbalancing are infeasible. If a later AI claim is useful, use the same model and prompts with full matched source coverage. Isolate any AksharaMD postprocessing by testing the same parser output before and after it.

## 4. Acceptance and proof

| ID | Done when | How to check |
|---|---|---|
| AC-1 | A local command produces Markdown, JSON, and a source-linked evaluation for the frozen examples. | Run from a clean checkout and inspect the actual exported outputs and artifact identities. |
| AC-2 | Supported checks distinguish real loss from cosmetic differences. | Clean controls pass. Seeded omissions, reordered columns or paragraphs, swapped headers, wrong row or year, changed sign or unit, and invented values fail the corresponding check. |
| AC-3 | The reference conversion works on the claimed fixture scope. | Every predeclared critical text and value check passes on the frozen demonstration set. Publish failures and unassessed items by document and dimension, including on a separately held-out document family. |
| AC-4 | The usefulness claim is tied to observed behavior. | On fresh source-authored tasks, compare answer correctness and supporting evidence before comparing time. Claim faster lookup only on the tested tasks where structured output preserves decision quality and improves the measured lookup time. Publish condition-level totals and the individual paired outcomes or descriptive observations. |

CI should replay AC-1 and AC-2 offline. Development fixtures diagnose failures and held-out cases bound claims about transfer. Keep overall readiness, warning volume, and output token count out of the release proof for fidelity and usefulness.

For each parser change, capture the failed observation against the real exported output before fixing it. Replay the smallest failing case and a control that should stay correct, then rerun the fixture set. Keep the regression in the standard test suite and use the remaining mismatches to choose the next change. Expand coverage only after examining errors against fresh source documents.

**First regression cycle.** The original compiler preserved Q4 revenue of 6,205 thousand dollars and year-over-year change of +22.4% in the financial fixture, but merged two of three separately titled tables. It gave the output an 84/OK readiness rating with warnings. The fixed compiler retains three structured tables with the corresponding values. In the separate two-page regional-operations demo, the original stitching logic caused 11 mismatches in 22 export checks. The fixed converter verified all 22. These are synthetic fixture results. Lookup performance remains to be measured with readers.

**Second regression cycle.** Both exports of the synthetic academic fixture placed references before the right body column and detached the Abstract heading from its text. The layout correction puts clearly separated full-width material before or after the two body columns and verifies that ordering in both exports. It applies to two-column pages with supporting geometry and no extracted tables. A pinned public LaTeX sample still has 13 mismatches in 30 checks, including a split title and interleaved text. A [separate official USGS notice](real-document-case.md) preserved its checked dates and time windows, but lost two structural roles. These cases now provide specific failures to drive the next parser changes.

**Third regression cycle.** The [USGS case](real-document-case.md) is now a pinned offline replay. It verifies six source-authored observations independently in Markdown and JSON. The recovered wrapped heading and five-item agenda bring the fixed output to 12 of 12 checks on this notice. The check suite includes controls for ordinary bold prose, literal code, and prose next to lists. The public LaTeX sample remains a separate reading-order case.

**Fourth regression cycle.** Keeping each native PDF line in one reading group verified all 30 previously frozen LaTeX prose checks and fixed a misplaced phrase in the USGS summary. The USGS case adds a separate assertion for that sentence and verifies 14 checks. A separate [LaTeX table case](latex-table-case.md) went from one verified check out of eight to eight. The table fixes use top-origin geometry for whitespace candidates and recover cells from clear horizontal rules when the visible native text forms a complete grid.

A four-field form exposed a separate failure in whitespace table detection. The table clipped `July 24, 2025` to `July 24, 2`. A candidate that cuts through a native line is now rejected, so the full date and the other values survive in source order. The regression checks both exported representations.

The final [verification record](verification.md) includes the four replay results and the wrapped contact checks. The USGS case verifies the complete email and phone number in the target contact field in both exports.

## 5. Repository alignment and open questions

The product path should start at conversion, actual artifacts, and the runnable proof. Existing parser tests, fixture tooling, structured tables, and benchmark runners are assets. Keep historical benchmarks, score-calibration work, and older product proposals discoverable as research with their original boundaries. Use the failures observed in the first slice to prioritize parser changes. Move, retire, or remove files only after checking imports, CI, docs, and reproducibility dependencies.

The initial PDF scope and parser choice are defaults for the first proof. Pick a distributable, independent held-out PDF family before tuning. The scope of any broader claim is set by measured outcomes rather than the formats currently registered by the library.
