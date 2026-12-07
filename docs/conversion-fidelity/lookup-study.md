# Human lookup study

> **Status:** Ready to rehearse with the offline demo. No participant observations have been collected.

The study asks whether a reader can find a correct value and its context more easily in AksharaMD Markdown. The [conversion fidelity design](design.md) covers whether the underlying artifacts preserve format, text, and values.

## Rehearse with the offline demo

1. Open the demo's `source.pdf`, `baseline.txt`, and `converted/document.md` from the same run. Check the headings and values against the rendered PDF before the session. Store the answer key and the expected source regions privately. Keep the conversion report and structured JSON out of the participant's view.
2. Use an ordinary PDF viewer for the source, a text viewer for plain text, and rendered Markdown for the conversion. Verify that all three viewers offer scrolling and literal search with comparable controls. Reset zoom, scroll position, and search history. Use the same device, screen, and instructions. Give the participant only the assigned representation.
3. Give the participant one task at a time from the list below. Ask for the value, its sign and unit, and enough context to show where they found it. A PDF page and table, or a text/Markdown section and row/column or nearby excerpt, can supply equivalent evidence. Begin timing when the task appears. Stop at submission or **90 seconds**. Provide no hints and allow no switching representations. Record permitted search and any accessibility accommodations. Give no correctness feedback between tasks.
4. Review each submission against the private answer key and the cited context. Mark it correct if the figure, sign, unit, row, region, and period are supported. Record wrong or unsupported answers, explicit absence, timeouts, and unavailable artifacts separately. Keep the task in the denominator even if conversion failed or the relevant evidence is absent. Leave time to a correct answer blank when no correct answer was submitted. Record search friction or a misleading section title as an observation.

Rehearsal tasks for the **Regional Operations Report**:

- What was the South Region's 2025 operating margin? Include the sign and unit shown, and identify the table and entry.
- What was the North Region's 2024 net adjustment? Include the sign and unit shown, and identify the table and entry.

Use this synthetic report to verify the instructions, timers, viewers, and capture form. Assign one representation per reader. Two tasks from the same report can teach navigation and may share clues. Record rehearsal observations as examples for improving the protocol. Relative speed needs fresh source material.

## A real-document lookup case

The [USGS notice case](real-document-case.md) identifies the source PDF, conversion outputs, and plain-text baseline for a real-document lookup session. Give the reader only their assigned artifact and these prompts:

- When are the two virtual meetings, and what time zone applies?
- What is the registration deadline for the USGS meeting?
- What is the last agenda topic?
- What email address and phone number should a reader use to contact the coordinator? Copy them so someone can use them directly.

Keep the case notes private during the session. The adjacent notices supply realistic distractors for the deadline and address. The agenda and address prompts exercise structure and values that the parser has previously broken. Include this as one document in the balanced study only when the other cases and readers are available.

## Run a comparison on fresh cases

Choose three fresh, comparable documents with source-authored task sets. Freeze the questions, keys, artifact hashes, assignment schedule, time limit, and grading rules before review. Include correct lookup, meaning-sensitive numeric lookup, and a source-verified absent item across the task sets. An absence response earns credit only when the task is actually unanswerable from the source. Keep the same tasks for each document across participant assignments. Provide an unrelated practice task so that everyone learns the viewer controls before timing starts.

Use the following schedule for each block of six readers. Randomly assign readers to rows. `P` is PDF, `T` is plain text, and `M` is Markdown. The reader sees each document and representation once. Within a block, every document appears with each representation twice and each representation appears equally often in each session position.

| Assignment | First round | Second round | Third round |
|---|---|---|---|
| 1 | A / P | B / T | C / M |
| 2 | B / M | C / P | A / T |
| 3 | C / T | A / M | B / P |
| 4 | C / M | B / T | A / P |
| 5 | A / T | C / P | B / M |
| 6 | B / P | A / M | C / T |

Report counts of assigned and correct tasks for each arm, then report lookup times for correct submissions alongside those counts. Show the task-level records and compare matching tasks across readers and representations. Preserve dropped and unavailable tasks with reasons. Report conversion setup or repair effort separately. With incomplete counterbalancing or only a handful of readers, report the observed cases and the scope of the sample. A lookup-time improvement warrants a product claim for those tasks only when the answers and supporting evidence also hold up.

## Blank capture form

Copy this section into a private session record. Assign a study ID, record no unnecessary personal data, and use a separate copy of the answer key for grading.

| Field | Record |
|---|---|
| Session ID, date, and assignment row | |
| Device, viewers, and search/accommodation settings | |
| Run identifier or file hashes for PDF, text, and Markdown | |
| Task limit and any protocol deviations | |

| Round | Document | Arm | Task ID | Submitted answer and evidence location | Elapsed seconds | Grade and reason | Time to correct answer | Friction or failure |
|---|---|---|---|---|---:|---|---:|---|
| | | | | | | | | |
| | | | | | | | | |
| | | | | | | | | |

Allowed grades are correct, incorrect, unsupported, timeout, and artifact unavailable. Grade verified absence as correct and retain the absence response in the record.
