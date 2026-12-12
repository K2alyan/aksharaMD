# Subscription model policy

[toolchain.toml](toolchain.toml) is the version-controlled allowlist.
Codex uses gpt-6.2-sol at low reasoning effort. Independent review uses
Claude Code with claude-sonnet-4-6 at medium reasoning effort. These are
explicit provider version identifiers, selected through the existing
authenticated subscriptions. No aliases or CLI default-model routes are
approved. A provider may revise a backend without changing its public ID.

The authenticated Codex catalog listed eight model IDs. The factory
verified only its approved ID with a successful explicit inference.
The older gpt-5.4 request was rejected for this account. The Claude
Team subscription canary selected and reported claude-sonnet-4-6.
The synthetic prompts contained no repository context. Claude's initial
alias discovery exposed an ancillary Haiku call. The pinned canary with
nonessential calls disabled reported only the approved reviewer ID.

Run **python -m factory models** for bounded, no-tool availability checks.
The startup path repeats these checks after its host and publication
preconditions. Claude reports and verifies its actual model in every
completed review. The current Codex JSON stream may omit model identity,
so the ledger records the explicit request and an unknown resolved ID
unless the CLI reports one. A reported mismatch fails closed. Failed
provider calls stop their task without trying another model. Provider
rate limits retain the existing persisted cooldown.

Model changes require a stopped coordinator, a proposed allowlist update,
real subscription entitlement probes, recorded cost and reasoning policy,
the normal verification suite and independent review before approval.
If an ID is unavailable or retired, keep operation stopped until the
replacement is approved. Keep account credits off unless explicitly
authorized. The factory filters environment credentials, forces the
subscription login methods and never chooses an API billing fallback.
Individual subscription credit settings still need maintainer confirmation.
