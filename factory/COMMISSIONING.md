# Factory commissioning

**NO-GO for live operation while approval gates remain open.** The
bootstrap remains local. This packet accompanies the
[remediation evidence](REMEDIATION-GO-NO-GO.md).

## Completed commissioning work

- Subscription canaries accepted exact requested models gpt-6.2-sol
  and claude-sonnet-4-6. Claude reported that exact identity. Codex 0.174.0
  did not emit a resolved identity in the probe. The factory records
  unknown observations explicitly, refuses model mismatches, and gates
  startup on the pinned model and subscription canaries. [Model policy](MODELS.md)
  The authenticated Codex catalog returned gpt-6.2-sol, gpt-6.2-astra,
  gpt-6.1-terra, gpt-6.1-sol, gpt-6-astra, gpt-6-sol, gpt-6-luna, and
  gpt-5.6-luna. Only gpt-6.2-sol was exercised and approved. The sampled
  Claude subscription reported claude-sonnet-4-6, which is the only
  approved reviewer ID.
- The deployment proposal records exact host and dependency manifests.
  The workstation's passing results do not replace a repeat run in the
  approved locked environment. [Deployment approval and commands](DEPLOYMENT.md)
- Fresh GitHub reads confirmed classic protection on main and develop.
  Both use the three strict GitHub Actions checks, administrator
  enforcement, no PR bypasses, and disabled force pushes and deletions.
  Both require zero GitHub approvals, matching the current
  solo_maintainer configuration. Repository auto-merge is off. The
  earlier team-mode checklist in the linked guide predates this read.
  The current CLI identity still has admin and maintain access and fails
  the publisher guard. No protected-ref actor allowlist was returned.
  A separate verified publisher route remains the live blocker.
  [GitHub settings and verification](GITHUB-COMMISSIONING.md)
- The documented #53 package is scoped to one Markdown file. #53 remains
  unlabeled and #219 is held. [Pilot scope, launch, monitoring, stop and recovery](PILOTS.md)
  The current GitHub read independently reproduced issue snapshot
  65263fdb3050f2dc178e7214659179720b534e3ab837fddc3209c96a22298fa3
  with no existing task PR or open PR conflict.
- Candidate roadmap packages have dependencies and acceptance criteria.
  They remain unassigned and unpublished. [Master roadmap](ROADMAP.md)

## Independent review verdict

**Approve** for the model policy and for both independent bootstrap
review packets. Claude Code reported claude-sonnet-4-6 for both
tool-disabled packets, whose union covers all 53 changed paths in Git
tree **25d4ff8b7ed06b80fef72a854cde2e70ad431dfa**, on base commit
eb6ef001d5cb74ab8dba265d71df5a22bdafcf2f. The evidence receipt records
the request digests, all reviewed path digests, findings and the actual
reviewer identity. Review covered the bootstrap. This commissioning
report records later observations separately.

The reviewers called out the team/solo documentation distinction,
missing Codex resolved-model telemetry, the collection-only approved
baseline, the publisher identity and the pre-existing workstation PDF
fixture path. Their approval covers the local bootstrap. An ordinary
Contents-read PAT cannot push a task branch and does not establish the
required end-to-end identity. Confirm the publisher architecture in the
GitHub commissioning guide before using any token recipe from the draft
identity discussion.

The subsequent GitHub App token-file draft changed the working tree. A
separate tool-disabled Claude delta review on tree
**d796011fde7b45a234eb35ca8f03da68b05e7ec1** returned **request changes**
for the publisher path and **approve** for the model policy. The draft
can accept an inconclusive identity lookup as a machine identity and
does not bind Git push to the identity checked for GitHub API operations.
Those are commissioning blockers. Confirm positive installation
identity, bind or independently prove the Git transport identity, and
verify the protected-ref and human-only merge boundary before using that
path. No token file was read or used in commissioning. The full test and
bootstrap approval above apply to tree 25d4ff8b, before the token-file
delta. Later operator documentation records read-only facts separately.

## Baseline evidence and four unexpected passes

The successful remediation inventory was collected against Git base
eb6ef001d5cb74ab8dba265d71df5a22bdafcf2f and source fingerprint
b10d0bc7bbc0efba60a389b6ed8ac5477f79a2d6f880761b865512e749b0ee62.
It recorded 3,957 cases, 3,921 expected passes, 32 existing skips and
four unexpected passes, with 80.68% coverage across 138 measured modules.
The exact comparison against the prior approved collection-only
baseline found 22 additions, zero missing cases, and flagged the
documented intentional test/CI changes and previously unrecorded
skips. This evidence precedes the commissioning code changes.

The commissioning collection contains 3,980 unique IDs and retains every
ID in the 3,935-case approved collection. Compared with the remediation
inventory, six historical protection-case IDs were renamed into team-mode
cases in the concurrent governance edit. Their weakening cases were
retained, and additional solo-mode cases were added. Treat this as an
intentional baseline change requiring approval rather than dropping the
prior evidence.

The exact approved tree above passed a complete verification run in an
isolated checkout. Of 3,980 cases, 3,944 passed, 32 skipped and four
unexpectedly passed. No tests failed or were deselected. All 219 factory
cases passed. Coverage was 80.68% across 138 modules. The separate
untraced gate passed ten samples with a 3.81 ms maximum against 50 ms.
The comparison found 45 additions and no removals from the approved
collection. None of the matching prior executed outcomes changed.

