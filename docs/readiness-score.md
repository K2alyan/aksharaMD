# AI Readiness Score

Every AksharaMD compilation returns a **0–100 AI Readiness Score** alongside the extracted content. This legacy heuristic combines a format baseline with adjustments for implemented extraction signals. It is not a measurement of semantic preservation, structural completeness, or downstream answer correctness. A high score can coexist with undetected omissions or incorrect associations.

This score belongs to the compilation path. Default `assess` returns schema-1.1 bounded text/literal evidence and dispositions instead; the exploratory source/PDF API returns separate schema-2.0 observations. See the [interface boundaries](../README.md#how-it-works).

## Quality Bands

| Band | Score range | Meaning |
|------|-------------|---------|
| **HIGH** | ≥ 85 | High heuristic score after the format baseline and modeled adjustments; unmodeled defects remain possible. |
| **OK** | 70–84 | Intermediate heuristic score; inspect the warnings and evidence behind it. |
| **RISKY** | 50–69 | Lower heuristic score; investigate the signals that contributed. |
| **POOR** | < 50 | Lowest heuristic band; prioritize investigation or remediation. |

The names and thresholds remain compatible with existing callers. They are not calibrated safety or completeness labels. HIGH does not mean no review is needed, and a low score does not prove the output is unusable for every task.

## Using diagnostics in an ingestion policy

Use the score to prioritize inspection or trigger a diagnostic threshold. Approve ingestion using source-grounded checks and task-specific evaluation that you have validated independently. No score-only auto-ingestion policy is established here. Missing warnings and EXTRACTED block labels do not supply that missing evidence.

```python
from aksharamd.compiler import Compiler

compiler = Compiler(output_dir="output")
text, ctx = compiler.compile_to_string("report.pdf")

print(ctx.manifest.readiness_score, ctx.manifest.quality_band)
for note in ctx.manifest.confidence_notes:
    print(note)

# Application hooks, not AksharaMD APIs. The review checks source/task
# requirements independently of the readiness score, including for HIGH.
if application_review_accepts("report.pdf", text, ctx):
    embed(text)
else:
    route_to_review_queue("report.pdf", ctx)
```

---

## How the Score Is Computed

The score starts from a format-quality baseline, then adjustments are applied based on extraction signals.

### Format baselines

| Format | Baseline | Notes |
|--------|----------|-------|
| Markdown, plain text, source code | 93–95 | High baseline for text inputs; transformations still need validation |
| CSV, YAML, TOML | 90–95 | Structured data; all content is text |
| PDF (text layer), HTML | 87 | Good but subject to layout and encoding issues |
| XLSX | 85 | Spreadsheet; empty cells and merged ranges may be lost |
| XML, JSON | 82–88 | Depends on schema complexity |
| DOCX | 83 | Generally reliable; tracked-changes and some embedded objects not extracted |
| EPUB, PPTX | 78–80 | Layout recovery is partial for complex templates |
| Email (EML, MSG) | 78 | Body text reliable; calendar objects and S/MIME may not parse |
| RTF | 63 | Lossy conversion; images and complex tables not preserved |
| Legacy Office (DOC, PPT) | 62–65 | Requires LibreOffice; conversion quality varies |
| Archives (ZIP, TAR) | 65–68 | Text files extracted; binary files listed but not decoded |
| Images, audio | 68–75 | Requires OCR or Whisper extras for content extraction |

Formats not in the table default to 72.

### Score adjustments

Penalties are applied for extraction problems detected during parsing and validation:

| Signal | Penalty | Condition |
|--------|---------|-----------|
| Parse errors | up to −30 | Each error costs −12, capped at −30 |
| Missing pages | up to −38 | Each missing page costs −4; −8 additional if ≥50% of pages are image-only |
| `OCR_REQUIRED` | up to −40 | Scales with fraction of image-only pages; suppresses `NEAR_EMPTY_OUTPUT` and `LOW_TEXT_DENSITY` to avoid double-counting |
| `NEAR_EMPTY_OUTPUT` | −25 | Document produced near-zero content relative to page count |
| `LOW_TEXT_DENSITY` | −20 | Extracted text is sparse relative to page count |
| `GLYPH_ARTIFACTS` | −25 | CID font artifacts detected; extracted text is likely garbled |
| `REPEATED_CONTENT` | −8 | Headers, footers, or boilerplate not fully removed |
| `TOKEN_BLOAT` | −8 | Unusually high tokens per page; possible duplicate extraction |
| `LARGE_BLOCK` | up to −10 | Unusually large blocks suggest layout merge failure |
| No headings (multi-page) | −6 | Document structure may be flat or not preserved |
| Auto-generated table columns | up to −5 | Tables may be visual/scanned with no header row |
| `W_MULTICOLUMN_ORDER` | cap at 69 (RISKY) | Multi-column reading order likely incorrect; content may be interleaved between columns |
| `W_HEADER_FOOTER_TABLE_GARBLED` | cap at 84 (top of OK) | A table near page furniture may not be a genuine table; softer cap while the signal's evidence base is experimental |
| `W_TABLE_MISSING` | cap at 69 (RISKY) | Leader-dot density indicates a table of contents or table was flattened to prose |
| `W_ENCODING_ARTIFACTS` | cap at 69 (RISKY) | XML tag residue or replacement-character (`�`) density indicates encoding/segmentation pipeline failure |
| `W_IMAGE_ONLY_TEXT_BAR_FAIL` | cap at 69 (RISKY) | PDF is fully image-only (scanned, zero text-layer pages); any extracted text is OCR output and cannot be treated as HIGH-fidelity |
| `W_TABLE_EXPECTED_NOT_EXTRACTED` | cap at 84 (top of OK) | One or more pages had table candidates rejected by the quality filter with corroborating caption/numeric-alignment signals; softer experimental cap |

The final score is clamped to [0, 100].

**Caps vs penalties.** A cap sets the maximum score when a warning fires (e.g. `min(score, 69)`); a penalty subtracts a fixed amount. Caps are used when a warning indicates a structural extraction problem that should always route the document out of a specific band, regardless of format baseline.

---

## Warning Codes

Warning codes appear in `validation.json` and in the CLI output when the score drops below HIGH. Each code has a recommended action.

### `OCR_REQUIRED`

The document is a scanned PDF or image-based page, and OCR is not installed.

**Action:** Install the OCR extra and rerun.
```bash
pip install "aksharamd[ocr]"
# Also install Tesseract 5+ at the OS level: https://github.com/tesseract-ocr/tesseract
```
For image tables, use `[vision]` instead (Marker neural layout model).

### `NEAR_EMPTY_OUTPUT`

The compiled output is nearly empty relative to the document's page count.

**Action:** Check whether the document is encrypted, image-only, or in an unsupported encoding. If scanned, install `[ocr]`.

### `LOW_TEXT_DENSITY`

Extracted text is sparse (fewer characters per page than expected).

**Action:** Same as `NEAR_EMPTY_OUTPUT`. If OCR is installed but not helping, the scans may be low-resolution — try `AKSHARAMD_OCR_DPI=300`.

### `GLYPH_ARTIFACTS`

The PDF uses non-embedded fonts. Extracted text contains CID placeholder glyphs instead of readable characters.

**Action:** The source PDF is the problem. If you have access to the original, re-export from the source application with fonts embedded. If not, the `[vision]` extra (Marker) may extract readable text from the page images.

### `REPEATED_CONTENT`

Headers, footers, or running heads appear on multiple pages and were not fully deduplicated.

**Action:** Review the output for repetitive boilerplate. The token optimizer removes common repeating lines, but some patterns may not be caught. Manual post-processing may be needed for documents with aggressive headers.

### `TOKEN_BLOAT`

The document produces far more tokens per page than typical for its format.

**Action:** The source document may have unusual formatting, large embedded tables, or failed deduplication. Inspect `document.json` for unusually large blocks.

### `ENCRYPTED_PDF`

The PDF is password-protected and could not be decrypted.

**Action:** Decrypt the PDF before compilation. `aksharamd compile` cannot handle encrypted PDFs.

### `MISSING_PAGE`

One or more pages produced no extractable content.

**Action:** If the document is a hybrid PDF (some text pages, some scanned pages), install `[ocr]` or `[vision]` to handle the image pages. The warning message includes the count of affected pages.

### `W_MULTICOLUMN_ORDER`

**Maturity:** candidate  |  **Effect:** caps readiness at 69 (RISKY band)

Fired when the multi-column reading-order validator detects that block sequence on one or more pages likely interleaves content between adjacent columns. Precision on the calibrated fixtures is 100%; recall is currently ~40% (some span-level interleaving is not detected at block level).

**Action:** The output text is present but may be out of reading order. For RAG on order-sensitive queries, consider re-running with a layout-aware backend. For factoid retrieval, the output is often still usable — verify against a sample query before ingesting at scale.

### `W_HEADER_FOOTER_TABLE_GARBLED`

**Maturity:** experimental  |  **Effect:** caps readiness at 84 (top of OK band)

Fired when a table block is detected in the top or bottom margin of a page and its cells are short-fragment-heavy — a pattern that typically indicates running headers, page numbers, or column titles being misclassified as tabular data. The cap is deliberately softer than other alerting warnings because the signal is still calibrated on a small evidence base.

**Action:** Inspect the flagged table blocks. If they represent page furniture rather than genuine tables, downstream table-aware chunking should either filter them or treat them as headers.

### `W_TABLE_MISSING`

**Maturity:** candidate  |  **Effect:** caps readiness at 69 (RISKY band)

Fired when leader-dot sequences (runs of `. . . .` or `.....`) in the output indicate a table of contents or a table was rendered as tab-separated prose and the parser did not recover its structure. The detector fires when either `leader_dot_lines >= 3` or `total_leader_dot_matches >= 5` across the document; the second condition catches TOCs emitted on a single smushed line.

**Action:** The output is present as prose but its structural meaning is lost. For structured retrieval, re-parse with a layout-aware backend or manually reconstruct the missing table.

### `W_ENCODING_ARTIFACTS`

**Maturity:** candidate  |  **Effect:** caps readiness at 69 (RISKY band)

Fired when either XML tag residue (numeric-suffixed fragments like `</pt192>` or `<tspan42`) appears at density `>= 3` matches, or replacement characters (`�`) appear at density `>= 0.005` (0.5%). Both are direct evidence of the encoding or segmentation stage of the parser failing on part of the content.

**Action:** Compiled content is partially corrupt or missing. If the source is a scanned PDF, install the `[ocr]` or `[vision]` extras. If the source is text-native, try a different backend or convert the file upstream.

### `W_IMAGE_ONLY_TEXT_BAR_FAIL`

**Maturity:** candidate  |  **Effect:** caps readiness at 69 (RISKY band)

Fired when a PDF is classified `scanned` (image_ratio ≥ 0.80) AND every page is image-only (`text_pages == 0`). This is the "text-only bar": even when OCR runs successfully, the extracted content is not verbatim source text and cannot be treated as HIGH-fidelity for the text-only consumption path.

Fires independently of OCR state. When OCR is unavailable, `OCR_REQUIRED` also fires — the two warnings coexist and the deduction for this cap is suppressed via the standard "score already <= cap" pattern.

Multimodal consumption (via `compile_to_multimodal()`) with the image assets is a valid alternative but is not scored as HIGH by the current readiness policy. Multimodal-target scoring is deferred.

**Action:** For text-only consumption, verify the OCR output manually or use a document with a real text layer. For multimodal consumption, the page image bytes are captured and can be routed to a vision-capable model.

### `W_TABLE_EXPECTED_NOT_EXTRACTED`

**Maturity:** experimental  |  **Effect:** caps readiness at 84 (top of OK band)

Fired when one or more pages had table candidates rejected by the quality filter AND corroborating text signals (captions, numeric-column alignment, leader-dot rows, document archetype) confirm a table was expected on that page. See `aksharamd/scoring/table_expectation.py` for the multi-family signal logic.

The cap is softer than the candidate-tier warnings (84 rather than 69) because the detector's evidence base is still narrow — it correctly flags rejected-but-corroborated candidates on Phase 4 dev-split docs `fqr-retail-blackrock`, `ikea3`, and `VRSK`, but broader precision is not yet measured.

**Action:** Inspect the flagged pages. If a real table was missed, the source PDF likely needs a different table extraction strategy (or a layout-aware backend such as `[vision]`).

### `W_PREVIEW_LIMIT`

This candidate warning carries no readiness penalty. It identifies a limit
on the JSON or JSON Lines preview. Check the original before using a value
outside the preview or treating a record count as coverage. HIGH readiness
does not establish completeness.

### `W_PARSE_PARTIAL`

**Maturity:** candidate | **Current penalty:** 0

For `.jsonl` and `.ndjson`, this warning means at least one record parsed and
at least one failed. The parser skips failed records. Check `validation.json`
for the number skipped (`failed_record_count`), the number of non-empty records
(`record_total`) and the first failure's one-based file line (`error_location`).
Blank lines count toward the location only. The warning excludes record text.

Review the source before ingestion even if readiness is HIGH. The existing
output is a sample and a successful parse does not establish completeness.

### `W_PARSE_FALLBACK`

**Maturity:** candidate  |  **Current penalty:** 0 (informational; scoring effect deferred to a future release — see GitHub issue `#41-B`)

Emitted when a format-specific parser attempted a strict parse, failed, and the compiler preserved the input as raw text so the recoverable content isn't lost.

Currently fires for:

- `.json` — when `json.loads()` raises `JSONDecodeError` on the whole file. The document is emitted as a single fenced `json` code block containing the raw text.
- `.jsonl` / `.ndjson` — when **every** non-empty record fails strict parse. The parser preserves up to 50 non-empty lines as paragraphs. Mixed results emit `W_PARSE_PARTIAL` instead.

Metadata (attached to the `ValidationIssue`):

```json
{
  "parser":            "json_parser",       // or "jsonl_parser"
  "source_format":     "json",              // or "jsonl" / "ndjson"
  "exception_class":   "JSONDecodeError",
  "error_location":    "line 1 col 12",     // for JSON; "file line N" for JSONL
  "record_total":      3,                    // JSONL only
  "failed_record_count": 3,                  // JSONL only
  "warning_maturity":  "candidate"
}
```

The metadata deliberately excludes raw file contents, the failing snippet, and exception message strings. A regression test in `tests/test_parsers/test_parse_fallback.py` locks that in.

**Action:** If you rely on `--min-readiness-score` as an ingestion gate, treat `W_PARSE_FALLBACK` as an early signal that a document routed to a structured parser will only be indexed as raw text. In Phase 1 the readiness score is unchanged, so gates continue to behave as before; when the scoring effect ships in a future release the band for these documents will drop from HIGH to OK.

### `W_PDF_ATTACHMENT_IGNORED`

**Maturity:** candidate  |  **Current penalty:** 0 (observational; scoring effect deferred — see GitHub issue `#51`)

Emitted when a PDF carries one or more embedded file attachments (payloads stored in the PDF's `/EmbeddedFiles` catalog entry, separate from page content) and AksharaMD does not extract those payloads. Without this signal, a HIGH readiness on an attachment-bearing PDF would silently misrepresent the compiled output.

Detection is via PyMuPDF's `embfile_count()` on the primary parse path. The rare pdfplumber fallback path (triggered by xref/metadata corruption) does not run attachment detection because the catalog is also unreliable there.

Metadata (attached to the `ValidationIssue`):

```json
{
  "attachment_count":  1,
  "backend":           "pymupdf",
  "warning_maturity":  "candidate"
}
```

The same fields are also mirrored on `Document.metadata["pdf_attachment_diagnostics"]` so consumers can inspect the count even when no warning fires (`attachment_count: 0`).

Deliberately excluded: attachment filenames, attachment bytes, filesystem paths, PDF metadata strings, and any other attachment-side content. Regression tests in `tests/test_plugins/test_pdf_attachment_warning.py` lock the count-only privacy stance in.

**Boundary:** AksharaMD currently detects but does not extract PDF attachments. The primary PDF page content may compile successfully at HIGH readiness while the attached payloads are dropped. Downstream users must not assume the compiled output contains attachment contents. Adding an extraction path is out of scope for #51 and is tracked separately.

**Action:** If the attachment payload is part of the document you need to ingest, extract it out-of-band (e.g. `pdfdetach -saveall in.pdf out/`) and compile the payloads separately. If you rely on `--min-readiness-score` as an ingestion gate, treat `W_PDF_ATTACHMENT_IGNORED` as a signal that the compiled output is not attachment-complete.

---

## Reading Quality Notes

The CLI displays quality notes in the "Extraction Quality" panel when the score is below HIGH. The Python API surfaces them via `ctx.manifest.confidence_notes`. Notes are plain English and actionable — they describe exactly what was detected and what to do.

```python
for note in ctx.manifest.confidence_notes:
    print(note)
# Example output:
# Extracted: 42 paragraph(s), 8 heading(s) (H1, H2, H3), 3 table(s).
# PDF classified as: hybrid PDF (mixed text and image pages) (4 image-only page(s)).
# 4 of 18 pages have no extractable text (22%) — OCR was applied where possible; verify output accuracy.
```

---

## False Positives and Known Limitations

- **Dense code documentation** (e.g. API reference PDFs with many pages of short function signatures) may score lower than the extraction quality warrants, because the low character-per-page ratio triggers `LOW_TEXT_DENSITY`.
- **Slide decks** with heavy use of graphics and minimal text will score in the RISKY range even when the text that exists is extracted correctly. The score reflects modeled signals and cannot determine whether content is missing.
- **Audio transcriptions** via Whisper start from a baseline of 72 and score based on token density. Transcription accuracy is not directly measured by the score.
- **RTF** always starts at 63 because the `striprtf` library is inherently lossy. Even a perfect RTF conversion will not exceed OK.
