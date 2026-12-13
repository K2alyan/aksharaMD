# Exploratory V2 source-candidate assessment

`aksharamd.assessment.assess_source_candidate` compares the exact bytes of an
original source with the exact Markdown bytes emitted by any parser. It is an
exploratory contract and does not alter, overwrite, or reinterpret the frozen
V1 readiness score or its results.

The receipt deliberately has no combined scalar. It keeps two evidence groups:

- `candidate_intrinsic`: existing Markdown fence-balance and text-integrity
  checks, evaluated without making claims about the source.
- `source_comparison`: source-identity binding, PDF text-token retention, and
  PDF table-signature retention.

Source identity is provenance evidence only. It never contributes a quality
PASS. A source-comparison group is `UNDETERMINED` when any applicable,
group-required preservation detector abstains, even if the declared source hash
matches. A directly observed substantive failure remains a failure.

Each detector reports its ID and version, scope, eligibility, whether it was
activated or abstained, a verdict, a detector-local score when activated, raw
measurements, and finding codes. An abstention always contains a reason and is
never assigned a score. Receipt model field bindings are frozen and strict, and
reject unknown fields or unsupported schema/policy/implementation identifiers.
This is shallow immutability: JSON-shaped lists and dictionaries inside raw
evidence remain mutable Python containers. Callers that need a durable receipt
must serialize it before exposing those containers to mutable application code.
The assessment boundary revalidates both artifacts' current byte length and
SHA-256, even if a caller mutates a historically mutable `Artifact` after
construction.

## Policy v2 exploratory thresholds

PDF text retention compares a case-folded Unicode token multiset from the PDF
text layer with the candidate. It activates only for sources containing at
least 20 tokens. Retention of at least 95% passes, 80–95% is a concern, and
less than 80% fails. This proves bounded token retention, not reading order or
semantic equivalence.

PDF table retention uses PyMuPDF source geometry and exact one-to-one matching
of normalized table cell-sequence signatures against Markdown tables parsed by
markdown-it. Candidate signatures use parsed visible inline text: emphasis,
link destinations/wrappers, code delimiters, and Markdown escapes do not alter
the signature. Recognized HTML line breaks (`<br>`, `<br/>`, and `<br />`) are
normalized to whitespace; non-separating inline wrapper tags remain
representation-only. Equal counts with unrelated visible content fail. A
duplicated candidate table is a concern rather than a pass. Signature matching
still does not prove reading order, semantics, or visual fidelity.

## Work limits and abstention

Inspection is local and subject to deterministic policy ceilings. The policy
abstains rather than returning a partial score when a checked ceiling is
exceeded:

- source PDF bytes: 50 MiB;
- PDF pages: 500;
- extracted PDF text: 2,000,000 characters and 250,000 tokens;
- table-geometry pages: 100;
- nested PDF drawing commands: 20,000;
- source or candidate tables: 200;
- source or candidate table cells: 10,000;
- candidate bytes: 20 MiB and candidate tokens: 250,000.

Text extraction and table geometry have separate error/limit states. A table
failure on one page causes the table detector to abstain but does not discard
valid text-retention evidence, and vice versa. Missing-token evidence reports a
count and at most 20 sample tokens; it never materializes an unbounded missing
token list.

This in-process API is scoped to cooperative, non-hostile local inputs. The
source byte and page ceilings are checked before page traversal, but PyMuPDF's
`get_text()`, `get_drawings()`, and `find_tables()` calls may allocate or spend
CPU before Python can check extracted-character, nested-command, table, or cell
ceilings. These controls bound retained evidence and subsequent Python work;
they are not a hard memory/time sandbox for malicious PDFs. Untrusted inputs
require caller-provided process, time, and memory isolation.

## API

```python
from aksharamd.assessment import (
    CandidateArtifact,
    SourceArtifact,
    assess_source_candidate,
)

result = assess_source_candidate(source=source, candidate=candidate)
payload = result.model_dump(mode="json")
```

Both artifacts validate their SHA-256 identity at construction. Parser name,
version, configuration ID, declared source hash, artifact hashes, policy ID,
schema version, and implementation version are carried in the result. This
makes the API suitable for deterministic exploratory rescoring while keeping
the original V1 files immutable.


## Optional observed-grid-v1 companion

Call `aksharamd.assessment.table_fidelity.compare_table` separately for one
observed rectangular PDF grid and one standalone UTF-8 Markdown pipe table.
This local diagnostic has its own version. V2 detectors, serialized receipts,
scores, policy and CLI remain unchanged. Each call does at most one table
detection pass per page. Calling both APIs independently repeats that work.

A runnable example from the repository root uses only synthetic test inputs.

```python
from aksharamd.assessment.table_fidelity import compare_table
from tests.test_objective_ba554e1b2c9a import pdf, md
from tests.test_source_candidate_assessment import _candidate

rows = [["Probe", "Offset"], ["Red", "-0.50 mV"], ["Blue", "0"]]
result = compare_table(source=pdf(rows), candidate=_candidate(md(rows).replace("mV", "MV")))
print(result.version, result.page, result.table, result.findings)
# observed-grid-v1, page 1, table 1, contradicted case at (2, 2) on both sides
```

Both SHA-256 digests bind the observations to the supplied bytes. Changed bytes
without an updated identity raise ValueError. A conflicting declared source or
declared truncation prevents comparison. A hash alone cannot prove generation
or completeness. Positions are one-based (row, column) within the sole table.
For (r, c), look up the row key at (r, 1) and header at (1, c). The candidate
header is the first pipe line, with a delimiter line before the body. No raw
cell text or paths are included. A grid-wide result has no cell positions.

- **supported** means equal observed dimensions, order, associations and visible
  literals after collapsing ordinary spaces, tabs and line breaks.
- **contradicted** identifies different case, literals (including sign, magnitude,
  exponent and displayed precision), explicitly empty versus populated cells,
  extra keys, changed headers or positions. A width change stops alignment at
  the first divergent boundary, pointing to the next cell on each side. A
  changed header points to its new position or the replacement at the same
  position. Cells under an unmatched header have no inferred correspondence.
- **missing** means a source row key was absent from the complete accepted
  candidate grid. Its candidate position is absent. A renamed key also creates
  an extra row. An explicit empty cell differs from zero. A short row gives
  insufficient evidence to tell which cell was omitted.
- **unassessed** covers unavailable evidence, limits and unsupported grids.
  Require one internal first-row header, unique nonempty labels and first-column
  keys, at least two rows and columns, and explicit leading and trailing pipes.
  Reject detected spans, ragged rows, ambiguous separator lines, multiple detected
  tables, raw nonordinary whitespace, escapes and unsupported inline tokens.
  Compare rendered text, including emphasis and inline code. No links or images
  are fetched. PDF extraction normally returns strings or gaps. Numeric zero and
  False stringify explicitly in the companion. None is an unsupported gap.
  Legacy signature normalization still collapses falsey typed inputs.

Use cooperative inputs under the existing local work limits plus a one-million
character candidate cap. This is no hostile-file sandbox. Undetected tables,
incorrect geometry, silent truncation and erroneous source text can escape
observation. The first row and column roles are supplied assumptions. There
is no unit conversion, numeric tolerance, inference of significant figures,
semantic certification, whole-document clearance or execution authority.
