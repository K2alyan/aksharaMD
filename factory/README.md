# AksharaMD local software factory

The factory claims approved GitHub issues, runs Codex in an isolated Windows
workspace, sends the diff to Claude Code for independent review, and verifies
the reviewed tree before pushing a task branch and opening a draft PR against
`develop`. An operator decides whether to merge.

The [readiness report](READINESS.md) records the latest verification results
and supervised pilot prerequisites.

## Install and check the host

Use native Windows 11 with [Microsoft Execution Containers support](https://learn.chatgpt.com/docs/windows/windows-sandbox),
PowerShell 7, Python 3.12, Git, GitHub CLI, and uv. The live preflight supports
Codex CLI 0.174.0 and Claude Code CLI 2.1.117. Sign in interactively using the
existing accounts and normal credential stores. Git HTTPS pushes must already
work for the operator's GitHub account, and Git needs a configured author
identity. The factory does not source environment files or use provider API keys.

From the repository root in PowerShell 7 or Warp:

```powershell
uv sync --locked --extra dev --no-editable
.\.venv\Scripts\Activate.ps1
python -m factory doctor
python -m factory plan
python -m factory status
```

Use the same interpreter and factory state path in all terminal sessions.
`doctor` checks the installed interfaces and uses synthetic files and a temporary
listener to test isolation. It also starts uv, Ruff, mypy, and Bandit and runs a
synthetic pytest test in the offline verification profile. Doctor runs without
provider calls.
The PowerShell entry point is `pwsh -NoProfile -File .\scripts\factory-doctor.ps1`.

## Approve and preview an issue

1. Read the complete issue and comments. Resolve any product, evaluation or
   security decision with the maintainer.
2. Add the `factory:eligible` issue label and an entry in the trusted controller's
   `config.toml`. Use `python -m factory plan --issue N` to obtain the current
   snapshot for a newly proposed issue. Specify literal writable paths, targeted
   test files, acceptance criteria, dependency issue numbers, and the 1–5
   impact, severity, risk and effort values. The scheduler scores a task as
   `5 × impact + 4 × severity − 3 × risk − 2 × effort − number of writable paths`.
   A dependency must have been closed as completed.
3. Run `python -m factory run --issue N --dry-run`. The preview reads GitHub
   and any existing local ledger. Review changed snapshots before updating
   the approved scope. Priorities, issue text and comments cannot supply
   executable arguments.

`python -m factory plan` ranks approved tickets by score, breaking ties by
issue number. Prerequisites must be closed as completed before a ticket can
be selected. The preview shows which tickets are eligible and which fit the
next dispatch given the available worker slots and file ownership. A higher-ranked
selection reserves overlapping paths within the preview. GitHub read failures hold
the affected ticket while the planner checks other candidates.
The planner and worker also check for an existing task PR, explicit issue references
in open PR titles or bodies, and overlapping files in open PRs, including rename
sources. The worker repeats the checks before publication. These GitHub checks
reflect the PR state at the time of the read. SQLite reserves local task scopes.

Issue #219 is explicitly designated as the candidate pilot. It is held because
its literal thresholds use fractions, while both scripts on `develop` store
`85/70/50` on a 0–100 scale, as specified in
[Study Freeze Manifest V1 §1](../docs/evaluation/STUDY_FREEZE_MANIFEST_V1.md).
Correct the issue's acceptance criteria to use the frozen scale, then update
the approved snapshot and clear the hold in `config.toml`.

## Run the first live pilot

After reviewing the bootstrap and resolving the pilot hold, confirm that both
GitHub base branches are protected and the rules require human approval for
pull requests. Live dispatch and task publication verify the protected flag
for `main` and `develop`. Keep the trusted controller checkout open and run
the first three commands before starting the fourth.

```powershell
python -m factory doctor
python -m factory plan --issue 219
python -m factory run --issue 219 --dry-run
python -m factory run --issue 219
```

Proceed with the live command when the preview says `eligible: true` and
`doctor` passes. The command follows the task through local checks, draft PR
creation, and CI. Use another terminal to check `status`. Inspect the draft,
its checks, the ledger, and the task worktree before approving any merge.

After the pilot, activate continuous operation explicitly:

```powershell
python -m factory start
# In a second terminal using the same environment:
python -m factory status
python -m factory stop
```

`start` is a foreground coordinator. Use `stop` from a second terminal or
press Ctrl+C in the coordinator terminal to stop new claims and drain active
tasks at the next safe stage boundary. A command already in flight may finish
or reach its timeout first. If GitHub returns a draft receipt during shutdown,
the factory saves it before exiting. Worktrees and branches are retained for
manual inspection.

To reconcile a stopped run without starting agents, run
`python -m factory recover --issue N`. Omit `--issue` to reconcile the entire
ledger. Recovery marks abandoned tasks interrupted and reads GitHub for saved
PR status. An interrupted publication can attach only an open draft with the
recorded commit and task branch. Missing or mismatched PRs stay reserved for
operator inspection. Recovery never retries a push or PR creation.
An unsuccessful GitHub lookup or identity check is recorded in the task
history and makes the recovery command return a nonzero status.

The scheduler refills a free worker slot when a task finishes and polls CI on
the configured interval. Idle polling checks for a stop request within half a
second. If a worker exits unexpectedly, the coordinator records the interrupted
task and retains any publication reservation before dispatching more work.

An open draft reports pending, passed, failed, or cancelled checks for its
recorded head commit. A GitHub read failure marks the checks unavailable and
leaves the task pending for the next poll. One-shot CI monitoring continues
until it finds a terminal outcome or receives a stop request. Use `recover`
to refresh a pending task after a stop.

The coordinator reads configuration at startup. Restart it after editing local
scope or priority settings. Closing, assigning, or removing the eligibility
label from an ordinary approved issue takes effect through the GitHub checks.
The three switches under `[priorities]` enable their ticket groups. Backlog
covers bugs, debt, and regression prevention. New features covers feature
work. Parsing accuracy and reliability covers parsing, extraction, and
evaluation. The loader rejects unknown settings, dependency cycles, and
changes to the fixed safety policy.

## State and limits

The default Windows location is `%LOCALAPPDATA%\AksharaMD\factory`. Set
`AKSHARA_FACTORY_STATE` to a different trusted, local directory outside the
controller checkout if needed. The ledger keeps stages, timing, review findings,
available model usage, verification exit results, and GitHub PR and CI status.
Run `python -m factory status --issue N` to read one task's state and event
history in recorded order. The coordinator upgrades earlier ledger schemas on
startup. An unsupported schema version blocks use.

```powershell
python -m factory report
python -m factory report --issue 219
python -m factory logs --issue 219 --after 0 --limit 100
```

`report` summarizes statuses, open PRs, reported token usage by agent,
the latest review verdict, verification results, and CI. `logs` prints one
JSON object per event in ID order. Pass the last ID as `--after` to read the
next batch. Both commands read from SQLite. Known credential patterns are
redacted, and raw output, prompts, and diffs are excluded from event records.

Each `diff_captured` event records the implementation attempt, Git tree,
byte count, and SHA-256 checksum. The ledger stores the exact review patch
in a separate table. `Ledger(state_directory).implementation_diff(issue, attempt)`
returns its UTF-8 bytes when a capture exists. Full agent CLI output stays
transient. Limit access to the state directory and use the same state for
every session coordinating this checkout.

The draft PR body is assembled from approved criteria, changed files, review
receipts, and successful verification results. It includes a short excerpt of
each finding. The ledger retains the full validated findings.

This release targets one Windows host and a single trusted state directory.
It depends on the installed CLI versions, locally available Python dependencies,
and GitHub and provider access for live operations. Static file and diff checks
limit agent changes. Independent review still evaluates the substance of a
change. See [Factory architecture](ARCHITECTURE.md) for isolation and recovery.
