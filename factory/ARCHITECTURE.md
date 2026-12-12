# Factory architecture

## Executive summary

The foreground controller reads approved GitHub issues and drives a bounded
workflow through local Git, Codex, Claude Code, Windows MXC, and GitHub CI.
The local SQLite ledger owns task claims and records the reviewed revision.
A draft can reference only the same Git tree that passed independent review
and local verification. The operator owns merge, release, and deployment.

### System architecture

```mermaid
flowchart LR
    Operator --> CLI
    CLI --> Scheduler
    Scheduler --> Workflow
    Workflow --> Ledger[(SQLite)]
    Workflow --> Worktree[Git task worktree]
    Workflow --> Codex[Codex and MXC]
    Workflow --> Claude[Claude in print mode]
    Workflow --> Verify[MXC verification]
    Workflow --> GitHub[GitHub issues, drafts and CI]
```

### Dependency hierarchy

CLI and scheduler call the workflow, which owns ordering and uses the ledger
and external adapters. Agents receive data and return structured results. The
controller alone calls GitHub writes and publishes an authorized task ref.

The controller uses Python's standard library for argument parsing, TOML
configuration, SQLite state, worker threads, and subprocess supervision.
Verification uses AksharaMD's existing `defusedxml` dependency to parse
untrusted JUnit reports with DTDs and external entities disabled.

The controller runs from a trusted checkout with a local SQLite ledger. It
uses a fixed GitHub repository and integration branch. A maintainer-approved
ticket provides exact file ownership and acceptance criteria. The GitHub
adapter reads the full issue body and every comment page, then checks that
the issue fields stayed stable during pagination. The controller compares a
digest with the approved version. Model inputs contain the local criteria and approved diff
or findings. GitHub issue text and comments stay outside model prompts.

## Execution and persistence

An OS file lock gives one coordinator access to the ledger. An immediate
SQLite transaction claims a task, checks the active task limit, and reserves
its paths. An open draft retains those reservations until closure. An interrupted
publication without a confirmed PR retains its reservation for manual inspection.
Eligible issues are ordered by descending score and then issue
number. Worktrees use the exact commit advertised by the remote `develop`
branch. The fetch leaves the controller's `FETCH_HEAD` alone. A task
advances through claim, build, review, verification, publication and CI.
The manager verifies that Git registered the checkout as a linked worktree
of the controller repository. The ledger records its branch and base commit.
Before preparing a worktree, the workflow atomically admits one worker
against the persisted issue, branch, worktree path, and file scope.
The ledger records the approved acceptance criteria, issue snapshot,
writable paths, and required tests before worktree preparation.
The scheduler stops reading the ranked backlog once its worker slots are
filled. A completed worker wakes dispatch independently of the CI polling
interval. The coordinator settles each completed future once and records any
worker exit that left the task active.

The controller fingerprints the baseline checkout before Codex runs. It checks
unscoped files before passing selected files to Git. Links, reparse points,
non-UTF-8 source, unexpected files and sensitive policy paths fail the gate.
The controller generates a unified Git diff against the pinned base. It saves
the size-limited, credential-checked UTF-8 bytes, SHA-256 checksum and Git tree
for each implementation attempt in the same SQLite transaction that enters
review. The event history carries the metadata. Claude receives the captured
diff and returns structured findings. After a changes-requested verdict, the
controller checks that the worktree still matches the reviewed diff and tree.
Codex receives the validated findings as structured stdin data alongside the
original criteria, file scope, and test targets. Findings cannot expand that
scope. The controller allows up to two corrected builds and requires approval
of the resulting diff.
The workflow compares the reviewed tree and patch before and after verification.
The local verifier first checks the candidate against the maintainer-controlled
test baseline. It blocks changed discovery configuration and structural edits
to existing tests, fixtures, assertions, and skip markers. The separate
trusted-checkout evidence command records per-test outcomes and module coverage
for future release approval. See [test governance](TEST-GOVERNANCE.md).
Verification runs targeted tests, lock consistency, lint, typing, Bandit,
and the repository's fast CLI and compiler tests. The final commit references
the verified Git tree and has the fetched base as its parent.
Ruff scans the same source directories with Git ignore discovery disabled so
lint does not require access to the denied Git metadata.
The ledger records each check's command, result, and duration. Test checks
also require a passing case from each selected file. Each check has its own
sandbox scratch directory. Only report counts enter the ledger.

