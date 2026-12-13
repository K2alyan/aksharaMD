# Ruled table review on native PDF pages

`W_RULED_GRID_REVIEW` is an experimental, unscored prompt to inspect a
one-based source page. In the written validation report look for the page
and the reason `populated_ruled_grid`. A table-like grid is visible in the
source geometry, but no corresponding table block was emitted for that page.
The values may still be present as prose. Open the source page and verify
the row and column relationships before using those values.

## Boundaries

The native pre-screen reuses lines from the existing drawing traversal and
visible text spans from the existing raw page. It requires an interior
divider and at least two row bands populated on both sides. Parallel lines
alone do not qualify. The extra check declines rotated pages, more than 256
horizontal edges or more than 50,000 vertical edges times the sum of horizontal
edges and spans. These limits constrain only the new search.

The check targets pages where native table detection returned zero grids.
Detected candidates remain subject to the existing later V2 geometry check,
which can abstain or fail to run. No new detection call is made. The validator
checks final table pages after fallback, cleaning and optimization. It honors
typed and legacy source pages, as well as continuations absorbed in a legacy
stitch. Page hints survive even when output contains no blocks. Existing
missing-page and page-specific table alerts take precedence. An unlocalized
document warning cannot identify the affected page in a multipage document.

No warning means no conclusion. Borders, diagrams and forms can resemble
tables. The check does not assess borderless or image-only structures, prove
a detected grid was recovered, verify every table on a page, resolve unknown
lineage, change readiness or certify completeness. No raw cell content is
included in the warning. This is a bounded diagnostic related to #117. The
document classifier and rejection policies are unchanged.

## Development evidence

The two generated species PDFs in `tests/test_objective_c580b3e33cdb.py`
contain Species / Count, fox / 17 and hare / 32 with four horizontal rules
and a shared divider. On develop d66db9b, full compilation emitted paragraphs
without a table. The horizontal-rule fallback rejected short animal names
as word fragments. All labels and numbers survived. This confirms a loss of
explicit table structure only. No mocked detection, forced omission or
classification change was used to establish this result.

| Windows backend | Full page | Compact page |
|---|---|---|
| PyMuPDF 1.28.2 | Silent at 87 | Existing geometry warning at 69 |
| PyMuPDF 2.2 | Existing geometry warning at 69 | Silent at 87 |

The newly exposed cases receive the review warning at 87. Existing geometry
warnings remain unchanged. The layouts are controlled counterexamples, not
a population sample. An open-sided Otter/Eagle variant recovered a table
on both backends, so a backend miss alone is insufficient evidence.

The separate 24-page matrix supplies downstream states to isolate the
warning logic. Eight uncovered controls include one existing alert and
seven new page alerts. Eight covered controls include typed and legacy
continuations. Eight non-table controls include empty grids, forms, frames
and prose. Two per group were withheld from the implementer. The supplied
states test routing, not the frequency of real extraction failures.

Run from the repository root with `python -m pytest tests/test_objective_c580b3e33cdb.py -q`.
