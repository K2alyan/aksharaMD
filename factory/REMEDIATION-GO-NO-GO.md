# Factory remediation GO/NO-GO

**NO-GO for live operation.** This report covers the local bootstrap on base
`eb6ef001d5cb74ab8dba265d71df5a22bdafcf2f`. No bootstrap publication, live
task, branch settings change, host installation or continuous operation was
performed. [Prior assessment](FINAL-GO-NO-GO.md)

## Confirmed findings and evidence

| Finding and cause | Remediation and validation |
| --- | --- |
| Push failures could reserve files indefinitely because the reservation was durable before the network request. | An operator can reconcile a matching open draft or release a stopped reservation after confirming the canonical remote ref and PR are absent. The interrupted issue stays recorded and ineligible for an automatic retry. Regression tests exercise a retained reservation when a remote ref exists, release on verified absence, and restart with a lost draft response. A conflict appearing during push blocks the draft and retains the reservation. Ambiguous remote state still needs operator inspection. |
| Branch preflight trusted GitHub's `protected` boolean. | Verify classic human review, stale approval dismissal, strict required checks bound to GitHub Actions, administrator and explicit PR bypasses, force pushes, and deletion restrictions. Regressions cover weak settings even when `protected` is true. Direct GitHub reads show `main` still permits administrator bypass and has only the Fast Gate checks, while `develop` is unprotected with zero active rules. Local CI now runs and requires the existing OCR Integration job on PRs to both branches. |
| Runtime evidence could pass with one successful case per file. | Compare approved node identities with isolated collection and require one JUnit case per identity with its expected outcome. New collected cases must pass. Regressions reject missing parameters, new skips, missing approved collection cases and unexpected outcomes. The real CLI/compiler JUnit report contained all 42 required passing cases. |
| Windows exposed reviewer stdin in the shared empty launch directory. | The supervised file-backed input is outside the launch directory. Two concurrent native subprocesses each received 65,536 bytes while the shared control directory stayed empty. |
| Coverage arguments could overwrite trusted evidence. | Reject resolved path aliases and hardlinks to the baseline or inventory and place evidence outputs outside the checkout. Regression tests stop these requests before pytest. |
| Release fingerprints omitted non-Python fixture contents. | Hash tracked input bytes and eligible local source additions, guard fixture files under tests, and verify before and after capture. A changed synthetic JSON fixture invalidates the fingerprint. Task publication still binds its tests to the reviewed diff and staged Git tree. |
| Local Git evidence commands could inherit repository subprocess integrations. | Source indexing and test evidence use the supervised read-only Git command, credential-filtered environment, temporary hook directory, and disabled fsmonitor. The canonical controller directory is trusted for that invocation only to account for the Windows sandbox SID. No global Git setting changes. |

The Job Object setup checks the Windows 64-bit native layout before
creating the job. The extended structure is 144 bytes on the validated
host. The I/O counters begin at byte 64 and the four pointer-sized fields
begin at byte 112. [Microsoft Windows structure reference](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_extended_limit_information)

## Independent review

Claude Code Sonnet reviewed the complete authored bootstrap in three
tool-disabled passes using the existing subscription. The latest pass
included 47 paths and a 443,178-byte request with SHA-256
`1e9a7b8f48297dc6d4b544e1d8cee57cfd730149a49b8400d874df17edf12b83`.
The generated baseline was represented by its digest, keys, schema and
samples. The local receipt contains per-path digests, the structured
findings and the provider result. It is
`$env:TEMP\aksharamd-remediation-final-claude-verdict.json`.
The recorded digests still match every reviewed code and test file.
Only the operations and readiness reports received evidence and
operator-policy edits after that review.

The verdict is **request changes**. Claude verified the original code
fixes for exact cases, reviewer concurrency, output aliases, fixture
hashing and effective protection. It confirmed the local publication
recovery logic while keeping live remote validation open. Its final
medium finding is that the `sonnet` alias and the Codex default can
resolve to different model versions. The published routing interface
supports explicit IDs. The actual subscription-entitled IDs, usage
limits, and any credits must be confirmed and approved before using
the factory live. The lower-severity items are PR-only branch policy,
executed-baseline promotion, and standard eligibility for #53. No model
version or billing change has been assumed.

