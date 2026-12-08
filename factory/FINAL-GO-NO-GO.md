# Final factory GO/NO-GO review

See the [current remediation GO/NO-GO report](REMEDIATION-GO-NO-GO.md)
for the implemented fixes and executed evidence. This file preserves the
assessment that preceded remediation.

**NO-GO for live operation, including a supervised pilot.** The assessed base
is `eb6ef001d5cb74ab8dba265d71df5a22bdafcf2f` with the local bootstrap changes.
The review was read-only apart from this report and local evidence files.

| Gate | Decision | Evidence |
| --- | --- | --- |
| Performance and release evidence | Blocked | Two full instrumented runs failed the existing 50 ms layout timing assertion. The latest complete run reported 3,898 passed, one failed, 32 skipped, four xpassed, and 80.68% coverage. Controlled tracing experiments reproduced a failure of the unchanged assertion. |
| Dependency risk | Blocked pending profile and remediation decisions | The private decision register accounts for 105 alias-connected advisory groups covering 106 affected package/version entries. It separates exposed or profile-dependent vulnerabilities from the compatibility risk of resolving them. |
| Independent review | Request changes | Fresh Claude Code Sonnet review of the complete 34-path bootstrap snapshot returned `request_changes`. The supplemental independent source audit corroborated the branch-gate gap and found verification gaps. |
| Effective branch protection | Blocked | GitHub reports `develop` unprotected. `main` reports one classic required review and both Fast Gate checks, with classic administrator enforcement disabled. The factory currently verifies the protection boolean alone. |
| Pilot | Candidate identified and held | A docs-only #53 slice has the lowest rollback risk of the four. This review did not authorize or queue it. |

## 1. Timing gate

The assertion times one call to `extract_layout_document_features` over 100
synthetic pages. Both historical runs used coverage and recorded elapsed wall
time. The isolated run recorded 122.1 ms and the full run recorded 54.1 ms.
Their reports do not identify the tracer core, collection state, scheduling
delays, or process warmth. The two numbers cannot establish which of those
factors caused the exact difference.

The controlled probe used the same fixture and measured callable, Python
3.12.2 and coverage.py 7.13.5 on the same Windows host, and fresh processes
in a fixed shuffled order. The
first call of each process and the subsequent five calls were timed separately.

| Mode | First-call median | Subsequent median | Observed range | Calls at or above 50 ms |
| --- | ---: | ---: | ---: | ---: |
| No tracer | 3.651 ms | 3.442 ms | 3.272–4.643 ms | 0/36 |
| Coverage CTracer | 11.430 ms | 11.528 ms | 10.988–16.215 ms | 0/36 |
| Coverage Python tracer (`timid`) | 110.320 ms | 130.357 ms | 92.242–287.647 ms | 36/36 |

In a second probe, eight fresh processes per arm again passed every call with
no tracer or CTracer. The maximum CTracer time was 27.113 ms. The unchanged
pytest case passed untraced and with current default pytest-cov. It failed at
106.3 ms under explicitly selected Python tracing. Thus a tracer choice can
cause a threshold failure at the scale of the historical isolated result.
Wall time also includes process scheduling, and the full-run process executes
other tests before the assertion. The measurements establish context
sensitivity, with historical attribution still unverified. No exact historical
value was reproduced as a deterministic result.

