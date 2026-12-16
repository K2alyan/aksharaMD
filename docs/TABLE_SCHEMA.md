# Table Schema — Phase 4 Milestone 2

## What is `table_data`?

`block.table_data` is a `TableData` object that captures the full structured
representation of a table: row and column counts, per-cell text, spans,
header detection provenance, bounding boxes, and extraction metadata.

As of Milestone 2, `table_data` is populated by the following parsers:

| Parser    | Extraction method        |
| --------- | ------------------------ |
| CSV       | `csv.native`             |
| TSV       | `tsv.native`             |
| XLSX/XLSM | `xlsx.native`            |
| XLS       | `xls.native`             |
| DOCX      | `docx.native`            |
| HTML/HTM  | `html.native`            |

PDF structured tables are planned for Milestone 4.

## `block.content` remains available

`block.content` continues to hold a GFM pipe-table string and is always
derived deterministically from `table_data` by the `render_table_markdown`
renderer. Consumers that only read `content` continue to work without changes.

**Critical invariant:** `block.content` is ALWAYS derived from `table_data`.
It is never set independently when `table_data` is present. The `Block`
model validator enforces this on every construction.

## Schema version change: 1.1 → 1.2

All artifact schema versions (`Document`, `Chunk`, `Manifest`) have been
bumped from `"1.1"` to `"1.2"` to reflect the addition of the `table_data`
field on `Block`.

Old readers that do not know about `table_data` can safely ignore it and
continue using `block.content`.

## Block checksum

For structured table blocks (`table_data` is not None):

    checksum = SHA256(canonical_payload_json)[:16]

The canonical payload includes row/column counts, header_rows, and per-cell
text/span/formula information. It deliberately excludes provenance fields
(bbox, confidence, extraction_method, span_detection) so that the same
semantic table produces the same checksum regardless of how it was extracted.

For legacy table blocks (`table_data=None`) and all non-table blocks the
existing `SHA256(normalized_content)[:16]` formula is unchanged.

## ExtractionMethod namespacing

Extraction methods follow a `<format>.<variant>` convention. The format
prefix matches the parser's file type; the variant describes the extraction
strategy within that format:

    xlsx.native   — openpyxl cell API
    xls.native    — xlrd cell API
    csv.native    — Python csv module
    tsv.native    — Python csv module (tab delimiter)
    docx.native   — python-docx table/cell API
    html.native   — BeautifulSoup th/td traversal
    pdf.ruled     — (future) ruled-line detection
    pdf.booktabs  — (future) booktabs-style detection
    pdf.whitespace — (future) whitespace column splitting
    pdf.stitched  — (future) page-break table stitching

## HTML row groups and limits

Native HTML tables use explicit source rows. A row span ends at its row
group boundary. Zero spans the remaining rows of that group. The parser
does not invent implied rows. When cells overlap or an effective span
exceeds 50 rows or columns, the parser retains nonempty visible text as a paragraph
with `table_span_fallback` metadata. The document reports
`W_HTML_TABLE_SPAN`. The fallback has no grid or inferred cell relationships.

The same fallback applies to unsupported row wrappers and grids wider than
1,024 columns or larger than 100,000 rectangular positions, including blanks.
Nested tables inside cells contribute text only. Native HTML captions travel
with the table and repeat with its chunks. Recovered cells outside an owned
row use the text fallback. Hidden attributes, CSS and shadow DOM visibility
are not evaluated. Skipped template subtrees can include declarative shadow
content. W_HTML_DEPTH signals deep container text fallback.

Simple definition pairs, including explicit div groups, use key/value entries.
For shared, empty or incomplete groups, the parser keeps each group in one
labeled text block and reports W_HTML_DEFINITION_GROUP. The marker [empty]
represents a term or definition with no extracted text. A literal [empty]
or a value beginning with "Literal - " gets a "Literal - " prefix. Each
member occupies one source line. Content between members stays in order
without receiving an inferred role. Inner formatting can be lost. List markers
preserve literal source order. Reversed lists may retain literal indentation.
W_HTML_LIST_RENDERING flags common cases where
Markdown can change indentation, numbering, signs or continuation ownership.
The warning is heuristic. W_HTML_LIST_TEXT reports text-only fallback
for content outside list items. When nesting exceeds 100 levels or 400
indent columns, W_HTML_LIST_DEPTH reports reduction to text.
Inline HTML in list, cell and definition text preserves adjacent digits.
Superscripts and subscripts use ^(...) and _(...) as text conventions without
evaluating expressions. Definition images use alternate text or [image]
without resolving the image. Malformed lists and definitions can lose their
hierarchy. Warnings are not a guarantee of browser-equivalent output.

