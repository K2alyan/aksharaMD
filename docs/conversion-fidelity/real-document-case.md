# Real-document case: USGS Federal Register meeting notice

**Case `usgs-fr-2025-12869`** is a born-digital, three-column government publication. The two PDF pages contain notices from multiple agencies. The target is the USGS volcano advisory committee notice, which begins at the bottom of the right column on PDF page 1 and continues down the left then middle column on PDF page 2. The adjacent distinct notices make misplaced dates and other cross-column text visible.

- Credit: U.S. Geological Survey, Department of the Interior, Federal Register **90 FR 30662–30663**, July 10, 2025, document **2025-12869**. [GovInfo record](https://www.govinfo.gov/app/details/FR-2025-07-10/2025-12869) · [Official PDF](https://www.govinfo.gov/content/pkg/FR-2025-07-10/pdf/2025-12869.pdf)
- Pinned source SHA-256: `bf69ab88624c30e192a68e70fedefd77456a74cec0ea495c27c26281633a8f6d`. The source is **222,529 bytes**, with printed pages 30662 and 30663. The existing cache copy at `corpus/eval_v1/federal_register/2025-12869/2025-12869.pdf` matched its acquisition manifest and the pinned digest. Fresh checkouts can obtain that exact PDF from GovInfo and verify against the digest. Keep the source and generated files outside version control.
- The target text is an official USGS notice. GovInfo describes United States Government works as public domain in the US and notes that publication alone does not clear third-party content. This case uses the credited agency's notice, with adjacent notices serving only as reading-order and association controls. [GovInfo copyright policy](https://www.govinfo.gov/about/policies) · [USGS copyright policy](https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits)

## Source expectations frozen before conversion

I rendered and visually inspected both pages of the cached official PDF, then recorded these checks before opening any output from the converter. Check the user-facing Markdown and block JSON independently. Normalize line breaks, repeated whitespace, typographic dashes, and display-only emphasis when comparing text. Preserve negation, heading and list roles, and the association of all dates and times with the target notice.

| ID | Dimension | Source location | Expected observation |
|---|---|---|---|
| FR-1 | Structure | PDF p1, lower right, below USGS docket `GX25GH00COM0000` | The public meeting title for the National Volcano Early Warning System Advisory Committee is discernible as the notice heading. The next content belongs to its agency/action/summary. |
| FR-2 | Reading order | PDF p1 lower right to p2 upper left, then p2 upper middle | Within the target notice the order is title → summary → dates → agenda → public disclosure. The neighboring National Park Service notice follows the target signature and document number. |
| FR-3 | Text | PDF p2 left column, supplementary information | The complete sentence “The meetings are open to the public.” remains present under the target notice. |
| FR-4 | Structure and text | PDF p2 lower left, under `Agenda Topics` | Five distinct list items remain ordered. The topics are the USGS volcano program, the Volcano Science Center and observatory system, policy, plan development, and public comments. |
| FR-5 | Meaningful values | PDF p2 top left, `DATES` | The two virtual meetings are July 29 and July 30, 2025, each from noon to 3 p.m. Eastern Daylight Time. Preserve both dates, the association of the time window with each date, and the shared timezone. |
| FR-6 | Meaningful values and scope | PDF p2 upper left, `ADDRESSES`; neighboring start at lower middle | The target registration deadline is July 24, 2025. The adjacent notice's August 11, 2025 date belongs to repatriation. It cannot serve as a value for the USGS notice. |

Record **pass**, **fail**, or **unassessed** per check and artifact. A clear wrong role, lost phrase, wrong order, or broken date association fails. Record ambiguous evidence and its cause as unassessed. Keep the output location or the observed omission as evidence. These are targeted checks on one document family.

## First offline observation

The local checkout, based on `66bc6fc13916ec38ae35909cc5af3bde49544eb8` plus the working-tree conversion changes, produced Markdown and structured JSON. Both artifacts passed four targeted checks and failed two. The failing checks distinguish loss of structure from survival of the words and values.

| ID | Markdown | Block JSON | Observation |
|---|---|---|---|
| FR-1 | Fail | Fail | Lines 51–53 place the partial title in bold paragraph text and make only its final word, “Committee,” a heading. JSON paragraph `001303245cf780a2` contains the partial title with the docket identifier. |
| FR-2 | Pass | Pass | The checked anchors occur in sequence at Markdown lines 51, 57, 61, 69, and 81. In JSON the chain runs from `001303245cf780a2` through `7ed2dca962d3da7c`, `97db4ac9a1c85a7e`, and `5fae695a20ed48a4` to `d99d3a3bbcbf0522`. Other text between these anchors can still be misplaced. |
| FR-3 | Pass | Pass | The sentence survives in Markdown line 61 and JSON paragraph `97db4ac9a1c85a7e`. |
| FR-4 | Fail | Fail | All five topics remain in order in Markdown line 61 and JSON paragraph `97db4ac9a1c85a7e`. They are flattened into inline text. |
| FR-5 | Pass | Pass | Markdown line 61 and JSON paragraph `97db4ac9a1c85a7e` retain both dates, both time windows, and Eastern Daylight Time in the same schedule. |
| FR-6 | Pass | Pass | Markdown lines 61 and 83 retain the registration deadline and the separate repatriation date. JSON associates them with the corresponding paragraphs `97db4ac9a1c85a7e` and `b7ab0ab437d321d1`. |

The converted prose has defects outside these checks. For example, the output inserts “at least” inside “Federal Advisory Committee” in the notice summary. The compiler also warned about table geometry on page 1. That table belongs to the preceding notice and was outside this case's annotation scope. A human lookup session remains to be run.

To reproduce, verify the cached PDF hash first, then run the normal CLI from the checkout with a fresh output directory. The Python entry point shown below invokes the same command registered as `aksharamd` and resolves the checkout's code.

```powershell
$source = 'corpus/eval_v1/federal_register/2025-12869/2025-12869.pdf'
(Get-FileHash -Algorithm SHA256 -LiteralPath $source).Hash.ToLowerInvariant()
python -c "from aksharamd.cli import main; main()" compile $source --output output/conversion-fidelity-usgs-replay
```

The inspected outputs are local in `output/conversion-fidelity-usgs-49916/2025-12869/`. Observed SHA-256 values were `a5e7e6612bf1d2f4afe4276f5a8701f77595edc4ab3a0a27b230e553cd252398` for Markdown and `cb503d49a7af141c298b7b901281d5de17f45729a25b3d15921b3facd6f20e6b` for JSON. Document JSON can include run-specific metadata.

The lookup baseline is local at `output/conversion-fidelity-usgs-49916/baseline.txt`. It uses the demo's plain-text extraction, PyMuPDF `page.get_text()` in page order. Its SHA-256 is `104f4ddd5cec41210afd1b15f4e29f4de6786f8d9cd0037bb9faa4fccec82119`.

## Replay after the structure fixes

The same pinned PDF now passes all six declared checks in each export. The complete notice title is one heading, and the five agenda topics remain distinct list items. The following accommodations text stays outside the list. Meeting dates, time windows, timezone, and deadline still pass their association checks. The evaluator also catches missing roles, wrong dates or pages, and leakage of the neighboring notice's date in its test controls.

```powershell
python -m benchmarks.conversion_fidelity --case usgs-fr-2025-12869 --source corpus/eval_v1/federal_register/2025-12869/2025-12869.pdf --output-dir output/conversion-fidelity-usgs-replay-2
```

The [local replay report](../../output/conversion-fidelity-usgs-final/report.json) records the exact source and export hashes and finding locations. The [updated Markdown](../../output/conversion-fidelity-usgs-final/converted/document.md) can be used with the same PDF and plain-text baseline for a lookup session. Use the output path from the command for a new reproduction. The replay verifies these six observations. The full prose and layouts outside the notice still need separate checking.

## Summary sentence check

`FR-7` adds one independently source-checked sentence in the target SUMMARY on page 1. In the previous export, the preceding notice's words “at least” landed inside “Federal Advisory Committee.” Both previous artifacts pass the original six checks and fail this new one. After the parser assigns each native line to a column as a unit, the target sentence remains contiguous. The [new pinned replay](../../output/conversion-fidelity-usgs-source-lines/report.json) verifies all 14 checks across both artifacts. The dates and registration deadline keep their original expected values and section scope.

## Contact values across source lines

Two new source checks inspect the target CONTACT field on PDF page 2, printed page 30663. `FR-8` requires the complete email token introduced by “by email at.” `FR-9` requires the complete telephone number after “by telephone at.” The source wraps both values onto the next line within the same block. The previous Markdown and JSON each inserted a space inside both values, even though the first seven checks still passed. The checks reject extra characters, embedded spaces, and values borrowed from outside the target field.

The [contact replay](../../output/conversion-fidelity-product-replay/usgs-fr-2025-12869/report.json) checks all nine observations in both exports. The [converted Markdown](../../output/conversion-fidelity-product-replay/usgs-fr-2025-12869/converted/document.md) keeps the complete email and phone number contiguous, so both can be copied as values. The [plain-text baseline](../../output/conversion-fidelity-product-replay/usgs-fr-2025-12869/baseline.txt) keeps the original line breaks inside them. This comparison demonstrates one concrete difference in the output. Reader lookup time has yet to be measured.
