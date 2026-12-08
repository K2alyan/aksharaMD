# Final operational commissioning checklist

**NO-GO for publication or live execution.** The production installation and
branch-policy preflight are operational. The remaining gates are locked
deployment and dependency-audit evidence,
baseline approval, and explicit publication and pilot authorization.

## Current evidence

| Gate | Evidence |
| --- | --- |
| Production publisher | Trusted controller returned `{"publisher":"verified App installation","branch_policy":"verified"}`. The working configuration and protected receipt stay in the trusted controller. |
| Actual process isolation | `python -m scripts.factory_isolation_canary --models` passed on the host. Two actual Python children and native CLI/MXC preflights excluded all seven injected non-secret variable names. The model run completed 17 audited launches. Claude reported `claude-sonnet-4-6`. Codex accepted the pinned `gpt-6.2-sol` request with no independent resolved-model field. |
| Workstation checks | 294 factory regressions passed. Ruff, mypy (product and factory), Bandit (product, benchmarks and factory), offline lock consistency and the separate 50 ms performance gate passed. The standalone maximum was 7.05 ms across ten samples. These receipts use the existing workstation interpreter. |
| Disposable authorization | **Passed.** All nine App denials, the maintainer CI server denial, both human merge controls, and renewed App branch publication and draft PR creation passed on pinned fixtures `1487638433` and `1487640115`. The maintainer approved closure. The private evidence inventory is `authorization-trial-1487638433-1487640115-gate-closure.json`. [Trial runbook](AUTHORIZATION-TRIAL.md) |
| Locked deployment | Offline sync resolved 250 lock records and could not install because the cached Windows wheel for `torch==2.13.0` was absent. The approved audit tool is also needed. |
| Issue #53 | Trusted dry-run correctly reported missing approved scope. Read-only GitHub checks found no task branch or PR, and the eligibility label was absent. [Single-file scope and pilot package](PILOTS.md) |

## Remaining maintainer actions

- [x] **Close the disposable authorization trial.** The maintainer approved
  the completed trial and its private receipts. [Trial runbook](AUTHORIZATION-TRIAL.md)
- [ ] **Provision and approve the locked profile.** Provide a reviewed,
  prefilled offline uv cache including the Windows wheel for
  `torch==2.13.0`, native prerequisites and approved model cache. Use
  [deployment approval](DEPLOYMENT.md) with the clean publication candidate.
  Provision the approved `pip-audit` scanner and advisory source, run the
  locked commands below, and disposition findings. Keep the old environment
  available until the replacement is approved.
- [ ] **Review and approve the executed baseline candidate.** Compare the
  locked inventory with the tracked baseline. Review every changed guard,
  addition, skip/XPASS outcome and missing case, and record the approval
  reference and exact candidate tree before promotion. Confirm the exact
  missing ParseBench design-artifact skip or approve a separate fix.
  Retain the four known XPASS markers pending locked Linux verification.
- [ ] **Authorize bootstrap publication separately.** Review the local
  draft body and staged candidate. After locked evidence and baseline
  disposition, refresh `develop` and reverify any change to the candidate.
  Explicitly authorize a push of the bootstrap branch and opening its draft
  PR against `develop`. Human merge remains a separate decision.
- [ ] **Approve #53 scope and eligibility.** Approve the four criteria and
  single writable file in [the pilot package](PILOTS.md). Create and apply
  `factory:eligible`, recheck the snapshot and conflicts, and add the normal
  ticket to the trusted controller configuration. Keep #219 held. Run the
  read-only plan and dry run and confirm exactly one selected ticket.
- [ ] **Authorize the supervised #53 run separately.** Run in foreground
  for one issue, monitor the draft and CI, and use the documented stop and
  reconciliation procedures if interrupted. Require a new decision for any
  merge, release, or continuous operation. Review recovery receipts and the
  private backup before approving continuous operation, with the two-task cap.

## Locked verification and baseline promotion