The range planner reuses one grid per table. When the header character
count times the number of body rows exceeds 8,000,000 for a multi-row
split, the chunker keeps the table intact to bound repeated header work.
Chunk token targets and over_budget describe size only. They do not certify
completeness. Consult document warnings for omissions and preview limits.

## Formula handling (XLSX only)

A pristine empty sheet retains its heading without an invented data row.
An empty preview does not prove that the entire sheet is empty. Streaming
cannot distinguish all uncached formulas from blanks. W_XLSX_CHART_SHEET
reports skipped chart tabs. Compact previews with custom formats report
W_XLSX_COMPACT_FORMAT because the stored values can omit display-only units
or scaling. Ordinary merged cells stay on the table path. The structured
spans are authoritative for the extracted grid. Markdown can show blanks
under a span, including at a chunk boundary.

For XLSX files up to and including the large-file threshold (10 MiB), the parser performs
a dual load:

1. `data_only=True` — retrieves cached display values.
2. `data_only=False` — retrieves expressions and special formula definitions.

`TableCell.formula` holds the expression when available. The display uses
the cached value, including zero, or falls back to the expression with
`W_XLSX_FORMULA_NO_VALUE`. The preview clips both cached and fallback displays after 80 characters,
adding an ellipsis and W_XLSX_CELL_LIMIT. The stored formula remains intact.
The parser does not calculate or verify results.
`W_XLSX_FORMULA_UNAVAILABLE` reports incomplete expression access.

For ordinary tables with non-default number formats, a separate read-only
pass checks the original style references within the preview. The parser
omits codes it cannot confirm and emits `W_XLSX_NUMBER_FORMAT_UNAVAILABLE`
once per affected sheet. A verified reference does not establish the intended
unit or validate the workbook's displayed results. Format strings may contain
literal text. This check cannot reverse prior type conversions by the reader.

Array formulas store their expression at the anchor cell. Excel data table
definitions provide no expression string, so `formula` stays null and
`W_XLSX_FORMULA_DATA_TABLE` counts the visible definitions per sheet.
Both kinds preserve `formula_kind` (`array` or `dataTable`) and the source
`formula_range` in the anchor's metadata. The range is unvalidated and can
be null when absent. The block checksum excludes this metadata, so equal
checksums cannot establish that formula ranges match. The parser does not
expand the range or copy the formula into other cells.

For files above the threshold (`read_only=True` mode) and for XLS files,
formulas are not extracted and `span_detection` is `"unsupported"`.
Streaming XLSX emits one `W_XLSX_STREAMING_LIMIT` notice per workbook.
It describes a mode limitation even when the workbook contains no formulas.
An empty display in this mode can mean a missing cached result.

For apparent two-column label/value data promoted to a table to retain
formulas, the first pair is data. The table has no semantic headers. A blank
Markdown header keeps the first pair out of repeated headers in split chunks.
When formulas cannot be read, compact entries may show the label and an
empty value. Compact entries carry no number formats. A unit present only in
a format string may be absent from display, retrieval text and checksums.

Streaming inspects one additional row within the first 20 columns without
exporting it. A missing or contradicted extent sets omitted_rows to null
and omitted_rows_basis to unknown. Otherwise streaming counts are declared
estimates, not measured totals. Gaps beyond the probe can hide further data.

## Known limitations

- **Merged cells in XLSX read-only mode**: when a file exceeds the large-file
  threshold, openpyxl is opened in `read_only=True` mode. Merged cell ranges
  are not available in this mode; spans are not detected.
- **PDF tables**: structured table extraction for PDF is not yet implemented.
  PDF table blocks continue to use `table_data=None` with content-based checksums.
- **PPTX, ODF**: these parsers have not yet been migrated to the structured model.