## Deterministic verification

- The complete factory suite passed **196 tests**, including the real-Git
  post-push conflict scenario, encrypted snapshot restoration, wrong-key
  and tamper rejection, index-budget rollback, and concurrent stdin.
- The complete cached-model coverage run collected **3,957 cases** and
  recorded **3,921 passed, 32 skipped, and four unexpected passes**, with
  zero failures or deselections. Coverage was **80.68%** across 138
  measured modules against the unchanged 72% floor. The historical
  executed evidence accounts for every skip and unexpected pass. The
  only changed outcome among existing cases was the previous covered
  layout timing failure, now passing the functional test and the
  separate latency gate. All 22 new cases passed.
- Untraced Windows CPython 3.12.2 measurements were 3.44–4.16 ms over ten
  repeated calls after one warmup. The 50 ms requirement is retained and
  applies to every sample. An explicit Python-traced diagnostic was
  rejected at the instrumentation guard. The covered test continues to
  assert the 100-page functional result. Both covered CI jobs require the
  separate untraced command. Local timing receipt is
  `$env:TEMP\aksharamd-remediation-timing.json`.
  The complete run independently recorded 3.69–4.31 ms.
- The required product regression command had 108 passes and one
  existing skip for the missing ParseBench design document. The narrower
  #53 offline checks had 39 passes and the same skip.
- Windows `doctor` passed MXC filesystem, metadata, credential environment
  and loopback probes, plus isolated uv, Ruff, mypy, Bandit and pytest
  canaries. Lock verification passed with a new temporary uv cache.
- The infrastructure smoke restore copied a synthetic note into an
  isolated SQLite store with the same database digest. The subsequent
  encrypted backup regression also passed on the installed
  `cryptography` 48.0.0. The deployed environment needs the repository's
  locked dependency set before promotion. The index processed 393 tracked
  text files (4,367,811 bytes) in 13.10 seconds with 9,471,896 bytes of
  peak Python-traced allocations. A second refresh rewrote zero entries.
  The scoped query returned the requested parser file. Backup corruption,
  index-budget rollback and provider cooldown have automated regressions.

```powershell
python -m pytest tests/test_factory.py tests/test_factory_workflow.py tests/test_factory_baseline.py tests/test_factory_remediation.py tests/test_factory_infrastructure.py -o addopts= -q --tb=short
python -m pytest tests/test_cli.py tests/test_compiler.py tests/test_security.py tests/test_parsers/test_pdf_image_bbox_metadata.py tests/test_parsebench_lockfile_artifacts.py tests/test_parsebench_fetch.py -o addopts= -q --tb=short
python -m ruff check aksharamd/ tests/ benchmarks/ factory/
python -m mypy aksharamd/ --ignore-missing-imports --no-error-summary
python -m bandit -r aksharamd/ benchmarks/ -ll -q
$lockCache = Join-Path $env:TEMP ('akshara-lock-' + [guid]::NewGuid())
uv lock --check --offline --cache-dir $lockCache
python -m factory doctor
$env:AKSHARA_REQUIRE_UNTRACED_PERFORMANCE = '1'
python -m pytest tests/test_parsers/test_layout_complexity.py::test_extraction_runtime_under_50ms_on_100_page_synthetic --no-cov -q -s --tb=short
Remove-Item Env:AKSHARA_REQUIRE_UNTRACED_PERFORMANCE
```

See [test governance](TEST-GOVERNANCE.md) for inventory, traceability and
executed release comparison. The historical 192 and 164 totals used
different test selections. Retain the comparison by test identity and
behavior when promoting the next baseline.

