# Factory readiness

See the [current remediation GO/NO-GO report](REMEDIATION-GO-NO-GO.md).
The stabilization notes below retain earlier evidence and decisions.

The implementation is ready for maintainer review. Live operation is held by
GitHub branch protection, the issue #219 acceptance criteria, and host and
dependency verification described below.

## Bootstrap stabilization

- **Regression evidence.** The 192-to-164 difference came from changing file
  selection. The readiness run omitted 42 product fast tests and added 14
  workflow tests. The historical node-ID inventories are unavailable. The
  current versioned baseline and reproducible commands are in
  [test governance](TEST-GOVERNANCE.md).
- **PDF environment.** The three bbox regression tests now write into pytest's
  `tmp_path` instead of the installed pytest package directory. Their existing
  PDF fixtures, assertions, and skips were preserved. The targeted rerun passed.
- **Independent Claude review.** The tool-disabled review uses a 64,000-byte
  total request cap, at least one second of remaining time, a 180-second cap,
  structured findings, and bounded file-backed stdin under the same Job
  Object and empty control directory. The factory's authentication context
  reported an existing Claude subscription sign-in. In the restricted shell
  DNS resolved but HTTPS failed. With approved network transport, the provider
  returned HTTP 404 at its root and completed a synthetic structured review.
  Parallel 33–40 KB source reviews timed out at 180 seconds. A 5.1 KB focused
  request timed out at 90 seconds with both pipe and file-backed stdin. Those
  results leave the authorized large-request timeout cause unresolved. No
  provider quota error was observed, and file-backed stdin alone did not resolve
  the timeout. A smaller actual code review returned `changes_requested` on
  context and deadline validation. Claude approved the corrected excerpt after
  receiving the constants and fail-closed helper. A second scoped review
  approved the test baseline source comparison once the intentionally additive
  test policy was supplied. These verdicts cover two functions. The full
  bootstrap and broader test infrastructure still need independent approval.
  The full verdict artifacts are local and no billing setup changed.
  Provider subscription limits and existing usage-credit settings belong to
  the account. Confirm those settings before approving unattended operation.
  [Claude Code usage limits](https://support.claude.com/en/articles/14552983-models-usage-and-limits-in-claude-code)
- **Branch protection.** A current GitHub read showed `main` protected with one
  required approval, required Fast Gate jobs for Python 3.11 and 3.12, blocked
  force pushes and deletions, and administrator enforcement disabled. `develop`
  remains unprotected with no active rules returned. The maintainer needs to
  set and verify `develop` review and CI protection, including a decision on
  administrator bypass. The factory made no settings changes.
- **Dependency security.** The new read-only data pull found 170 active feed
  rows across 12 locked packages, including a cross-platform marker alternative.
  After resolving aliases and additional GitHub severity records, the private
  triage contains 106 affected package/advisory records and 105 distinct
  advisory groups. The exact historical 123 observations were not saved as a
  machine-readable export. The fresh data and historical aggregate remain
  distinct. The private matrix and remediation sequence are stored at
  `$env:TEMP\AksharaMD-dependency-triage-private.md` outside the checkout.
- **Operator planning.** [Pilot alternatives](PILOTS.md), the
  [host inventory and installation proposal](INFRASTRUCTURE.md), the
  [resource and portability design](../docs/factory-resource-optimization/design.md),
  and the [master roadmap](ROADMAP.md) describe the remaining choices.

The stabilized selected suite passed 216 cases, including the fast product
pair. The versioned manifest collected 3,935 cases at the recorded bootstrap
revision. The full repository rerun with coverage passed the three corrected
PDF regressions and reached 80.68% coverage. Its separate, unchanged 50 ms
synthetic layout-complexity assertion failed under the concurrent verification
load. This run alone is insufficient for release approval.
The unchanged constraint and the three PDF regressions all passed together
in a focused rerun.

| Stabilization check | Result |
| --- | --- |
| `python -m pytest tests/test_factory.py tests/test_factory_baseline.py tests/test_factory_workflow.py tests/test_cli.py tests/test_compiler.py -o addopts= -q --tb=short` | 216 passed. |
| `python -m pytest tests/ --cov=aksharamd --cov-report=term --cov-report=json --cov-fail-under=72` | 3,888 passed, 32 skipped, 4 xpassed, one timing failure. Coverage 80.68%. This run predated the newly added governance cases. |
| `python -m pytest tests/test_parsers/test_layout_complexity.py::test_extraction_runtime_under_50ms_on_100_page_synthetic tests/test_parsers/test_pdf_image_bbox_metadata.py -o addopts= -q --tb=short` | All four passed. |
| `python -m factory tests compare --inventory $inventory` on the current collection inventory | 3,935 matched IDs, zero regressions. |
| `python -m factory tests inventory --run --output $evidence --coverage $coverage` | All 3,935 cases accounted for. 3,898 passed, one failed, 32 skipped, and four xpassed. All three PDF bbox regressions passed. Coverage was 80.68% across 138 modules. The unchanged 50 ms layout-complexity gate measured 54.1 ms in this run. |

The complete current run is reproducible using `tests inventory --run` with
the flags in [test governance](TEST-GOVERNANCE.md). Its executed evidence and
coverage JSON are local at `$env:TEMP\aksharamd-release-final-evidence.json`
and `$env:TEMP\aksharamd-release-final-coverage.json`. Both full reruns exposed
the same timing assertion. The passing collection baseline remains in place
because the executed evidence cannot be approved for release. Keep the timing
gate unchanged and obtain repeatable performance evidence before promotion.
The isolated timing test passed without coverage instrumentation and failed
at 122.1 ms when run alone with `--cov=aksharamd`. Thus the failure is
reproducible in the instrumented host configuration even without another suite
running. This is evidence of a measurement-context difference, not proof
of a product performance regression. `tests compare --require-run` correctly
refused the failed release evidence.

## Workflow and master specification

| Requirement | Implementation and evidence |
| --- | --- |
| Phase 3, steps 9–11 | The worker allows two corrections after the initial review. It blocks on an unapproved third review. It compares the Git tree and exact review diff before and after the six mandatory checks. The repository adapter checks all worktree files against the baseline and approved scope, checks changed file types, rejects common credential patterns, and refuses unauthorized directories, executables, links, and reparse points. |
| Phase 3, steps 12–13 | The factory requires protected base branches, refuses Git URL rewrites affecting the fixed destination, seals the verified tree with the pinned base as its parent, pushes one explicit task ref, and reads it back before creating a draft against `develop`. The draft contains the acceptance criteria, changed files, independent review and finding excerpts, local check results, limits, and issue reference. |
| Phase 3, steps 14–15 | CI is tied to the published SHA. The ledger records pending, passed, failed, cancelled, and unavailable states. An uncertain PR POST is reconciled by branch and commit identity. Dependencies, existing PRs, file reservations, task deadlines, and the two-worker cap govern dispatch. |
| Phase 4 | Local CLI help and version checks cover the installed Codex and Claude interfaces. Prompts go through stdin. Codex uses the MXC workspace-write profile. Claude runs with tools, MCP, hooks, and session persistence disabled. Structured responses are validated locally. |
| Phases 5–6 | Dry runs are read-only. Only the maintainer-approved queue is eligible. The controller owns every Git and GitHub write, and only allows a task ref and draft creation. Workspace and subprocess probes gate live activation. |
| Phases 7–8 | SQLite owns reservations, task and agent history, diff artifacts, checks, and PR identity. The CLI includes `doctor`, `plan`, `status`, `run`, `start`, `stop`, and recovery and reporting commands. |
| Phases 9–10 | The factory has regression tests and end-to-end tests with local Git and mocked providers. Installation, operation, trust boundaries, and recovery are documented. This report records the live prerequisites and test evidence. |

## Previous readiness verification

| Command | Result |
| --- | --- |
| `python -m pytest tests/test_factory.py tests/test_factory_workflow.py -o addopts= -q --tb=short` | 164 passed, including 14 end-to-end scenarios. |
| `python -m pytest tests/test_cli.py tests/test_compiler.py -o addopts= -q --tb=short` | 42 passed. |
| `python -m pytest tests/ --cov=aksharamd --cov-report=term --cov-fail-under=72` | 3 failed, 3,872 passed, 32 skipped, 4 xpassed. Coverage was 80.68%. The three failures in `test_pdf_image_bbox_metadata.py` tried to write under the base interpreter's read-only pytest installation. All three passed unchanged when rerun with pytest in a writable temporary venv. |
| `uv lock --check --offline --no-cache` | Passed. |
| `ruff check aksharamd/ tests/ benchmarks/ factory/` | Passed. |
| `mypy aksharamd/ factory/ --ignore-missing-imports --no-error-summary` | Passed. |
| `bandit -r aksharamd/ benchmarks/ factory/ -ll -q` | Passed. Bandit emitted comment-parsing warnings. |
| `python -m factory doctor` | Passed the installed CLI checks, MXC boundary probes, isolated tool startup, and synthetic isolated pytest run. A separate invocation under the outer session sandbox failed in the MXC builder canary. |
| `Verification.run` on the trusted local checkout, using temporary SQLite state and `tests/test_cli.py` as the target | All six checks passed under MXC. Targeted pytest passed 20 cases and fast pytest passed 42. The cold mypy check took about 206 seconds. The smoke test ran without an agent turn, task branch, or GitHub write. |
| `git diff --check` | Passed. |
| `python -m factory run --issue 219 --dry-run` | Issue #219 was open, scored 24, and remained ineligible on its explicit hold. |

Dependency audit commands used the existing lock with a temporary uv tool
environment.

```powershell
$auditRequirements = Join-Path $env:TEMP 'akshara-factory-audit-requirements.txt'
uv export --locked --offline --no-cache --no-emit-project --no-hashes --extra dev --output-file $auditRequirements
uvx --no-cache pip-audit --disable-pip --no-deps --timeout 10 -r $auditRequirements
```

The audit exited 1 with 123 vulnerability reports across 11 packages in the
locked development export. Its results are separate from the GitHub job's
independently resolved environment. The lockfile and CI requirements were
preserved.

The previous Claude Code full-bootstrap attempts encountered a network
restriction or timed out at 220 and 300 seconds. The stabilization results
above distinguish the new focused approval from full-bootstrap review.

## Safety and limits

- The controller runs on one Windows host with one trusted state directory.
  Windows process jobs supervise subprocesses. MXC canaries exercise allowed
  workspace writes, denied reads and writes to external files and Git metadata,
  offline loopback denial, a restricted environment, and read-only verification
  source with separate writable scratch. The host has returned both a passing
  preflight and `3221225794` (`0xC0000142`) in the builder canary. Any preflight
  failure blocks live execution.
- GitHub reported `main` protected with one required approving review. GitHub
  reported `develop` unprotected. The maintainer owns branch rules and should
  confirm required human review and CI on `develop` before the pilot.
  GitHub also reported read-only default workflow permissions and disabled
  GitHub Actions PR approvals. Those defaults are separate from the local
  MXC boundary and permissions declared by individual workflows.
- Review uses the scoped diff and approved criteria. The installed binaries,
  managed OS and agent policy, Git configuration, controller checkout,
  provider authentication, and fetched integration base are trust inputs.
  Credential checks catch recognizable patterns. Tool-free Claude Code review
  uses the CLI settings and normal provider connection.
- GitHub checks for conflicting PRs and existing task refs reflect the state
  when read. SQLite reservations cover one coordinator and state directory.
  A remote actor can change GitHub state between reads. Uncertain publication
  retains its reservation for manual inspection and is reconciled read-only.
- The local gate runs targeted tests, offline lock consistency, Ruff, mypy,
  Bandit, and CLI/compiler fast tests. The GitHub workflows provide the full
  test, dependency, wheel, and platform matrices. The supervisor does not
  return an unattended merge decision.

## Supervised pilot

The maintainer needs to approve and integrate the bootstrap, enable and verify
branch rules for `develop`, and address the dependency audit findings in the
existing lock. Obtain full independent review and approve the execution
baseline before rollout. Keep issue #219 on hold because its literal fractional
thresholds conflict with the frozen `85/70/50` scale. Select one bounded
alternative and record its approved scope, acceptance criteria, and immutable
issue snapshot. Use a foreground terminal and require a stable passing MXC
preflight before running it.

```powershell
uv sync --locked --extra dev --no-editable
. .\.venv\Scripts\Activate.ps1
gh api repos/K2alyan/aksharaMD/branches/main --jq '.protected'
gh api repos/K2alyan/aksharaMD/branches/develop --jq '.protected'
python -m factory doctor
$pilotIssue = 129 # Example after explicit scope approval
python -m factory plan --issue $pilotIssue
python -m factory run --issue $pilotIssue --dry-run
```

After the preceding commands pass and the maintainer authorizes the pilot,
run `python -m factory run --issue $pilotIssue`. From another terminal with the same
environment, run `python -m factory status --issue $pilotIssue` and
`python -m factory logs --issue $pilotIssue`. Use `python -m factory stop` to stop at a
safe stage boundary and `python -m factory recover --issue $pilotIssue` to reconcile
without agents or outbound writes.

The supervised pilot still needs to demonstrate real provider turns, all six
checks inside MXC on a reviewed task, the authenticated task-only Git push,
the GitHub draft receipt, and CI on the sealed SHA. Review the draft and its
checks manually before any merge or decision to enable continuous execution.
Before enabling two live workers, confirm that two disjoint pilot worktrees
and their verifier scratch directories remain isolated during concurrent use.