Use the approved deployment interpreter and a clean candidate checkout.
Keep evidence outside the tree. Supply the existing production publisher
configuration only on the trusted controller and certify the publisher
against the candidate code there. The distributed config template omits
deployment identity fields.

~~~powershell
git rev-parse HEAD 'HEAD^{tree}'
uv lock --check --offline --cache-dir $cache
uv pip check --python $factoryPython
& $factoryPython -m scripts.factory_isolation_canary --models
& $factoryPython -m ruff check aksharamd/ factory/ tests/ benchmarks/ scripts/factory_isolation_canary.py
& $factoryPython -m mypy aksharamd/ factory/ --ignore-missing-imports --no-error-summary
& $factoryPython -m bandit -r aksharamd/ benchmarks/ factory/ -ll -q
& $factoryPython -m pytest tests/test_cli.py tests/test_compiler.py -q --tb=short
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$id = [guid]::NewGuid()
$inventory = Join-Path $env:TEMP "akshara-$id-tests.json"
$coverage = Join-Path $env:TEMP "akshara-$id-coverage.json"
$env:COVERAGE_FILE = Join-Path $env:TEMP "akshara-$id.coverage"
& $factoryPython -m factory tests inventory --run --coverage $coverage --output $inventory
& $factoryPython -m factory tests compare --inventory $inventory --require-run
& $factoryPython -m factory tests report --inventory $inventory
~~~

The executed inventory runs the complete suite under the 72% floor and the
independent untraced performance subprocess. Check every exit code before
using the evidence. A comparison difference is an approval input. Run
`& $factoryPython -m factory publisher-check` separately in the trusted
deployment configuration.
Use the approved audit interpreter against the locked site-packages.

~~~powershell
$lockedPackages = Join-Path $env:UV_PROJECT_ENVIRONMENT 'Lib/site-packages'
$vault = Read-Host 'Path to the approved private evidence vault'
$auditPython = Read-Host 'Path to the approved interpreter with pip-audit'
$auditEvidence = Join-Path $vault "locked-$id-pip-audit.json"
& $auditPython -m pip_audit --path $lockedPackages --format json --output $auditEvidence
~~~

After explicit approval of that executed inventory

~~~powershell
$approval = Read-Host 'Maintainer approval reference and rationale'
& $factoryPython -m factory tests baseline --inventory $inventory --reason $approval
& $factoryPython -m factory tests compare --inventory $inventory --require-run
git diff -- factory/test-baseline.json
~~~

## Earlier commissioning evidence

- The approved defaults remain `gpt-6.2-sol` for implementation and
  `claude-sonnet-4-6` for review, with a maximum of two concurrent tasks
  and no paid API fallback or additional credits.
- The coordinator requires positive GitHub App and installation identity,
  exact grants, and a token scoped to the AksharaMD repository. It accepts the
  legacy and stateless installation token formats, requires a provider-issued
  expiry, and renews automatically. Git uses that same publisher identity
  through an isolated HTTPS transport. Draft creation uses the installation
  token and an uncertain write is reconciled before any further action.
- Publication checks the classic protection for both branches and the active
  human-only ruleset. The approved classic checks are
  `Fast Gate (Python 3.11)`, `Fast Gate (Python 3.12)` and
  `Integration (Python 3.11)`. Required PRs, strict checks, administrator
  enforcement and zero GitHub approving reviews remain the approved policy.
- Host `python -m factory doctor` passed the MXC filesystem, metadata,
  environment and loopback probes and the isolated verification tool canaries.
  An invocation nested within the session sandbox failed to start the MXC
  builder canary. Running the doctor on the host resolved that measurement.
  Synthetic probes verified the RS256 signature and claims, rejection of an
  inherited publisher directory ACL, and acceptance of the documented
  owner-and-SYSTEM ACL. They also verified one authenticated read retry
  after HTTP 401, no replay of a draft POST, and credential denial for
  agent and offline subprocesses.
