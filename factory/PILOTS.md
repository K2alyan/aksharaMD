# Alternative pilot candidates

Three open, unassigned backlog issues have plausible small slices. At the time
of the repository read the open PR list was empty. Each slice requires
maintainer approval and its own frozen issue snapshot, writable scope and
mandatory tests before it can enter the factory queue. The parent issues have
wider completion criteria than these slices.

| Rank | Existing issue | Proposed bounded pilot acceptance criteria | Dependencies and decision |
| --- | --- | --- | --- |
| 1 | [#129 typed table stitching migration](https://github.com/K2alyan/aksharaMD/issues/129) | Migrate only the table splitter read boundary to the typed profile. Add a regression for existing provenance and a no-profile case. Compare emitted page ranges byte-for-byte on the approved fixtures. | Parent also removes legacy producer writes and requires a historical 27/27 gate. Leave producer changes to follow-up. Maintainer approval required for the narrowed scope and any intentional change to existing test assertions. |
| 2 | [#52 optional extraction coverage](https://github.com/K2alyan/aksharaMD/issues/52) | On one already provisioned Tesseract runner, compile a generated image fixture and assert a known word and its OCR provenance. Fail explicitly when the chosen runner lacks Tesseract. | The current suite already covers mocked dispatch. Restrict this slice to the real Tesseract path and one fixture, with no model downloads or workflow changes. Maintainer confirms the runner and expected string. |
| 3 | [#53 reproducible ParseBench availability](https://github.com/K2alyan/aksharaMD/issues/53) | Record a local source-only checklist of the existing reference-fetch rights queue, immutable revision requirements, and confirmed gaps preventing a CI mirror. Re-run the lockfile and fetch-policy tests from the repository without downloading assets. | Existing tests cover checksum mismatches and reference-fetch policy. This slice supplies reproducible decision evidence without duplicating those tests. Licensing and any mirror release remain parent work. |

Issue #219 remains held. None of these slices changes frozen research methods,
evaluation thresholds, or repository settings. Approve one explicit slice
before scheduling anything.

## Prepared #53 pilot

#53 is the preferred first supervised pilot. The refreshed GitHub read
found it open and unassigned, with six comments and no labels. The
`factory:eligible` repository label, the `factory/issue-53` branch and
any PR from that branch were absent. GitHub issue text and comments gave
snapshot `e085c29f0845555c3f019ea462d3f7a86d4b33fd2f82fabbf65818a5fbc274fe`.
The trusted controller dry run reported missing maintainer-approved local
scope. Revalidate the snapshot, labels and conflicting work before admission.
[Issue #53](https://github.com/K2alyan/aksharaMD/issues/53)

Proposed writable scope is the single new file
`docs/evaluation/PARSEBENCH_CI_AVAILABILITY_PREFLIGHT.md`. Allow read-only
context from `benchmarks/parsebench_assets.lock.json`, its reference-fetch
implementation and the two tests below. The deliverable is a checklist with
the following acceptance criteria.

1. Cite lockfile revision `2805a1d940f95a203e0ae4b88be9934f7765b3fc`, all 12
   reference-fetch-only entries, their per-asset rights review requirements,
   and the current checksum and size verification contract.
2. Link the reviewed ground-truth evidence and the consumer tests for the
   document and page calibration gates. Explain that the recorded page
   decision excludes three ambiguous assets. Verify those facts from the
   checked-in artefacts. Describe the offline preflight and distinguish
   verified file identity, reviewed labels, and permission to redistribute.
3. List open decisions for CI availability, including per-asset rights,
   immutable artifact location, approved network and caching, and nightly or
   on-demand scheduling. Keep the change to the single checklist file.
4. Run both targeted offline files and the normal factory mandatory gates.
   The workstation run reported 39 passes and the known missing
   `PARSEBENCH_REFERENCE_FETCH_DESIGN.md` skip. Require that exact outcome to
   be approved in the locked baseline, or repair the fixture in a separate PR.

```powershell
python -m pytest tests/test_parsebench_lockfile_artifacts.py tests/test_parsebench_fetch.py -o addopts= -q --tb=short -rs
python -m factory plan --issue 53
python -m factory run --issue 53 --dry-run
```

After approving the four criteria and writable scope, create and apply
`factory:eligible` and record a normal ticket with `pilot = false` in the
trusted config. Use a fresh snapshot. Issue #43 is a tracking relationship
for the wider issue and does not block this source-only slice. The draft
should reference #53 without a closing keyword. #219 stays on hold.

Proposed ticket for maintainer review. Replace the snapshot if the issue
text or comments change and reapprove the affected criteria before using it.

```toml
[[tickets]]
number = 53
stream = "evaluation"
paths = ["docs/evaluation/PARSEBENCH_CI_AVAILABILITY_PREFLIGHT.md"]
tests = ["tests/test_parsebench_lockfile_artifacts.py", "tests/test_parsebench_fetch.py"]
criteria = [
  "Record the pinned dataset revision, all 12 reference-fetch-only entries, per-asset rights review, and checksum and size verification.",
  "Document offline preflight, link existing evidence and calibration gate tests, and distinguish identity, label approval, and redistribution rights.",
  "List the unresolved CI rights, immutable location, network/cache and scheduling decisions. Make changes only to the checklist file.",
  "Run both offline targeted files and mandatory gates. Apply only the exact missing-design outcome approved in the locked baseline.",
]
snapshot = "e085c29f0845555c3f019ea462d3f7a86d4b33fd2f82fabbf65818a5fbc274fe"
dependencies = []
impact = 3
severity = 2
risk = 1
effort = 1
pilot = false
```

## Supervised commissioning package

Approval requested is one new Markdown file and the four acceptance
criteria above. The GitHub read still showed #53 open, unassigned and
unlabeled with six comments. Add an approved normal ticket record and the
eligibility label only after the maintainer approves the scope. Recompute
the snapshot and check open PR conflicts again immediately before admission.
The parent issue remains open. The local ParseBench design-document skip
requires an exact approved case outcome or a separately approved fixture
repair.

Run a single worker. The enforced envelope is up to 90 minutes for the
implementation/review/verification lifecycle, at most one initial
implementation plus two corrections, 48,000 builder request bytes and
64,000 reviewer request bytes per request, and at most 180 seconds per
review. The intended docs-only run budgets one builder and one reviewer
turn, with a planning estimate of at most 16,000 uncached input tokens and
2,500 output tokens per turn before considering a correction. This is an
operator budget, not a provider quota. Record reported usage and approve
any additional credits separately. No corpus download or GPU work is
required. CI polling continues until GitHub reports a terminal result or
the operator requests stop.

After explicit deployment, baseline, publisher and pilot approval, run
these commands in distinct PowerShell terminals using the same approved
factory interpreter and state directory.

~~~powershell
& $factoryPython -m factory plan --issue 53
& $factoryPython -m factory run --issue 53 --dry-run
& $factoryPython -m factory run --issue 53
~~~

~~~powershell
& $factoryPython -m factory status --issue 53
& $factoryPython -m factory logs --issue 53 --limit 100
& $factoryPython -m factory report --issue 53
~~~

To stop dispatch and request an orderly exit during an incident, run
`& $factoryPython -m factory stop` from the monitor terminal.

Expected GitHub side effects are one non-force push of the sealed commit
to refs/heads/factory/issue-53 and one draft PR to develop. Other GitHub
operations are issue, comment, dependency, overlap, protection, PR and CI
reads. There is no merge, publish, release, issue close or deployment.

Admission or execution stops for an unapproved issue, snapshot drift,
dependency or scope conflict, duplicate branch/PR, unavailable or
mismatched model, missing tool or isolation gate, unsafe diff, worktree
drift, exhausted corrections/deadline, verification or branch-policy
failure, or an operator stop. An ambiguous publication retains its
reservation. After stopping, use the following read-only remote
reconciliation commands. Release an unpublished reservation only after
local/remote inspection verifies branch and PR absence.

~~~powershell
& $factoryPython -m factory recover --issue 53
& $factoryPython -m factory recover --issue 53 --release-unpublished
~~~

The maintainer may close an erroneous draft through the normal GitHub
process. If the single document was later merged by a human, revert that
file through a reviewed PR. Never rewrite branch history or retry a
publication with uncertain remote state.
