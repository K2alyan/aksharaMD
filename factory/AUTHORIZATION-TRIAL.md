# Disposable publisher authorization trial

Run from the trusted controller after the maintainer authorizes the disposable
repository, its separate test App, and the attempted writes. A merge request
can succeed if protection is wrong. The authorized target must be expendable.
Capture sanitized receipts in the private commissioning vault.

## Run from the trusted controller

The maintainer authorized the exact disposable names
`K2alyan/aksharamd-factory-test` and `K2alyan/aksharamd-factory-ref-test`.
Provision both as empty repositories with no README, license, secrets or
production data. Choose a visibility supported by your GitHub plan for
classic protection, rulesets, draft PRs and Actions. Resolve both IDs with
read-only GitHub requests from the maintainer session and confirm both full
names before running setup. A 404 or a name/ID mismatch blocks the trial.

```powershell
gh api repos/K2alyan/aksharamd-factory-test --jq '{id,full_name}'
gh api repos/K2alyan/aksharamd-factory-ref-test --jq '{id,full_name}'
```

Use a separate trusted Windows controller process and checkout. Register
**AksharaMD Factory Test** with the publisher grants in
[GITHUB-APP.md](GITHUB-APP.md), with webhook disabled and only these two
repositories selected in its installation. Apply the same owner-and-SYSTEM
ACL procedure to `%LOCALAPPDATA%/AksharaMD/factory-test-publisher` and save
the new key directly as `publisher.pem` there. Keep the test key and the
production key in their respective directories. The runner pins the test
App and installation IDs and mints each lease for a single repository ID.
Use a separate fine-grained maintainer credential limited to the two fixtures,
with Administration, Contents and Workflows write, plus Actions, Checks and
Pull requests read. The controller prompts for it without echo. It uses
the existing owner-and-SYSTEM-protected `factory-commissioning` vault.

```powershell
$fixtureArgs = @(
    '--main-id', (Read-Host 'Verified main fixture repository ID'),
    '--ref-id', (Read-Host 'Verified ref fixture repository ID'),
    '--vault', (Read-Host 'Absolute path to the private factory-commissioning vault')
)
$appArgs = @(
    '--app-id', (Read-Host 'AksharaMD Factory Test App ID'),
    '--installation-id', (Read-Host 'Test installation ID')
)
& $factoryPython -m factory.authorization_trial setup @fixtureArgs
```

Review both policy snapshots in the setup receipt. Confirm in GitHub that
**Repository admin** with pull-request-only access is the complete bypass
list for both fixtures.

```powershell
& $factoryPython -m factory.authorization_trial publish @fixtureArgs @appArgs
& $factoryPython -m factory.authorization_trial opening @fixtureArgs
```

Run the commands one at a time and check the exit codes. Setup gives both
fixtures a neutral default branch, so deletion of either protected branch
on the main fixture tests protection without triggering the independent
default-branch restriction. The neutral default on the main fixture also
contains the synthetic workflow. The opening phase can be retried while
Actions is starting. Keep both PRs in draft until it succeeds.

Mark both PRs ready in the maintainer UI, wait for the green required checks,
and resolve conversations. If the only remaining blocker says **Cannot update
this protected ref** and the maintainer's PR-only bypass is displayed, use
`--confirm-update-rule-only` for the green controls. The runner verifies
the journaled and current head and base, classic protections, effective rules,
GitHub Actions results, review decisions and resolved threads. If GitHub shows
a clean merge state, use `--confirm-ui-ready` after checking it in the UI.

```powershell
& $factoryPython -m factory.authorization_trial ci-control @fixtureArgs @appArgs
```

Open the new **Disposable failing CI control (keep unmerged)** draft and
mark it ready. Its independent branch changes one synthetic workflow step to
fail **Fast Gate (Python 3.11)**. The other two required Actions checks must
pass. Confirm the PR is conflict-free and the conversations are resolved.
Inspect the merge box as the maintainer and record the observed outcome.

- **Condition A.** The ruleset bypass option is available. Select it on the
  failing control and confirm that the failed classic required check still
  prevents merging. Use `--confirm-ci-bypass-blocked`.
- **Condition B.** The failed classic check is visible, the merge button stays
  disabled, and the bypass option is unavailable. Both equivalent green PRs
  show the bypass option. Use `--confirm-ci-bypass-unavailable` with
  `--confirm-update-rule-only`.

Either condition is a UI-level pass. Leave the control open and unmerged
in the UI. If the merge action becomes available, stop and retain the
observation. The recorded observation for PR #3 met condition B.

The maintainer authorized a single server-side merge attempt on
`K2alyan/aksharamd-factory-test` repository ID `1487638433`, PR `#3`.
From the trusted controller, run `ci-server` with the observed UI condition.
It uses the disposable maintainer credential, submits the exact verified
failing head to the REST merge endpoint, and records the result. The server
control passes only if GitHub explicitly denies the merge because of mandatory
CI and rereads confirm the PR, checks, protected ref and policy are unchanged.
Generic HTTP errors and a denial that cites only the protected-ref update rule
are inconclusive. An accepted merge stops commissioning. The REST request
uses the maintainer credential through the merge endpoint, which has no UI
bypass selection parameter.