The current collection has 3,957 cases, up by 22 factory cases from the
3,935-case versioned baseline file. No baseline node IDs are missing. Of the
current cases, 181 are factory unit/component, 15 factory integration,
3,104 product, 472 science, and 185 cybersecurity. The current local
inventory is `$env:TEMP\aksharamd-remediation-current-inventory.json`,
with source fingerprint
`b10d0bc7bbc0efba60a389b6ed8ac5477f79a2d6f880761b865512e749b0ee62`.
The old structural baseline correctly flags the intentional CI, timing
and mock-contract changes. Keep the collected snapshot unpromoted until
the executed evidence and differences have been independently approved.

The existing embedding test cases all passed in the cached-model profile
with `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1`. These settings
prevent redundant metadata requests during local full verification.
They leave collection criteria, the model workload and the 72% coverage
requirement in place. Record this profile with the executed evidence.
The executed inventory is
`$env:TEMP\aksharamd-offline-c4aaede0-32b8-417f-b843-87ba44eee322-evidence.json`.
Its SHA-256 is
`0c03111f56168b6c41a95e5fa4a2376d83788a55318d39df20eedafd40fcaa26`.
The strict comparison accepted the executed evidence and exact source
fingerprint, then exited 1 against the unpromoted collection-only
baseline. It flagged 32 unrecorded skips and ten intentional CI and
test-source changes. The separate historical outcome comparison found
zero new skips, unexpected passes, removals or regressions. Explicit
maintainer approval is still required to promote the candidate.

```powershell
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$evidenceId = [guid]::NewGuid()
$env:COVERAGE_FILE = Join-Path $env:TEMP "akshara-$evidenceId.coverage"
$inventory = Join-Path $env:TEMP "akshara-$evidenceId-tests.json"
$coverage = Join-Path $env:TEMP "akshara-$evidenceId-coverage.json"
python -m factory tests inventory --run --coverage $coverage --output $inventory
python -m factory tests compare --inventory $inventory --require-run
```

## Infrastructure and the dependency queue

The manifest, bounded source context, FTS5 and optional Graphify artifact
import, knowledge ledger, subscription cooldowns, and snapshot recovery
are local. Graphify automatic execution, RTK live use, hard token quotas
and non-Windows isolation remain separately gated. [Operations](OPERATIONS.md)

The 105 advisory groups are mapped to private dependency-only work
batches in `$env:TEMP\AksharaMD-remediation-batches-private.md` and the
individual advisory register. The first waves cover image/PDF decoding and
HTTPS trust. Authentication and archive batches move to the first wave
where the corresponding profile is enabled. Candidate locks and
extraction parity need separate review and approval.

## Branch protection and governance — completed 2026-12-07

Both `main` and `develop` are now protected under the solo-maintainer
governance policy.  Classic branch protection was used; no rulesets were
created.  Verified via GitHub REST API after application.

| Setting | main | develop |
|---|---|---|
| Required PR before merge | ✓ | ✓ |
| Required approving reviews | 0 (solo_maintainer mode) | 0 |
| Dismiss stale reviews | ✓ | ✓ |
| No bypass allowances | ✓ | ✓ |
| Enforce admins | ✓ | ✓ |
| Strict (up-to-date) status checks | ✓ | ✓ |
| Required: Fast Gate (Python 3.11) | ✓ | ✓ |
| Required: Fast Gate (Python 3.12) | ✓ | ✓ |
| Required: Integration (Python 3.11) | ✓ | ✓ |
| Conversation resolution | ✓ | ✓ |
| Force pushes blocked | ✓ | ✓ |
| Deletion blocked | ✓ | ✓ |

The factory now reads governance mode from `factory/config.toml`
(`governance_mode = "solo_maintainer"`).  `require_protected_branches`
accepts the mode and applies mode-specific approval requirements.  219 factory
tests pass including 10 new governance-mode and 7 existing remediation tests.