- Ruff, product mypy, the product and publisher Bandit scopes, and
  `uv lock --check --offline` passed. The publisher preflight without a
  configured App blocked. The untraced gate on the isolated candidate
  measured a 3.98 ms maximum in the standalone run and 47.35 ms in the
  complete evidence run. Both used ten untraced samples and passed the
  existing 50 ms threshold.
  A supplementary scan of all factory files reported low-confidence
  B608 in the earlier snapshot reader. It reads a fixed schema table
  allowlist. The publisher delta scan passed.
- The 105 advisory groups and prioritized batches remain in the private
  vault. No recorded exposure requires changing a dependency for the
  documentation-only #53 slice. The slice does not ingest untrusted PDFs,
  images, archives or external corpora. The publisher signs with a locally
  provisioned RSA key. The existing workstation dependencies differ from
  the approved lock. No dependency exceptions were accepted.

## Independent publisher verdict

Claude Code 2.1.117 returned **approve** using the existing authenticated
subscription and reported `claude-sonnet-4-6`. The bounded review covered
publisher identity, renewal, Git and PR authentication, subprocess isolation,
and protected-ref policy on candidate Git tree
`f1dd66b45f3ef1402ac83ec114213acc929eb0cc` (base commit
`eb6ef001d5cb74ab8dba265d71df5a22bdafcf2f`). The prior complete approval
for tree `25d4ff8b7ed06b80fef72a854cde2e70ad431dfa` is preserved.
Claude's two low-severity observations concerned deliberate draft POST
non-retry and the ordering of equivalent path checks. Both were judged safe.
The permissions tests already exercise missing grants, extra grants and excess
access. The disposable trial remains mandatory.

| Claude invocation | Request | Wall time | Provider evidence |
| --- | --- | --- | --- |
| 1 | 46,248 bytes | 175.7 s | Timed out. Token and quota telemetry unavailable. |
| 2 | 51,932 bytes | 164.8 s | Allowed. 4 uncached input, 24,034 cache creation, 17,179 cache read, 7,482 output tokens. Zero tool calls. |

One retry, zero builder calls and no paid API fallback. Context used targeted
source and test excerpts. Both receipts are in the approved private vault.
The verdict receipt SHA-256 is
`d8bf1e86f34c07122216613799df885a7ba9e7cd9173036218b54f879ae80124`.

## Executed evidence and proposed baseline

On the same isolated Git tree, Windows AMD64 and CPython 3.12.2 collected
4,046 cases. The run passed 4,010, skipped 32, reported four XPASS, and
had zero failures, deselections or xfails. All 285 factory cases passed.
Product coverage reached 80.68% across 138 modules against the 72% floor.
The executed inventory SHA-256 is
`277072e71e5b5980e086a1ee923f463d7b965960277ebbf18cc171f1219d7ddd`.
The test source fingerprint is
`4c4a93d753d3a164b89a037b80b39ecb9a6d777d42c7101e26e49316664b16d8`.

The comparison returned exit 1. The proposal adds 111 cases and retains all
3,935 approved test IDs. It also records outcomes, timing and module
coverage. The comparison requires disposition of 32 skips previously
unrecorded in the baseline, eight policy file fingerprints, and 13
test or support fingerprints. All skip and XPASS IDs match the previous
successful commissioning run. Seven policy fingerprints reproduce as
line-ending differences. The eighth is the existing CI performance gate
change. Review the 13 test fingerprints and their behavioral coverage
before approving promotion. Keep checkout byte handling consistent when
capturing and promoting the approved locked run.

The private vault holds the coverage, checkout profile, exit codes and
sanitized inventory and comparison under record prefix
`aksharamd-publisher-tree-4845c52b-8bc7-4d8b-b69c-5e06eff9055c`.
The scanner rejected raw inventory and comparison files because test IDs
contained known synthetic credential fixtures. The sanitized evidence
records the original SHA-256 digests. The raw files remain in the
verification host's temporary directory. Promotion requires fresh raw
evidence from the approved locked run.
