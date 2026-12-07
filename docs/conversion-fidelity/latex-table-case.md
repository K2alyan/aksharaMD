# LaTeX public sample table evidence

The source is page 3 of [Two-Column Document with Lorem Ipsum](https://github.com/py-pdf/sample-files/blob/f661fe2192f07716d454a6804657e01405fc55e5/026-latex-multicolumn/multicolumn.pdf), distributed by the py-pdf sample-files project under CC BY-SA 4.0. The PDF SHA-256 is `bdb495e95b3e1afae95013099dc59b0cea047f1fa70f677ee9cb33f10faa1c6c`. The printed page number is 3. This time the evidence target is the table above the blank lower part of the page, inside PDF points approximately `[72, 131, 540, 226]` in top-origin coordinates.

I rechecked these expectations against the rendered source before inspecting the current converted table. An earlier conversion of this sample had already been seen during investigation. The PDF and prior independent source inspection are the basis for the expectations.

## Source expectations

The caption is **Table 1: EU Countries Information**. A single table has five columns and five body rows, with this header and these values.

| Country | Population (millions) | Area (km²) | Capital | Official Language |
|---|---:|---:|---|---|
| Austria | 8.9 | 83,879 | Vienna | German |
| Belgium | 11.5 | 30,689 | Brussels | Dutch, French, German |
| Czech Republic | 10.7 | 78,866 | Prague | Czech |
| Denmark | 5.8 | 42,951 | Copenhagen | Danish |
| Finland | 5.5 | 338,424 | Helsinki | Finnish, Swedish |

Accept `km²`, `km2`, or an equivalent Markdown display of the superscript as the same area unit. A plain `km` loses the area unit. Population is measured in millions. Commas between language names remain inside one cell. Decimal values, comma-grouped integers, country identities, and associations with the five column labels must stay intact.

## Acceptance for a separate table check

- Read the delivered Markdown as Markdown. Verify that the caption identifies one five-column table with a header row and the five body rows above. Check the rendered table and its raw Markdown rows for missing or extra cells.
- Read the delivered JSON independently. Verify one page-3 table block, a semantic header row, 6 rows by 5 columns, and the cell coordinates for each expected datum. The relation might be a caption field or the immediately preceding source caption block. Check that no other table takes that caption.
- Report format and meaningful-data results per artifact. Check that Finland's 5.5 belongs to population in millions, 338,424 belongs to area in square kilometres, and Helsinki and both languages stay with Finland under their own headers. Check the other four rows against the same oracle. Text nearby can help an investigation, while the table checks require explicit cell relationships.
- Include a clean control and controls that merge headers, shift cells to another column, or omit the language column. Retain an unassessed result when artifact structure prevents the needed association from being determined. A visible wrong column count or a known omitted cell is a mismatch.

The existing LaTeX case has eight source text anchors and 30 checks spanning text, order, headings, and JSON pages. This table is a separate evidence target. Preserve the 30-check replay and report table outcomes separately.

## Before the fixes

The [saved LaTeX report](../../output/conversion-fidelity-latex-after-usgs/report.json) records 17 verified checks and 13 mismatches out of 30. Five findings reflect a title split across two heading blocks. Three come from an interrupted Abstract sentence, and three from an interrupted left-column passage. The other two report incorrect order across the observed anchors, including the date after `Abstract`. These counts include separate checks of Markdown and JSON. The two page-2 anchors survive in an interleaved paragraph, so passing those anchors measures only their presence and location.

Page 3 has a distinct failure. Markdown lines 33–39 and JSON block index 16 both deliver a four-column, six-row grid. The header cells read `Country Populati`, `on (millions) Ar`, `ea (km2)`, and `Capital`. The Official Language cells survive in the prose immediately above the grid. The candidate therefore has the language words without the source's table relationships, and the malformed headers obscure population and area units despite preserving the actual numbers in the body rows. The caption also gains a superscript 2 that belongs to the area unit. These are observations against the new source expectations. They do not change the existing 30-check denominator.

## After the fixes

The [text replay](../../output/conversion-fidelity-source-lines/report.json) verifies all 30 unchanged checks. The separate [table replay](../../output/conversion-fidelity-latex-grid/report.json) verifies all eight checks. Both table exports retain the caption, the five headers including `Area (km²)`, and every data cell in its source row and column. The table path requires three aligned rules and a complete native grid with visible cell text and clear column gaps. Exact rule bounds retain the nearby caption. The prose checks still cover only the recorded anchors.