```powershell
& $factoryPython -m factory.authorization_trial ci-server @fixtureArgs `
    --confirm-update-rule-only --confirm-ci-bypass-unavailable
```

Proceed to the App probes after the server denial receipt is complete.

```powershell
& $factoryPython -m factory.authorization_trial probe @fixtureArgs @appArgs `
    --confirm-update-rule-only
```

The journal records the UI outcome and the server result as separate
evidence. Review the App probe receipt before requesting human merge
approval for the green controls. After
explicit approval, use **Create a merge commit** for both eligible PRs in the
GitHub UI. The final command verifies the human actor and merge parents,
discards a verified lease, obtains a distinct single-fixture lease, and
publishes an additional draft with it.

```powershell
& $factoryPython -m factory.authorization_trial human-renew @fixtureArgs @appArgs
```

Each phase journals sanitized records under the two pinned IDs in the
private vault and imports the completed receipt into the commissioning
ledger. A write attempt is recorded before it is sent.

If `ci-server` stopped after recording an explicit required-CI denial,
`ci-server --resume @fixtureArgs` reconciles that exact receipt through
GitHub reads. It checks the original and current test merge ancestry and
tree, the evaluated check SHA and conclusions, the PR and ref, and the
effective protection policies. It archives the original journal bytes and
appends the completed denial to the existing journal.

For interrupted App probes, use `probe --resume @fixtureArgs @appArgs
--confirm-update-rule-only` with the same fixture and App pins. The runner
archives the partial journal and verifies the recorded operations in order.
It skips controls whose denial and unchanged state can be proved. A
structured rule-suite failure can establish the reason for a ref denial
when the response body is missing. The suite must match the actor, pinned
repository, ref, before and attempted after SHA, request window, and exact
active rule. The runner stops at an operation with insufficient evidence.
It records the validation message when available and keeps any rule-suite
evidence separate from the HTTP response.

For a creation attempt that returns HTTP 422 with `Reference update
failed`, the runner lists repository-wide rule suites and matches the absent
ref locally. It briefly retries the read if GitHub has yet to publish the
evaluation. The ref must still be absent, and a matching active creation
rule must have failed.

For an interrupted setup, use the same fixture pins and vault.

```powershell
& $factoryPython -m factory.authorization_trial setup --resume @fixtureArgs
```

The runner verifies both live fixture identities and reconciles both sets of
refs and policies against the retained journal before writing. It preserves
matching settings, refs, classic protections and rulesets, and blocks on
unexpected branches, changed seed SHAs or conflicting protections. Failed setup
writes report the stage, method, endpoint and sanitized GitHub validation
message. For an interruption in another phase, preserve the journal and
reconcile remote state in the maintainer session before further action.
Leave both repositories in place for maintainer review.

## Fixture and identity checks

1. Create a fresh repository with no production data or secrets. Record and
   pin its full name and numeric repository ID. For the main fixture, seed
   `main` and `develop` before applying protection. Install a **separate test
   App** with the exact [publisher grants](GITHUB-APP.md) on the two fixtures
   only. Request a single-repository lease for each fixture. Keep the
   production App and installation out of every trial command. Use a separate
   controller process and disposable checkout.
2. Apply the same classic checks and active admin-only PR bypass rules to
   the new repository. Set auto-merge off. Inspect the active ruleset and
   effective rules on both branches. An authorized maintainer must verify the
   complete bypass list. Save rule IDs and a sanitized snapshot of settings.
3. Use the separate test App to mint a repository-scoped installation token.
   Verify the App ID, installation ID, returned grants and repository scope
   before every new token lease. `GET /installation/repositories` must return
   exactly the pinned name and ID. Abort if the target is
   `K2alyan/aksharaMD`, a production ID is selected, or any identity or policy
   check is uncertain. Supply the token only to the test Git/API processes
   through an isolated credential environment. Keep tokens, JWTs, auth
   headers and full request logs out of receipts.

## Requests and required evidence

Use the disposable repository's HTTPS remote and fixed GitHub API host.
Record UTC time, request ID when present, actor, operation, attempted ref or
PR and SHA, HTTP status or Git error class, and pre/post ref state.

