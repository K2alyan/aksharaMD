# Factory identity model and human-only merge enforcement

**Commissioning qualification.** This file preserves draft identity
options. The verified permissions and current rules are in
[GitHub commissioning](GITHUB-COMMISSIONING.md). A Contents-read token
cannot push the factory task branch. GitHub's merge endpoint can use
Contents write after branch requirements are met. Treat the token-only
pilot recommendation below as unresolved until a separate publisher
boundary and its human-only merge path have been approved and proved.

**Current operating model: shared maintainer identity, pilot not yet launched.**

---

## Requirement

The factory must never merge its own pull requests.  Administrative
credentials must stay outside autonomous agent execution environments.

---

## Current state

The factory authenticates to GitHub through the `gh` CLI, which uses the
repository owner's personal access token stored in the system keyring.  This
token carries `repo` and `workflow` scope.

The `require_publisher_policy` check in `adapters.py` explicitly tests that
the authenticated identity reports `permissions.admin == False` and
`permissions.maintain == False`.  Because the repository owner has admin
permissions, this check **will fail** when the factory is launched with the
current credential.  That is an intentional gate: the factory cannot start
autonomous operation under an admin identity.

This is the primary blocking gap before the pilot can launch.

---

## Options evaluated

### Option A — Fine-grained personal access token (fine-grained PAT)

GitHub fine-grained PATs support per-repository scope and can be restricted to
specific permissions.  The required set for autonomous factory operations is:

| Permission | Level | Justification |
|---|---|---|
| Contents | Read | Clone, diff, source fingerprint |
| Issues | Read | Issue body, comments, eligibility labels |
| Pull requests | Write | Create draft PRs |
| Statuses / Checks | Read | Poll CI results |
| Metadata | Read | Implicit for all API access |

A fine-grained PAT with these permissions explicitly **cannot** merge pull
requests (merge requires Write on pull requests **and** satisfying branch
protection — both are absent at the permission level, and branch protection
independently enforces human-only merge even if the token had the permission).

**Limitations:**
- Fine-grained PATs expire (maximum 1 year).  Rotation requires a maintainer
  action.
- The token still belongs to the owner's GitHub account.  If the owner's
  account is compromised, the restricted token is also at risk.
- Fine-grained PAT creation requires the owner to visit GitHub settings; it
  cannot be automated without an existing privileged credential.

**Verdict:** Sufficient for the pilot.  Requires explicit maintainer action
to create and store the token outside the checkout before the pilot launches.

### Option B — GitHub App installation token

A GitHub App is a first-class GitHub identity with its own account namespace.
It can be installed on a single repository, restricted to exactly the
permissions above, and its tokens expire after 1 hour (automatically
refreshed from the App's private key).

App installation tokens explicitly appear in GitHub's audit log under the App
identity, not the owner's personal identity.  This provides stronger
separation of duties and clearer audit trails.

**Limitations:**
- Creating a GitHub App requires visiting GitHub developer settings.
- The App's private key must be stored securely outside the factory checkout.
- An installation token is generated at runtime from the private key, which
  requires a generation step in the factory's startup sequence.

**Verdict:** Stronger long-term identity model, but requires more setup.
Not required for the pilot; appropriate as a follow-up.

### Option C — Repository-scoped deploy key

Deploy keys authenticate as the repository rather than a user.  They can be
restricted to read-only.  They cannot create pull requests or read issues.

**Verdict:** Insufficient — cannot create draft PRs or read issue labels.
Ruled out.

### Option D — Dedicated GitHub account

Creating a separate GitHub account for the factory would provide the strongest
identity isolation.  The account would be a collaborator with write (not
admin) access.

**Limitations:**
- GitHub's Terms of Service permit only one free account per person.  A
  dedicated machine account for an open-source project is acceptable under
  the ToS but requires explicit approval.
- Collaborator seats on a private repository count against billing.
- Not required for the pilot.

**Verdict:** Requires explicit maintainer approval before creation.  Deferred.

---

## Human-only merge enforcement at the GitHub level

Branch protection with `enforce_admins: true` and no bypass allowances means
that **no identity** — including the repository owner — can merge a pull
request without satisfying all required checks.  Specifically:

- Status checks (`Fast Gate (Python 3.11)`, `Fast Gate (Python 3.12)`,
  `Integration (Python 3.11)`) must all pass.
- Branches must be up to date with the base branch.
- All conversations must be resolved.
- No force pushes are permitted.

The factory identity (whether a fine-grained PAT or App token) lacks the
`merge` permission on pull requests in Option A, and the branch protection
independently blocks any attempt even if the permission existed.  Merge must
be performed by a human using an administrative credential (the owner's
browser session or a privileged token held outside the factory runtime).

**Draft PR status is not sufficient** to prevent merging: a draft PR can be
converted to a ready-for-review PR by any collaborator.  The branch
protection rules above enforce the merge gate independently of PR draft
status.

---

## Limitations of the current shared-identity model

1. **`require_publisher_policy` will fail on first launch.**  The owner's
   credential reports `admin: true` on the repository.  The factory refuses
   to start under an admin identity.  A restricted token must be created and
   made available to the factory before the pilot.

2. **No audit separation.**  All factory API calls appear in the audit log
   under the owner's identity, indistinguishable from manual actions.

3. **Token scope is broader than needed.**  The `workflow` scope in the
   current credential can modify CI workflow files.  A fine-grained PAT
   scoped only to the permissions above removes this exposure.

4. **Token rotation is manual.**  Classic PATs do not expire automatically.
   Fine-grained PATs expire and require proactive rotation.

5. **Private key handling is unresolved.**  For Option B, the GitHub App
   private key must be stored outside the checkout in a separately approved
   secret store.  The factory's backup and restore procedures do not currently
   cover this key.

---

## Recommended next step (before pilot)

1. Create a fine-grained PAT scoped to this repository with the permissions
   listed in Option A.
2. Store it outside the checkout (e.g., in an OS keychain entry separate from
   the owner credential, or a secrets manager approved in the deployment
   profile).
3. Configure `gh` or the factory startup sequence to use this restricted token
   for autonomous operations.
4. Verify that `require_publisher_policy` passes with the restricted token
   before the first supervised run.

Do not create the token or change credentials without explicit maintainer
approval.