Live activation and publication require GitHub to report `main` and `develop`
protected. Publication rejects URL rewrites affecting the fixed remote and
records the commit ID first. Git pushes an explicit object ID to the generated
`refs/heads/factory/issue-N` only and reads the remote ref back before invoking
GitHub. The GitHub adapter creates a draft against `develop` and verifies the
returned head. If a response is lost
or the coordinator stops, a later run can attach an existing draft with the
exact recorded head. An interrupted task without such a draft requires manual
inspection. GitHub Actions must report both fast-gate jobs successful on the
recorded head. The ledger distinguishes pending, failed, cancelled, and
unavailable checks. Unavailable checks remain eligible for another poll.

## Trust boundaries

- Codex implementation uses an MXC workspace-write permission profile with
  default-deny reads, denied Git metadata and offline shell commands. The
  controller disables user configuration, project command rules, hooks, apps,
  plugins, browser use, MCP and approval escalation for implementation.
  The doctor exercises the builder's MXC profile with a local PowerShell
  canary. Before each invocation the controller rechecks the files, branch,
  and pinned commit. Codex receives the approved criteria, editable paths,
  verification test targets, and any review findings through stdin. The
  adapter requires a completed JSONL turn and a schema-shaped verdict, and
  keeps numeric token usage for the ledger.
- The reviewer runs from an empty trusted directory with tools and MCP
  disabled, no session persistence, and a JSON Schema for its verdict and
  findings. The controller reloads the captured patch, verifies its checksum
  and equality with the generated patch, and submits it alongside the approved
  criteria, file scope, and test targets. Review receipts identify the attempt
  and Git tree. Only a successful structured result with scoped findings can
  advance the task. The provider and installed reviewer binary remain trusted
  to receive the scoped source diff. Local policy or provider updates can
  affect the runner, which is why live preflight pins verified versions.
- Tests execute agent-controlled code under MXC with read-only task source,
  a read-only Python runtime, a private writable scratch directory and
  blocked network access. The controller's GitHub operation and agent harness
  follow their normal authenticated paths. Verification does not inherit
  provider keys, GitHub tokens, or the user's full process environment.
- Native Git, the controller checkout and its integration base, the OS,
  the installed tools, the Python environment, and machine-managed policy are
  trusted. File patterns catch common credential formats. They cannot classify
  arbitrary sensitive text. Keep credentials and private data out of the
  tracked integration tree and the local issue criteria.
- The coordinator uses Windows process jobs to stop supervised descendants
  on timeout or coordinator failure. A worktree provides branch separation.
  MXC provides filesystem and network restrictions for untrusted commands.
  Live execution stops when the isolation canary or required interface fails.

## Source map and verification

- [workflow.py](workflow.py) orders the independently reviewed build and gates.
- [adapters.py](adapters.py) constrains Git checkouts, publications, and GitHub requests.
- [state.py](state.py) records ownership, review artifacts, and durable task outcomes.
- [process.py](process.py) and [verification.py](verification.py) enforce the MXC
  profiles, verify tool startup, and run the mandatory checks.
- [test_factory_workflow.py](../tests/test_factory_workflow.py) exercises the
  complete workflow with real local Git and mocked provider responses. Host
  canaries, provider evidence, and live gaps are recorded in [READINESS.md](READINESS.md).

The ledger does not coordinate multiple machines or separate state
directories. Use one trusted state location. A GitHub outage may leave CI
pending and leaving a draft open is intentional. Bootstrap validation uses
mocked work, reads from GitHub, and a local host canary. A live hosted agent
turn or publication requires deliberate pilot activation.