**Recommendation.** Preserve 50 ms and change the measurement design first.
Keep the workload's functional assertions under coverage. Make the elapsed
time check enforceable in a separate, untraced performance step on a defined
runner. Record profiler state, Python build, warm-up policy, repetitions and
the measured distribution. If cold latency is part of the intended contract,
record and gate it separately. Require both steps to pass before retiring the
combined invocation. A proposed threshold change needs repeated results on
the agreed CI and Windows runners and an explicit latency requirement.
[Coverage tracer options](https://coverage.readthedocs.io/en/latest/commands/cmd_run.html)
[Benchmark methodology](https://pyperf.readthedocs.io/en/latest/run_benchmark.html)

Reproduction from the checkout, with the diagnostic coverage database outside
the repository. The commands keep the 50 ms assertion unchanged.

```powershell
$case = 'tests/test_parsers/test_layout_complexity.py::test_extraction_runtime_under_50ms_on_100_page_synthetic'
python -m pytest $case -o addopts= -q --tb=short
$env:COVERAGE_FILE = Join-Path $env:TEMP 'aksharamd-readiness-repro.coverage'
python -m coverage run --timid --source=aksharamd -m pytest $case -o addopts= -q --tb=short
python (Join-Path $env:TEMP 'aksharamd-readiness-timing-probe.py')
```

Local evidence includes `aksharamd-readiness-timing.json`,
`aksharamd-readiness-tracer-comparison.json`,
`aksharamd-readiness-exact-tests.json`, and the prior
`aksharamd-release-final-evidence.json`, all under `$env:TEMP`. The isolated
pytest-cov diagnostic disabled the aggregate coverage percentage **only for
that single-case diagnostic**, so the recorded exit described the timing
assertion. The repository threshold and release requirement were untouched.

## 2. Private dependency decision register

The reviewed evidence covers 105 groups, including one alias group shared by
two platform-specific package entries. The 106 recorded package entries
include eight critical and sixty high severity ratings in the retained advisory
snapshot. The raw 123-row precursor cannot be reconstructed exactly from its
aggregate. This review does not infer that every affected upstream operation
is reachable on every AksharaMD deployment.

- **First-wave actionable candidates.** Check Pillow image/PDF decode first,
  followed by the requests/urllib3/certifi URL and TLS stack. Prioritize the
  matching MCP/JWT auth and 7z Brotli decoder waves wherever those features are
  enabled. Preserve local-only pilot boundaries until the decision is made.
- **Exposure triage.** Investigate the applicable async HTTP, DER parsing,
  selector and build/install paths. Each unresolved profile requires a bounded
  exposure decision with evidence. A fix incompatibility is a separate risk.
- **Compatibility and rollback.** Resolve small package waves independently.
  Require image and OCR goldens for Pillow, trust and URL tests for transport
  changes, transport/schema/auth tests for MCP changes, platform and archive
  tests for Brotli, and output parity or wheel/sdist contents for other waves.
  A resolver conflict does not justify loosening trust, extraction evidence or
  the frozen research contract. Roll back an incompatible candidate before
  promoting its lock.

The individual aliases, package versions, severity, source-listed fixes,
features, change risks, and validation requirements are in the private local
`$env:TEMP\AksharaMD-final-dependency-remediation-private.md`. Re-audit the
actual candidate platform/profile before approval. This review changed no
package resolution and published no security findings.

## 3. Complete independent review

The native Claude Code review covered 34 paths and 337,068 request bytes. It
received the complete human-written bootstrap files and tests. The generated
test manifest was represented by its digest, schema, counts, source-guard
verification and samples. The process returned a structured verdict, reported
no external tool calls, and recorded the verified path digests in the local
`$env:TEMP\aksharamd-whole-bootstrap-claude-review.json`. This was a source
review. Live publication, outage behavior, and the provider sandbox on the
eventual deployment are separate proof obligations.

| Finding | Readiness disposition and required proof |
| --- | --- |
| **Publication reservations strand file scopes** | Confirmed in `factory/workflow.py:141`, `factory/recovery.py:26`, and `factory/state.py:184` and `:347`. The ledger reserves scopes before push and can remain reserved with no PR number after push failure. Keep the durable reservation across ambiguous network outcomes. Add an audited operator recovery for verified absence or matching existing state. Prove push-failure, unknown-completion and restart behavior without duplicate publication or silent unlock. |
| **Protection requirements are incompletely checked** | Confirmed in `factory/adapters.py:169`. Checking `protected` can pass for protections that omit human review, effective CI, or bypass restrictions. Before activation, verify effective policy and fail closed when the requirements cannot be established. Record any explicit, enforceable bypass decision. |
| **Overlapping Claude reviews can block each other on Windows** | Supplemental independent finding in `factory/__main__.py:123`, `factory/claude.py:85`, and `factory/process.py:135`. Both workers share the required-empty launch directory. A file-backed stdin remains visible while the first review runs. A synthetic probe held that file open and reproduced a second review's preflight rejection before launching an agent. Assign a per-review launch directory or isolate the spool and add a two-worker Windows regression. |
| **Mandatory test evidence can accept incomplete execution** | Supplemental independent finding in `factory/verification.py:23` and `:113`. Static AST preservation is useful but the runtime JUnit check only requires one passing case per selected test file. It can accept missing cases or newly skipped mandatory cases. Compare named required cases and permitted outcomes against reviewed expectations, with explicit exceptions. |
| **Coverage output can overwrite the trusted baseline** | Supplemental independent finding in `factory/test_baseline.py:194` and `:290`. `--output` guards the baseline path; `--coverage` is forwarded separately. Protect both destinations, including aliases. Demonstrate rejection before starting pytest. |
| **Release evidence can omit relevant fixture bytes** | Supplemental independent finding in `factory/test_baseline.py:116` and `:331`. A synthetic JSON fixture edit left the source fingerprint unchanged. Coverage, test status, and reviewed documents must bind to the exact clean candidate Git tree or a verified manifest of relevant input bytes. |
| **`pilot=true` is specific to #219** | Confirmed in `factory/policy.py:306`. Use the standard explicitly eligible ticket path for another pilot, with `pilot=false`, verified label and snapshot, and an approved scope. A configurable pilot authorization mechanism needs separate approval. |

The reviewer also suggested removing the clean-return scheduler safety check
and adding a fixed Windows ctypes size assertion. Preserve the scheduler's
defensive handling of a worker that returns while still in `RUNNING`. Treat
ABI documentation and architecture-specific assertions as a separate
verification item. Use verified platform ABI sizes before adopting a proposed
constant. The protection, publication-recovery and evidence findings are
release controls. They were surfaced for remediation, and the code was left
unchanged during this review.
The focused synthetic observations, including the verified match of all 34
reviewed file digests, are recorded in `$env:TEMP\aksharamd-final-control-probes.json`.

## 4. Pilot comparison

| Candidate | Scope and acceptance | Testability and rollback | Decision |
| --- | --- | --- | --- |
| [#219](https://github.com/K2alyan/aksharaMD/issues/219) | Regression tests for scoring bands and tied Spearman cases. The issue asks for fractional constants, while both scripts and the freeze use integer 85/70/50. | Deterministic after written clarification. An incorrect test can misstate the frozen evaluation contract. | **Held.** Retain the existing hold and leave frozen thresholds unchanged. |
| [#12](https://github.com/K2alyan/aksharaMD/pull/12) | Broad documentation and benchmark-evidence pull request with links, JSON manifest and schema guidance. GitHub reports it merged into `main`, commit `2d5faf3`. | Link and JSON checks are straightforward. Reopening a completed PR would duplicate work and potentially touch published methodology. | **Ineligible.** Closed and merged. |
| [#52](https://github.com/K2alyan/aksharaMD/issues/52) | Parent requests live OCR, Marker, and math smoke tests, plus CI tier and cache decisions. A bounded slice could run one generated Tesseract fixture on a pre-provisioned runner. | More environmental variance. It needs a pinned engine and verified fixture output. Parent workflow changes have more rollback and resource cost. | **Second choice.** Require separate runner and acceptance approval. |
| [#53](https://github.com/K2alyan/aksharaMD/issues/53) | Parent remains open, and comments record existing lockfile, reference-fetch and provenance work. Propose only a docs-only preflight and remaining-obligations checklist tied to those existing artifacts. | Existing offline lockfile and mocked fetch-policy tests run with no corpus retrieval. A documentation-only diff is easy to inspect and revert and has no product runtime effect. | **Safest candidate after the gates clear and the scope is explicitly approved.** |

For #53, approve one new file under `docs/evaluation/`. Require it to point to
the checked-in lock manifest, list the pinned revision and the rights-review
source of truth, and distinguish existing reference-fetch evidence from open
rights and mirror decisions. The manifest has 12 assets and marks all 12
reference-fetch-only. Verify path references and run the existing lockfile and
fetch-policy tests. This review reproduced **39 passed and one existing skip**
because `benchmarks/PARSEBENCH_REFERENCE_FETCH_DESIGN.md` is absent. Record
that missing artifact and require approval for the exact existing skip. Keep
Python, locks, datasets, credentials, CI and network downloads outside the
pilot scope. Completion is a narrowly reviewed documentation artifact. The
parent corpus-availability work remains open.

## 5. Explicit maintainer decisions

- [ ] **Bootstrap remediation and independent re-review.** Approve a follow-up
  change scope for effective protection checks, audited reservation recovery,
  per-review Windows isolation, and mandatory test evidence integrity. Require
  a fresh independent verdict on the corrected revision before integration.
- [ ] **Effective GitHub policy.** Set and verify protections on `develop`,
  including required human review, expected Python 3.11 and 3.12 Fast Gate
  contexts, force-push/deletion restrictions, service-account access and
  bypass policy. Decide the administrator bypass policy on `main` and
  `develop`. Keep GitHub settings changes a separate authorized action.
- [ ] **Performance measurement and CI ownership.** Approve the untraced
  runner, warm/cold protocol, and split performance/functional design while
  keeping the existing 50 ms threshold. Authorize any CI change separately.
  Revisit a threshold only if replicated evidence and the product latency
  requirement justify it. Approve executed test-baseline promotion only after
  all required gates pass.
- [ ] **Dependency posture.** Approve deployment profiles and each resolver
  wave, including a Pillow/vision compatibility decision, enabled URL/MCP and
  archive exposure, and any time-limited exception with owner, mitigations
  and expiry. Approve a new lock only after the required profile-specific
  security and extraction evidence. Keep private findings off public issues.
- [ ] **Pilot scope and inputs.** Choose #53 or explicitly accept an alternative,
  approve its one-file scope, acceptance criteria, tests, issue snapshot,
  eligibility and authorized human reviewer. Keep #219 held. Mirror rights,
  fixture redistribution, downloads, external tools, hosted provider account
  or budget changes, and host provisioning require separate approval.
- [ ] **Product and trust boundaries.** Approve any ambiguous product decision,
  breaking API change, frozen evaluation change, security-policy exception,
  credential access or new data disclosure separately. Preserve read-only
  review and sandbox boundaries. Keep optional account changes, paid usage,
  and external artifact retention outside the pilot's default authority.
- [ ] **First live action and stop conditions.** After the above gates pass,
  explicitly authorize one supervised task, its permitted draft publication,
  approved provider accounts/budgets, operator and stop conditions. Confirm
  Windows isolation and recovery before the first task. Authorize merge,
  release, deployment, additional workers, or continuous operation separately.

No protected branch, remote ref, pull request, repository permission, timing
threshold, dependency, or live factory state was changed by this review.
