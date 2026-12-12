# GitHub protection and publisher commissioning

GitHub reports a public, personally owned repository with auto-merge off.
The current CLI identity is an administrator and maintainer and is blocked
for publishing. The latest read shows classic protection on both main
and develop with zero GitHub approvals, all three strict GitHub Actions
checks, enforced administrator restrictions, no PR bypass allowances,
disabled force pushes and deletions, and required conversation resolution.
No protected-ref actor allowlist was returned. These settings are
consistent with solo_maintainer mode. The policy and publisher separation
still require explicit operational approval.

1. In **Settings → Branches**, add or edit an exact-name **classic branch
   protection rule** for each of main and develop. The current factory
   verifies classic controls. A ruleset-only setup needs separate verified
   support.
2. Enable **Require a pull request before merging** in either mode and
   leave PR bypass allowances empty. For approved team mode, require at
   least one approving human reviewer and dismiss stale approvals on new
   commits. For approved solo_maintainer mode, zero GitHub approvals are
   permitted. In that mode the protected publisher boundary must prevent
   the factory from merging, and a human still approves and performs the
   merge. The repository currently requires conversation resolution.
3. Enable strict status checks with **Require branches to be up to date
   before merging**. Select **Fast Gate (Python 3.11)**,
   **Fast Gate (Python 3.12)**, and **Integration (Python 3.11)**, all
   bound to **GitHub Actions** as expected source. If Integration is not
   listed yet, arrange a maintainer-owned validation PR after bootstrap
   publication approval. Keep the factory stopped while a required
   context is missing.
4. Enable **Do not allow bypassing the above settings**. Leave **Allow
   force pushes** and **Allow deletions** unchecked. Use reviewed PRs
   for urgent fixes. Keep repository **Allow auto-merge** off.

Classic protection is available for public repositories on GitHub Free.
The classic actor-push allowlist is documented for organization-owned
repositories on eligible plans. Do not assume it exists for this personal
repository. [GitHub branch protection eligibility](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)

Approve and provision a dedicated non-admin, non-maintainer publisher.
Prove both Git and GitHub CLI use that identity. It must have no settings
or secrets write access and no bypass authorization. If the publisher
cannot read the classic protection API, arrange a separately authorized
read-only identity or reviewed verifier integration. The current factory
fails closed on unreadable protections.

GitHub Contents write can authorize ordinary merges after required
reviews and checks are satisfied. A fine-grained token alone cannot
provide an absolute no-merge guarantee. Before live operation approve
and prove a server-side protected-ref actor restriction excluding the
factory, or a publisher broker with access limited to the permitted
task-branch push and draft creation operations. The local adapter blocks
admin and maintain roles, requires auto-merge off, and exposes no merge
operation. [GitHub merge token permissions](https://docs.github.com/en/rest/pulls/pulls#merge-a-pull-request)

~~~powershell
gh api repos/K2alyan/aksharaMD --jq '{permissions,allow_auto_merge}'
foreach ($branch in 'main','develop') {
    gh api "repos/K2alyan/aksharaMD/branches/$branch/protection" --jq '{review:.required_pull_request_reviews,checks:.required_status_checks,admins:.enforce_admins.enabled,force:.allow_force_pushes.enabled,delete:.allow_deletions.enabled}'
}
~~~

Verify all three checks use GitHub Actions app ID 15368. Use the approved
read identity to inspect rules. Do not test protected settings by
attempting a protected-ref write.
