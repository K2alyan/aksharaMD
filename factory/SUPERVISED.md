# Supervised delivery

The Strategy console supports `/ops` for a local summary, `/ops PLAN` for
one handoff and `/work PLAN` for its requirements and receipt references.
From the repository root in the existing trusted environment, the reporting
command is:

```powershell
python -m factory.strategy.cli ops
```

Keep the report private. It includes objectives and review findings. It
excludes raw delivery packets and external authorization IDs.

## Operating boundary

The trusted supervisor uses `delegation.live_proposal(store, objective)`
and `operations.coordinate` from the existing advisory process. The supervisor
must independently check the live authorization against that exact plan,
operators, scope, budget and permitted disclosures. Use a unique authorization
reference per founder decision. A reference is an attestation only. The
console, a saved plan, a model and a stored approval cannot launch work.

Supply only the authorized package IDs and their fixed, supervised handlers,
including dependencies. The coordinator applies the existing handoff checks.
Each handler receives remaining seconds and must enforce that deadline
externally for its own work. It returns a `Delivery` with public or synthetic
material, actual check descriptions, pass status and optional operator
accounting. Do not load handler names or commands from a workspace or model.
No code-generation worker, scheduler or publisher is invoked by this API.

The supervisor supplies the following live functions on each invocation.

- `refresh(objective)` returns a fresh proposal from the same planner. Bind
  any additional public evidence to its digest before returning the proposal.
- `permit(code, sha)` checks the exact submitted packet against independently
  authorized material and checks, including on restart. Never authorize by
  copying the journal hash. Keep paths and material public or synthetic.
- `subscription_review` runs a fresh, tool-disabled Claude Code context for
  each discipline with the supplied packet, affected paths and fixed criteria.
  Other reviewer adapters are trusted code and must verify role identity,
  provenance, separation and subscription restrictions. Distinct sessions may
  share model weaknesses. AI approval is not a human review.
- `acceptance(code, sha)` verifies current work against the exact reviewed
  packet and returns a technical delivery receipt. Stop on mismatch.
  Completion conveys no merge, publication or release authority.

## Recovery and accounting

Resume with the same authorized bindings and handlers. The journal commits
a reservation before each owner, review and acceptance operation. A durable
result is reused. A reservation without a result needs reconciliation outside
the coordinator. Never clear the reservation or reissue uncertain work under
a different ID. A requested correction needs a reviewed revision with changed
evidence. Keep the original decision and findings. Use `/work PLAN CODE block
REASON` to stop further progress. Blocking cannot kill an in-flight process.

Per-plan elapsed time runs from scope recording to the last recorded event.
Stage durations exclude planning and inter-stage checks. Review cycles count
package submissions reaching review. Reservations are conservative counts,
not invoices. Token fields are reported subtotals, with cache counts kept
separate. The history totals include earlier advisory consultations. Operator
attestations and the zero spending limit do not establish provider billing.
Founder counts cover distinct declared authorizations plus reported extra
interventions. External approval prompts, supervision and time spent outside
the journal need separate reporting.