The source fingerprint is
1b457eb923921b723ef2dc461a55511ac6bb649c2b06513d9b489ae2b6e47c97.
The executed inventory SHA-256 is
69237b2daa7f18d885856825949c995e77ab31b782ea4e1c95bf75e552a44f2c.
The coverage JSON SHA-256 is
94618992839b515b968d373caa5d93057caee9619a8718dbe3fd64b368a5b5a2.
The exact executed inventory, coverage JSON, offline-cache profile and
comparison are private vault entries. The record prefix is
aksharamd-commissioned-tree-9b9fa482-c406-4387-a568-2db06ae1e8fe.
The separate installed-environment inventory SHA-256 is
72874359e5c7663d70073d9feef0c94e2904f970a0f7808bd81f0fe141b19a19.
The approved collection baseline remains in place. Its comparison still
flags unrecorded skip outcomes and intentional source-policy differences.

The four XPASS cases belong to tests/test_source_candidate_assessment.py.
They exercise duplicate table matches, Markdown cell formatting,
flattened table structure, and table detection under the text limit.
All four passed on Windows with --runxfail. Each existing non-strict
marker cites Linux PyMuPDF table detection. Retain the markers for this
promotion. Verify the same four assertions on the locked supported
Linux runner before narrowing the markers to Linux or removing them.
The existing Ubuntu WSL 2 image has Python 3.12.3 but lacks pytest and
PyMuPDF. No Linux packages were installed and no Linux result is claimed.

## Private evidence and backup

The canonical private store is
**%LOCALAPPDATA%/AksharaMD/factory-commissioning/factory.sqlite3**.
The vault uses an inheritance-protected Windows ACL scoped to the owner
and SYSTEM. Import preserves the original bytes and SHA-256. It rejects
credential-like inputs and leaves authentication directories outside
the vault. The historical inventory includes a named, deliberately
synthetic test fixture, which the admission scan recognizes without
changing the stored bytes. Check inventory and export only from the
approved private directory.
An encrypted snapshot and isolated restore reproduced all 29 records
with identical per-record digests. The verified ledger snapshot SHA-256
was 241ad83f33e660ea3c0299b290422f449c49e70f914da016a0ea28b27db664ab.
The redundant temporary originals were retired after checksum verification.
The rehearsal used a disposable key. Maintainer approval still covers
durable backup media and key custody.

~~~powershell
$env:AKSHARA_FACTORY_STATE = Join-Path $env:LOCALAPPDATA 'AksharaMD/factory-commissioning'
python -m factory infra evidence list
python -m factory infra evidence export <exact-record-name>
python -m factory infra backup <approved-new-private-backup-directory>
python -m factory infra restore <encrypted-backup-directory> <new-isolated-private-restore-directory>
~~~

Back up from the private console with a strong passphrase held separately.
Review the encrypted retention location, recovery key custody, restore
authorization and remote reconciliation before assigning a restore to a
live coordinator. [Operations and recovery](OPERATIONS.md)

## Baseline promotion after approval

Use the selected, approved deployment interpreter. Capture fresh results
against the intended exact checkout and host profile. Compare against the
current baseline before promoting. Resolve unexplained changes first.
An intentional policy or test change requires a recorded approval.

~~~powershell
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$id = [guid]::NewGuid()
$env:COVERAGE_FILE = Join-Path $env:TEMP "akshara-$id.coverage"
$inventory = Join-Path $env:TEMP "akshara-$id-tests.json"
$coverage = Join-Path $env:TEMP "akshara-$id-coverage.json"
& $factoryPython -m factory tests inventory --run --coverage $coverage --output $inventory
& $factoryPython -m factory tests compare --inventory $inventory --require-run
$approval = Read-Host 'Maintainer approval reference and rationale for intentional differences'
& $factoryPython -m factory tests baseline --inventory $inventory --reason $approval
& $factoryPython -m factory tests compare --inventory $inventory --require-run
~~~

Review the promoted baseline diff separately. Use the existing approved
GitHub workflow for any later commit or publication. A candidate
inventory and a positive test run do not themselves promote the baseline.

## Maintainer decisions

1. Approve the pinned model IDs and subscription limits, with usage
   credits disabled unless separately authorized. Accept only an
   independent code review verdict for the exact intended bootstrap tree.
2. Approve the locked deployment, permitted artifact cache and optional
   profile, locked Linux marker investigation, mandatory baseline and
   recorded skips/XPASS outcomes. Approve the dependency remediation
   batches separately in the private queue.
3. Approve both server-side branch policies and an independently
   verified publisher separation that cannot merge the protected refs.
   Keep auto-merge off and agent processes away from publication
   credentials. Confirm the private encrypted backup location and key custody.
   The working configuration now contains the independently added
   solo_maintainer mode. Explicitly select team with one required GitHub
   approval or approve solo with zero GitHub approvals and a proven human-only
   merge path. Keep a PR mandatory in either mode. Verify that the selected
   policy is exposed by the classic protection API and that all three
   required checks, strictness and administrator enforcement still apply.
   Before the pilot, verify the Integration job on a develop-targeted
   validation PR after bootstrap publication has been separately approved.
   Resolve and independently review the identified identity-control
   findings before approving any newer publisher implementation.
4. Explicitly authorize bootstrap publication and the scoped supervised
   #53 run only after the gates pass. Approve the label, current issue
   snapshot, file scope, token budget and one pre-existing ParseBench skip.
   Use the launch commands in [the pilot package](PILOTS.md).
5. Consider continuous operation only after the supervised draft reaches
   CI completion, live publication/recovery is reconciled, and an
   authorized two-task test proves disjoint reservations, cooldowns,
   interruption recovery and the two-worker ceiling. Then authorize
   continuous operation explicitly in its own action.
