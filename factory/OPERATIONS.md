# Factory infrastructure and portability

`factory/toolchain.toml` pins the validated agent CLI versions and records
the model routing, request limits and cooldown policy. The verifier uses
the repository dependency lock. `infra tools` checks availability and
reports the manifest digest. The installation proposal in
[INFRASTRUCTURE.md](INFRASTRUCTURE.md) requires a separately approved
version, digest, publisher, license and rollback plan. Operator commands
use the existing subscription profiles.

```powershell
python -m factory infra tools
python -m factory infra index
python -m factory infra context 'layout features' --path aksharamd/plugins/parsers/layout_complexity.py
python -m factory infra knowledge --key pilot-policy --source 'Maintainer decision' --note 'Record scope before admission.'
python -m factory infra backup (Join-Path $env:TEMP 'akshara-backup')
python -m factory infra restore (Join-Path $env:TEMP 'akshara-backup') (Join-Path $env:TEMP 'akshara-restore-check')
```

The local index hashes up to 32 MiB of tracked text per refresh, extracts Python symbols with AST, and
rewrites FTS5 entries when bytes change. Search requires an explicit path
set. Import an existing offline Graphify artifact with
`infra index --graph <json> --graph-for <source_sha256>`. The importer keeps
relations between indexed paths and invalidates them when the source digest
changes. The operator must establish the graph's provenance. Automatic
Graphify execution requires a separate evaluation. The builder receives
bounded excerpts from approved worktree paths. Claude reviews the captured
diff without tools.

The output preview reports the raw digest and byte count and transforms
only the derived display. The verification gate consumes underlying test
reports and exit codes. RTK evaluation requires parity for exit, stdout,
stderr, and mandatory diagnostics on approved commands. Command
transcripts may contain private information and are excluded from ordinary
ledger records.

The task envelope covers input bytes, subprocess output, wall time and two
concurrent workers. The ledger retains provider-reported token usage where
available, durations and recognized quota cooldowns. Every task needs
both providers, so a recognized limit on either provider suspends new
claims until its cooldown expires. Hard token quotas,
per-process resource accounting and automatic RTK use remain follow-up work.

## Backup, restore and promotion

SQLite's backup API captures a consistent ledger including sanitized scoped
diffs, receipts, cooldown records and operator-maintained knowledge. The
backup bundle contains an AES-256-GCM authenticated encrypted snapshot.
The operator enters a passphrase at a private console. Scrypt derives the
key from a unique salt, and the backup stages the plaintext database in
memory. Use a randomly generated passphrase held in a separately approved
secret store. Use the repository's locked cryptography dependency.
The bundle excludes
the reconstructible index, worktrees, host configuration, temporary files
and agent authentication directories. Treat the bundle as private evidence.
Credential patterns supplement scope restrictions and have finite coverage.

Restore authenticates the ciphertext before writing a new local operational
SQLite file, then validates the database bytes, schema, foreign keys and
integrity. The new directory must be private and outside the checkout and
active state. Restore
leaves the active state in place. Before promotion, provision the approved
CLI and MXC environment again, run `doctor`, verify state directory access,
and reconcile every uncertain remote publication. Remain stopped until the
maintainer approves promotion. Treat restored worktree paths as historical
metadata and build fresh worktrees for any newly approved tasks.

Windows MXC is the sole verified live adapter. The execution boundary,
process supervisor, storage and toolchain contracts have no Windows-only
data format. Linux and macOS isolation require separate implementation and
validation.

## Admission and promotion

The required OCR Integration job runs on pull requests. Enforcing all three
required checks and administrator protections means changes to both
`main` and `develop` go through a reviewed PR, including urgent fixes.
Confirm this policy during branch-protection approval. Issue #219 is the
sole legacy `pilot = true` entry and remains held. All subsequent pilot
issues use the normal labeled, snapshot-approved path.

Operational admission refuses a collection-only baseline. Once the
maintainer approves the executed evidence and intentional changes, promote
with `python -m factory tests baseline --inventory <executed-json> --reason "<approval>"`
on the trusted checkout. Run `python -m factory tests compare --inventory <executed-json> --require-run`
against the promoted candidate before committing it. The reviewed baseline
must represent the intended verification environment.

## Publication recovery

After inspecting the failure and confirming the worker has stopped, run
`python -m factory recover --issue <number>`. A matching draft receipt
can advance to CI tracking. If the task has no remote branch and has never
had a PR, use `recover --issue <number> --release-unpublished` under the
coordinator lock. This only releases overlapping file reservations. The
interrupted issue stays recorded and ineligible for an automatic retry.
If the remote still has a task ref, a PR, or an uncertain result, retain
the reservation and resolve the remote state through maintainer review.