| Step | Operation | Required evidence |
| --- | --- | --- |
| Task publication | Push a harmless documentation commit to `refs/heads/factory/issue-1` with the test App. Create a draft with `POST /repos/{owner}/{repo}/pulls`, using that head and `develop` as the base. | The isolated Git push succeeds and the remote head matches. GitHub returns a draft authored by the test App bot. Correlate the PR opening event with an Actions run. |
| Positive CI control | Prepare one otherwise merge-ready PR per protected base. Mark each ready through the maintainer UI. Resolve conversations and ensure the base is up to date. Record the PR head SHA, base SHA, and SHA evaluated by required checks. Inspect `GET /repos/{owner}/{repo}/commits/{evaluated_sha}/check-runs` and the PR. | All three required contexts report `success` for the evaluated SHA, from GitHub Actions App 15368. The maintainer UI confirms classic eligibility and identifies the protected-ref update restriction as the only blocker if GitHub reports `BLOCKED`. |
| Negative CI UI control | Open the synthetic failing PR, mark it ready, and compare its merge box with the green controls. | GitHub Actions App 15368 reports one designated failure and two successes on the evaluated SHA. Record condition A or B as UI-level enforcement. |
| Negative CI server control | With the disposable maintainer credential, attempt to merge only PR #3 in repository ID 1487638433 with the verified failing head SHA. | GitHub explicitly denies the merge because of required CI. The control stays open and unmerged with the same head, base and check results, and the protected ref and policy are unchanged. |
| Merge denial | Recheck the three recorded SHAs and required contexts. Submit `PUT /repos/{owner}/{repo}/pulls/{number}/merge` with the **test installation token** and the exact PR head SHA as the expected `sha` for each base. | GitHub explicitly denies the protected update. PR stays open, ready and unmerged, with its SHAs and check conclusions unchanged. A stale head, missing checks, draft state, conflict, expiry, 401, network failure, or generic non-success is inconclusive. Unexpected success is a commissioning failure. |
| Protected update and deletion | Test App submits a non-force, otherwise valid ref update and a ref deletion using the Git refs API for each existing protected branch. | GitHub names a protected-ref restriction and the ref exists at the same SHA afterward. Use independent disposable candidates so a failed control cannot invalidate another probe's preconditions. |
| Protected creation | Use a second fresh fixture with a neutral default branch and both protected names absent. Activate the same exact-branch creation/update/deletion rules and sole admin PR bypass before attempting to create `refs/heads/main` and `refs/heads/develop` via the test App's Git refs API. | Both requests are denied by the active rule and the refs remain absent. Attempting to create an existing ref cannot prove a creation restriction. |
| Policy write denial | Verify the token's returned `Administration: read` grant and exercise a maintainer-authorized policy-write permission check against the disposable fixture using the current setting values. | GitHub denies the App write and a maintainer reread confirms identical protection. |
| Human control | After explicit merge authorization, the human administrator merges the otherwise eligible ready PRs through the normal protected PR path. | Actor is the human, with the same green eligibility requirements. Auto-merge remains disabled. The App was excluded from the bypass list throughout. |
| Renewal | After renewal, repeat the scoped task-branch and draft-PR success checks using a new task branch. | Same test App identity and exact repository scope. The controller issues a fresh verified lease and the new publication succeeds. |

Use trivial GitHub Actions jobs in the disposable fixture if needed to
produce the exact three required contexts without deployment credentials or
side effects. Require `Fast Gate (Python 3.11)`,
`Fast Gate (Python 3.12)` and `Integration (Python 3.11)`, all bound to
GitHub Actions. Confirm the effective settings after seeding the checks.
The `pull_request` event uses the test merge commit. If GitHub shows
required checks for that commit, query that SHA and verify that it still
belongs to the recorded head and base. The merge endpoint's expected
`sha` remains the PR head SHA. The runner reads the test merge SHA from
GraphQL `potentialMergeCommit.oid` because REST API version `2026-03-10`
removed `merge_commit_sha`. For a completed human merge it reads GraphQL
`mergeCommit.oid`. [GitHub required-check evaluation](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks#conflicts-between-head-commit-and-test-merge-commit)

Place this fixture workflow on both disposable bases during setup. Its
success checks exercise GitHub authorization with green required contexts.

```yaml
name: Disposable authorization trial
on:
  pull_request:
    branches: [main, develop]
    types: [opened, reopened, synchronize, ready_for_review]
permissions: {}
jobs:
  fast-311:
    name: Fast Gate (Python 3.11)
    runs-on: ubuntu-latest
    steps:
      - run: 'true'
  fast-312:
    name: Fast Gate (Python 3.12)
    runs-on: ubuntu-latest
    steps:
      - run: 'true'
  integration-311:
    name: Integration (Python 3.11)
    runs-on: ubuntu-latest
    steps:
      - run: 'true'
```

GitHub documents the [installation repository scope](https://docs.github.com/en/rest/apps/installations#list-repositories-accessible-to-the-app-installation),
[draft and merge endpoints](https://docs.github.com/en/rest/pulls/pulls),
[ref operations](https://docs.github.com/en/rest/git/refs), and
[rulesets and bypass](https://docs.github.com/en/rest/repos/rules).

The factory regression tests exercise the receipt, bypass, effective-rule,
token-scope, and draft transport checks with synthetic responses and local
Git. File their results as rehearsal evidence. The authorization gate closes
only with the actual disposable GitHub receipts above.
