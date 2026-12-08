# AksharaMD factory master roadmap

The local bootstrap is the current implementation boundary. Rows marked
partial have a local capability with unresolved live, policy, or operational
dependencies. Proposed rows need a design or explicit maintainer approval.

| Division | Implemented | Partial | Proposed and exit evidence |
| --- | --- | --- | --- |
| 1. Engineering | Issue snapshot, scoped worktree, Codex implementation, independent verifier, draft receipt, two-task reservations | Bounded Claude review and supervised pilot | One protected-branch pilot with real review, verified commit, draft, and CI. Then exercise two disjoint worktrees. |
| 2. Infrastructure and resource optimization | Windows launcher, bounded processes, digest-indexed AST and FTS5 retrieval, scoped context, cooldowns and agent version policy | Offline Graphify import and derived output previews | Approve and evaluate Graphify and RTK. Measure CPU/RAM usage and add provider quotas where justified. |
| 3. Product strategy and management | Maintainer-owned eligibility, scope, and acceptance criteria | Pilot slice selection | Product intake and decision register with acceptance and evidence fields. Maintain human approval for consequential behavior. |
| 4. Research and scientific evaluation | Frozen methods and existing evaluation suites preserved | Science baseline and named traceability | Reproducible, licensed corpus plan and calibrated scientific evaluation access. Record methodology amendments and approvals separately. |
| 5. Quality assurance | Deterministic verification and CI status tracking, test inventory and regression guards | Executed release baselines and platform repeatability | Independent QA sign-off on per-module coverage, constrained test changes, and cross-platform fixture proofs. |
| 6. Independent cybersecurity | Isolation gate, credential checks, existing Bandit, CodeQL and advisory audit hooks | Private dependency triage and independent provider verdict coverage | Maintainer-approved dependency remediation, release secret scan, and separate security review acceptance. |
| 7. Release management | Human approval boundary, versioned repository checks | Release baseline evidence and SBOM design | Artifact signing and platform-specific SBOMs. Approval requires successful independent review, reviewable regression comparison, and existing CI. |
| 8. Executive control center | Local CLI reporting, time stamps, usage and outcomes | Read-only consolidated status design | Local, role-scoped dashboard that preserves raw evidence links and presents blocked work, costs and decisions without write authority. |
| 9. Portability and disaster recovery | Portable SQLite snapshot, isolated integrity-checked restore, Windows path policies | Manual promotion and remote reconciliation runbook | Exercise independently provisioned failover. Approve Linux or macOS sandboxing before live execution there. |

Sequence work by dependency. First close branch protection, regression
baseline, independent review, and dependency triage decisions. Next supervise
one pilot. Measure its resource use before optimizing tooling. Verify backup
and restoration before relying on the ledger for unattended work. Release and
executive controls follow their own approval gates.

[Readiness and decisions](READINESS.md) · [Infrastructure inventory](INFRASTRUCTURE.md) · [Resource and portability design](../docs/factory-resource-optimization/design.md) · [Pilot alternatives](PILOTS.md)

## Commissioned backlog

These are candidate work packages, not enrolled GitHub issues. After
commissioning, assign each package its own reviewed ticket, snapshot,
file reservation and budget. Only one or two disjoint tasks may run at a
time. Consequential product, research, security and release decisions
remain human approvals.

| Work package | Depends on | Scope and acceptance criteria |
| --- | --- | --- |
| Product intake and interactive decisions | Supervised pilot | Implement a local proposal and decision record for one product request. Preserve alternatives, explicit acceptance, decision owner and source links. A proposal alone cannot authorize work. |
| Research and backlog proposals | Product intake, data rights | Collect a bounded authorized research corpus and generate draft backlog candidates with evidence, uncertainty, testability and duplicate checks. Require reviewed eligibility before creating or scheduling tickets. |
| Graphify context evaluation | Scoped AST/FTS5 index | Compare offline Graphify export against FTS5 on signed code snapshots and a fixed task set. Measure relevance, incremental changes, token size and wall time. Keep source provenance and reject stale graphs. |
| RTK output parity | Evidence envelope, approved installation | Compare selected command previews against raw exit and retained verification/security evidence. Prove warnings and failed checks remain visible. Enable only an explicitly reviewed command allowlist. |
| Toolchain and dependency provisioning | Deployment approval | Add signed host/profile manifests and validated cached artifact records. Detect version drift and unapproved sources. Demonstrate a fresh approved offline build and rollback to the prior environment. |
| Token and resource controls | Model policy, pilot measurements | Gate admission on approved provider budgets, persist quota windows and measure peak resource use. Verify rate-limit recovery with no automatic billing fallback and no third concurrent task. |
| Independent cybersecurity lane | Dependency batch approval, isolation | Produce private advisory and defense evidence with reachability, extraction regression and independent review. Require human approval for changes to security policy or risk acceptance. |
| Blind black-box pre-release QA | Isolated artifact build, independent cybersecurity | Run a separately administered acceptance suite against the installed artifact using licensed fixtures with expected results hidden from builders. Record failures against the artifact digest and block sign-off for missing required behavior. |
| Scientific and benchmark governance | Data rights and frozen studies | Version benchmark provenance, fixture versions, exclusions and reproduction commands. Require independent review for any changed methodology or interpretation. |
| Release control | QA, cybersecurity, scientific and baseline approvals | Produce signed evidence/SBOM candidates for an exact artifact and require human authorization of release actions. Test failed-release recovery without publishing a live artifact. |
| Portability and recovery exercise | Encrypted backup, locked environment | Restore into a fresh Windows host and reconcile ledger/remote state without duplicate PRs. Prototype Linux/macOS adapters separately and require isolation evidence before use. |
| Factory control center | Durable events, decision records and backup | Present status, approvals, quotas, test and CI evidence with role-scoped reads and private redaction. UI actions cannot bypass the coordinator or the explicit live-operation approval. |