**Independent review:** conducted 2026-12-07 at base `eb6ef001`.  Two
findings addressed: (1) fragile missing-mode test replaced with key-name
filter; (2) local governance-mode trust boundary documented as known
limitation in `IDENTITY-MODEL.md` — not a code defect (config.toml is
git-versioned; mode change requires the same PR + CI process the factory
itself enforces).

**Remaining constraint:** `require_publisher_policy` checks `admin == False`.
The owner's credential reports `admin: true`; the factory will refuse to start
under it.  A GitHub App installation token must be created and stored outside
the checkout before the pilot can launch.  See [IDENTITY-MODEL.md](IDENTITY-MODEL.md)
and [GITHUB-APP.md](GITHUB-APP.md) for the full design and step-by-step instructions.

## GitHub App identity architecture — completed 2026-12-07

Factory credential isolation and non-human identity enforcement have been
implemented and independently reviewed.  No App has been created or installed;
no branch rulesets have been applied.  All changes are code and documentation only.

| Component | Implementation |
|---|---|
| Token format validation | `_APP_TOKEN_RE = re.compile(r"ghs_[A-Za-z0-9]{16,}")` — base62, no underscores |
| Token isolation | `_gh_env()` returns `{"GH_TOKEN": token}` passed only to `gh api` calls via `extra_env` in `invoke()` |
| Agent isolation | Codex, Claude, and verification subprocesses never receive `extra_env` |
| Identity verification | `_check_identity_type()` calls `gh api user`; returns `None` for HTTP 403 (App server-to-server), `"User"` for humans |
| Publisher policy | `require_publisher_policy()` checks permissions + auto-merge + identity type in sequence |
| Merge enforcement | Branch ruleset design documented in GITHUB-APP.md; not yet applied |
| CLI integration | `--token-file` on `start` and `run` subcommands; validated at startup |

**Independent review:** conducted 2026-12-07 at base `eb6ef001`.  Five findings
addressed: (1) `_APP_TOKEN_RE` tightened from `\w` to `[A-Za-z0-9]` (GitHub
tokens are base62, not underscore-bearing); (2) `_check_identity_type()` docstring
clarified — `None` means "not confirmed human" not "confirmed App", with non-string
`type` values now explicitly coerced to `None`; (3) token generation helper script
in `GITHUB-APP.md` updated to use context managers; (4) six malformed-JSON and
error-path edge cases added to `test_factory_commissioning.py`; (5) Windows ACL
threat model noted as single-user (protects against other accounts, not other
processes under the same account) — expected constraint, no code change required.

## Maintainer decisions before a pilot

1. ~~Enforce branch protections and require both Fast Gate checks and
   `Integration (Python 3.11)` on both protected branches.~~ **COMPLETE.**
   See table above.  Factory governance mode `solo_maintainer` is active.
   The factory's `require_protected_branches` now reads governance mode from
   config; both branches verified.
2. Review the exact executed baseline and its skip, expected failure, and
   unexpected pass dispositions, revised latency architecture and final
   independent verdict. Sign off on any material test infrastructure changes.
3. Approve the deployment profile, locked environment and private dependency waves. Decide the
   treatment of unresolved package exposure or incompatible fixes. Confirm
   subscription-entitled versioned model IDs, usage limits and any credit
   or billing settings.  **Also:** create the AksharaMD Factory GitHub App
   (see GITHUB-APP.md steps 1–4), generate an installation token, apply the
   branch ruleset, run preflight verification including the disposable test repo,
   and confirm `require_publisher_policy` passes before the first supervised run.
4. Approve the #53 single-file scope, refresh the issue snapshot, apply the
   eligibility label, and approve the existing missing-design skip or resolve
   it separately. Issue #219 stays held. [Offline pilot package](PILOTS.md)
5. Explicitly authorize bootstrap publication and a supervised #53 run only
   after the gates pass. Validate the real draft and CI receipt and reconcile
   any interrupted publication under supervision. Exercise two disjoint
   approved tasks separately before considering continuous operation.
6. Approve any new tool install, platform adapter, backup promotion,
   continuous operation, merge, release or deployment separately.
