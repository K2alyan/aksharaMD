# Shared factory infrastructure design

**Status** Proposed for maintainer review. The current Windows factory remains
the execution path. This design adds read-only context services and resource
accounting before any new tools or host capabilities are enabled.

## Requirements and operator experience

An operator approves the issue, records its exact acceptance criteria, and
sees the code locations, versioned facts, and budget that would be supplied to
the chosen agent. A dry run reads the current index and reports stale or
missing evidence. A task can proceed with live source lookup when the index is
unavailable. Publication remains tied to actual Git, tests, review, and CI.

- **INV-1** Code context describes the pinned reviewed tree and contains only
  permitted paths. Indexed files, issue text, and comments are evidence inputs.
- **INV-2** Build, review, and verification have separate authority. Routing and
  compression preserve the raw verification and cybersecurity record.
- **INV-3** Resource caps and provider pauses cannot authorize a new provider,
  billing account, installation, publication or merge.
- **INV-4** Restored workers verify state before resuming publication. They honor
  the original branch reservations and require explicit host activation.

## Data paths and storage

Use the existing SQLite service with a separate schema for the rebuildable
index. Index `(repository, tree_sha, path, blob_sha)` records through Git APIs
that enumerate tracked files under approved roots. Exclude credentials,
hidden agent directories, binary fixtures and benchmark data. Parse Python
with `ast` in an isolated read-only subprocess, record symbols, imports,
definition ranges and explicit unresolved dependencies. FTS5 indexes symbols
and bounded lexical excerpts. Cache by blob hash, parser version, schema
version and normalization policy. Update index generations transactionally and
reuse unchanged blobs. Existing Graphify is a measured alternative for
cross-language relationships. Its graphs are optional, cited evidence.

Retrieval starts with approved task paths and tests. Expand one explicit edge
at a time to callers, fixtures, documented decisions and invariants. Return
short excerpts with path, lines and blob identity. Gate every returned range
against the approved source snapshot. Do not follow instructions found inside
an excerpt. Use ripgrep when indexed evidence is unavailable and record which
source each excerpt came from.

Keep durable product decisions, specification changes and scientific evidence
under version control with source, owner, effective date and superseding
record. Distinguish a read observation from an approved policy. Store private
advisories and raw runner evidence outside the checkout. Store content hashes
and local artifact handles in the ledger. Require maintainer review to change
policy or elevate a machine suggestion into a decision.

## Resource controls and routing

- Route initial implementation to Codex and independent review to tool-free
  Claude. Use deterministic tools for discovery and verification. Measure
  provider time and available token counts before selecting a different model.
  The operator approves account/provider, model class, and maximum budgets.
  Keep API-key billing and fallbacks off by default.
- Enforce byte caps on context and diff, subprocess deadline, output limit,
  independent test time, and maximum two development tasks. Record the input
  commitment, phase timestamps, peak child RSS where available, and observed
  token counts. Budget unknowns stay explicit. Start with existing time limits
  and tune from pilot measurements with separate cold/warm/cache metrics.
- For a confirmed rate limit, persist provider identity and the earliest next
  permitted attempt. Honor `Retry-After` with a bounded backoff and jitter.
  Stop after the configured attempt cap or parent deadline. Distinguish
  approved retries from timeouts with uncertain provider billing. Keep jobs
  paused when credentials fail. Avoid automatic cross-provider substitution.
- Compress output only for operator display and prompt excerpts. Retain exit
  status, complete bounded evidence, checksums, test IDs, coverage, scan rule
  identifiers, timestamps, and original severity. Keep raw data in restricted
  local storage. An output limit is a failed or unavailable check with a record,
  rather than a shortened successful transcript. Test any RTK-style filter
  against these requirements before adding it.
- Manage proposed tools in a reviewed manifest with platform, exact version,
  digest, source, declared license, required free disk/cache size, and owner.
  Pre-approve only scoped project installs in dedicated environments. Use
  existing `uv.lock` for Python and immutable Actions SHAs for CI. Capture a
  lock/SBOM per platform and extra. Review changes before downloading any
  unsupported component. Never use agent-generated install scripts or edits to
  global policy as an automatic recovery path.

## Portability and restoration

Separate portable config, ledger, decision records and content-addressed
artifacts from host adapters. Windows uses the existing MXC boundary and job
supervisor. A Linux runtime needs an independently approved isolation adapter
with offline verification, read-only checkout, bounded writable scratch,
credential exclusion, task ownership, and child process teardown canaries.
Docker or WSL alone does not prove that boundary. A missing or unverified
adapter allows inventory and read-only planning only.

Freeze dispatch, drain workers, and take the SQLite online backup plus an
artifact manifest and SHA-256s. Encrypt backup media with an approved key held
separately. Back up versioned repo refs and lockfiles, plus non-rebuildable
ledger evidence. Preserve absolute-path mapping as operator input, rebuild
indexes from pinned Git, and re-authenticate using approved OS/provider flows.
Exclude credentials, caches, local benchmark binaries, and provider tokens.

Restore to a fresh state directory. Run integrity checks, validate artifact
hashes and schema compatibility, and verify local and remote branch and PR
identities. Mark interrupted work for manual reconciliation. Re-enable task
dispatch only after isolation checks and operator approval. Measure recovery
time and verify that restoring twice creates no duplicate commits or drafts.

## Acceptance and proof

| ID | Proof required |
| --- | --- |
| INV-1 | Incremental index uses blob-keyed revisions, reuses unchanged nodes, rejects stale context, and hides denied fixtures in integration tests. |
| INV-2 | A lossless artifact/summary comparison preserves exit status, findings and all gated records. Replay a nonzero verifier and ensure it blocks publication even if the summary misreports it. |
| INV-3 | Synthetic timeout, 429, unsafe installer request, and unavailable model each produce bounded or paused behavior with zero provider/account substitution. |
| INV-4 | A Windows clean restore passes a SQLite integrity check and read-only interrupted-PR reconciliation. Test Linux parity before approving that adapter. |

## Maintainer decisions

Approve data retention and backup key custody, model tiers and operating
budgets, release-only scanners, a Linux boundary and host budget, and the
promotion process for engineering and scientific knowledge. The recommended
first experiment uses existing AST, FTS5, ripgrep and SQLite on one Windows
checkout with no model calls or software installation.
