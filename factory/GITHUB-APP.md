# Provision the AksharaMD Factory GitHub App

Perform these steps after independent publisher approval, in a trusted maintainer session.

1. In GitHub account **Settings → Developer settings → GitHub Apps**, choose **New GitHub App**. Name it **AksharaMD Factory** and set the homepage to `https://github.com/K2alyan/aksharaMD`. Disable the webhook, omit user authorization and event subscriptions, and select **Only on this account**. Grant the repository permissions below. Leave all others at **No access**. [Register a GitHub App](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/registering-a-github-app).
2. Choose **Install App → Only select repositories → aksharaMD**. Confirm this is the sole selected repository. Record **App ID** from App settings and the numeric **installation ID** from the installation settings URL.
3. Prepare the Windows directory below before generating the key. Save the generated PEM directly as `publisher.pem` in that directory. Verify it inherits the restricted ACL. Keep it outside the checkout, agent sessions, logs and evidence backups. The factory renews installation tokens automatically. Rotate the App key through the trusted maintainer session. [Manage App private keys](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/managing-private-keys-for-github-apps).

| Repository permission | Access |
| --- | --- |
| Administration | Read |
| Checks | Read |
| Contents | Read and write |
| Issues | Read |
| Metadata | Read, automatically granted |
| Pull requests | Read and write |

~~~powershell
$publisher = Join-Path $env:LOCALAPPDATA 'AksharaMD/factory-publisher'
New-Item -ItemType Directory -Path $publisher -ErrorAction Stop | Out-Null
$owner = [Security.Principal.WindowsIdentity]::GetCurrent().User
$system = [Security.Principal.SecurityIdentifier]::new('S-1-5-18')
$acl = [Security.AccessControl.DirectorySecurity]::new()
$acl.SetOwner($owner)
$acl.SetAccessRuleProtection($true, $false)
foreach ($principal in @($owner, $system)) {
    $rule = [Security.AccessControl.FileSystemAccessRule]::new(
        $principal, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
    $acl.AddAccessRule($rule)
}
Set-Acl -LiteralPath $publisher -AclObject $acl -ErrorAction Stop
~~~

For an existing directory, verify the owner, protected DACL, and file ACLs before reuse. In the tracked `factory/config.toml`, add only the non-secret integer IDs to the existing `[factory]` table. Keep machine-specific paths out of version control by supplying the key file location through the environment variable instead.

~~~toml
# factory/config.toml — safe to commit
app_id = 12345
app_installation_id = 67890
~~~

Set `AKSHARA_FACTORY_KEY_FILE` in the trusted session before running the factory. The factory reads the variable when `app_key_file` is absent from the config file.

~~~powershell
$env:AKSHARA_FACTORY_KEY_FILE = Join-Path $publisher 'publisher.pem'
~~~

Alternatively, add `app_key_file` directly to a local deployment copy of `factory/config.toml` that is never committed:

~~~toml
app_key_file = 'C:/Users/<account>/AppData/Local/AksharaMD/factory-publisher/publisher.pem'
~~~

## Require a human for protected branch updates

In **Repository Settings → Rules → Rulesets**, create a **branch** ruleset with **Active** enforcement. Include only the branch patterns `main` and `develop` with zero exclusions. Enable **Restrict creations**, **Restrict updates** and **Restrict deletions**. Use **Repository admin** as the sole bypass actor, with **For pull requests only**. Keep automation and the App off the bypass list. Preserve both classic branch protections, including the three strict GitHub Actions checks, administrator enforcement, required PRs, zero approving reviews, stale-review dismissal, conversation resolution, blocked force pushes and blocked deletion. Keep repository auto-merge disabled. [GitHub branch rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/creating-rulesets-for-a-repository).

The factory verifies the live ruleset against a maintainer-held receipt. It requires exactly three rule types (`creation`, `update`, `deletion`) with no parameters, targeting only `refs/heads/main` and `refs/heads/develop`, and a single bypass actor of type `RepositoryRole` / role ID 5 (Repository admin) / mode `pull_request`. Any deviation blocks the factory.

In the maintainer session, export the full active ruleset including bypass actors. Read the ID from the ruleset settings URL. Independently reverify any intentional ruleset change before refreshing the receipt.

~~~powershell
$rulesetId = [int](Read-Host 'Active protected branch ruleset ID')
$receipt = gh api --hostname github.com -H 'X-GitHub-Api-Version: 2026-03-10' "repos/K2alyan/aksharaMD/rulesets/$rulesetId"
if ($LASTEXITCODE -ne 0) { throw 'Could not read the complete branch ruleset' }
$receipt | Set-Content -Encoding utf8NoBOM -LiteralPath (Join-Path $publisher 'ruleset.json')
& $factoryPython -m factory publisher-check
~~~

The preflight verifies the App ID, installation ID, suspension status, and exact permission set before requesting a short-lived installation token. It verifies the returned grants and confirms single-repository access with `GET /installation/repositories`. The verified `Contents: write` grant establishes writer access even if repository role metadata omits `push` or reports it as false. `Administration: read` permits reading branch protection. Reported admin or maintain roles, malformed role metadata, and any response without explicit `allow_auto_merge: false` block preflight. [GitHub installation access tokens](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app), [Branch protection API](https://docs.github.com/en/rest/branches/branch-protection#get-branch-protection).

Preflight also validates the maintainer receipt against the live ruleset and checks classic branch protection. The App can receive a ruleset response with the bypass list omitted. The full maintainer receipt supplies it. GitHub's enforcement trial is a separate gate. [GitHub ruleset API](https://docs.github.com/en/rest/repos/rules).

## Record the disposable-repository authorization trial

Use the [authorization trial runbook](AUTHORIZATION-TRIAL.md) for the fixture,
exact controls, and receipt requirements.

Use a separately authorized disposable repository and a separate test App installation with identical grants and rules. Keep the production App exclusive to AksharaMD. Use a trusted, operator-controlled test harness pinned to the disposable repository.

- Confirm App-authenticated task branch creation and draft PR creation against `develop`. Verify the author and commit on GitHub and observe the required Actions checks.
- Use an otherwise mergeable ready PR with green checks and resolved conversations. Confirm GitHub denies App-authenticated direct ref creation, update, deletion and PR merge for both protected branches. Confirm a human administrator can merge after the classic gates pass and that repository auto-merge remains disabled.
- Confirm App permissions cannot edit policy. Repeat authorized publishing after automatic token renewal. Preserve sanitized actor, ref, commit and operation results in the private vault.
