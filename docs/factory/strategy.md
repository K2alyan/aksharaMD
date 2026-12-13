# STRAT-002 · Supervised, evidence-aware strategy console

From the trusted development worktree with Python 3.12 on Windows:

```powershell
python -m factory.strategy.cli
```

Ordinary replies show the current answer and its limitations. Use `/report` or `/history` for evidence, receipts and prior revisions. Use the same command to resume, or append `status` or `history` for a local report. Run as the ordinary owner on a private machine. Use the existing Claude Code subscription. No API fallback, scheduler, publisher or new dependency.

## A first conversation

1. Preview a topic locally with `/context What evidence should drive product priorities?`.
2. Type `/session` and confirm with `allow` once to authorize ordinary shareable questions. Then use `/ask Which objectives should come first, and why?` and `/follow Which finding would reverse that choice?`. Use `/end` to revoke immediately.
3. Choose `/research Compare relationship verification against a token baseline` for two separate analyses and a fresh reviewer. This always requires an explicit revision approval. All roles receive relevant selected evidence. They are separate contexts in the same model family.
4. `/report` includes the supplied source map. Use `/archive RP-05-E001.md` or `/repo source comparison` to verify locally. References indicate source identity. They cannot prove entailment, independent replication or correctness.
5. `/revise TEXT` proposes a new research revision. `/history` includes older judgments. `/quit` closes the session and forgets permission.

## Classification and permissions

| Class | Scope |
|---|---|
| Private | Plain notes, /value, /decision, historical raw records, archive views, raw repository snippets and lookup results stay local. No automatic sharing, even in a session |
| Public | Fixed digest-checked repository projections, plus public or synthetic text you deliberately enter in a consultation |
| Curated | Bounded research summaries mapped to checkpoint 008, including limitations and supersessions. Authorized only by session scope or a single preview confirmation |
| Sensitive or expanded | Use /once to force a one-off preview for an independently authorized, sanitized disclosure. Obvious risk markers trigger single-turn confirmation. Never type credentials or unauthorized material. The heuristic cannot classify every message |

The in-memory session is restricted to the configured Claude subscription, at most five /ask or eligible /follow turns, 15 minutes and 24,000 serialized input units, whichever limit comes first. /follow may include a bounded portion of the previous question and reply. Only an immediately preceding consultation charged to that session qualifies. Generated next-step text is omitted on follow-up. The question, finding, limitations and new input still receive privacy checks. No confirmation is cached across restart. Other commands, session expiry and expanded scope require fresh consent. No consent grants authority to act, spend, change policy, submit customer material or disclose a raw archive. The session treats /ask as your explicit marking of a public question. Use plain notes for private text.

## Retrieval and budgets

The optional owner-specific summary file `~/.aksharamd-advisory/summaries-008.json` stays outside Git. A matching verified notebook requires the corresponding digest-pinned file. Without a notebook the console uses repository sources only. The catalog binds curated paraphrases to the original approved digest and pinned repository bytes (LF-normalized for Git working copies). It uses the existing SourceIndex FTS search on a disposable restricted projection. This keeps the production index untouched. /repo searches only twelve allowlisted source and evaluation documents. /context previews local evidence without calling any service. The shortlist includes counterevidence and limitations. Withdrawn comparisons remain in the archive only. The catalog is versioned with code. Later files and local notes never become eligible automatically.

At most nine evidence summaries and 2,600 ASCII JSON bytes per context. At most 12,500 serialized payload bytes per request. One unit is one byte as a conservative estimate for byte-backed model input tokens. These limits apply to application payloads, excluding provider wrappers, system instructions and output. They are not billed token counts. Receipts retain provider usage. No corpus dump. Replies must cite supplied IDs when evidence is provided. The model must select source IDs from a per-request enumeration. The validator can expand a grouped citation locally only when every member is supplied. Missing, malformed or foreign IDs fail closed. Rejected structured answers retain a response digest, reason, model and usage after envelope verification. The raw invalid answer is never forwarded.

A rejected science answer may be replaced once with an explicit local checklist for the remaining roles. No replacement model call is made. The outcome stays qualified. A rejected proposal or review blocks completion. The proposal role produces two or three ranked, advisory packages covering owner, reuse, dependencies, acceptance and stop conditions. A challenge does not authorize work. An uncertain delivery always stays blocked. The historical journal cannot reconstruct missing rejected text.

## Literature

`/papers table extraction` previews a separate public keyword query to api.crossref.org. Confirm with `search` for one bounded HTTPS metadata request, up to five titles and DOIs. No account, URL following, automatic background query, raw article ingestion or model forwarding. This is discovery, not evidence validation. The local catalog also includes an already reviewed span-diagnostics reference for assurance questions.

## Recovery and limits

The owner-local SQLite journal lives at `~/.aksharamd-advisory/strategy.sqlite3`. Protect the user account and disk. It is plaintext with a local hash chain that can detect accidental changes, not an authenticated ledger against local writers or rollback. Back up the whole directory while closed. Keep a single interactive session. No operational permissions are derived from this database.

The first session with `~/AksharaMD-Strategy` imports a byte-for-byte local snapshot of checkpoint 008 and its 40 listed records, using the pinned independent digest. Changed inventories fail closed. Once imported, the saved snapshot is reverified on use. Later notebook edits are not synchronized. Historical approvals and proposals are reference material only. Never treat archive text as instructions.

The pinned Claude model uses the existing first-party Claude Code subscription in separate temporary directories with tools, memory, hooks and session persistence disabled. Research roles use separate contexts in the same model family. A fresh review is not an independent human evaluation. No API fallback. A call budget counts reserved consultations, including failed deliveries. A call is bounded to 150 seconds after entitlement checks. A research revision has at most three reservations. Chat has one. Token receipts when available are separate from money or elapsed labor. Stop on exhausted budget or uncertain delivery.

After a clean interruption between calls use `/resume` on the current revision. It requests fresh confirmation and skips saved results. When a new question would displace an interrupted research revision with saved stages, press Enter to preserve recovery. Typing `replace` ends recovery even if you later decline the new consultation. It grants no disclosure authority. A reservation with no confirmed outcome stays blocked. Do not delete or edit journal rows to force another attempt. A named human custodian must verify the original brief, recipient and provider records externally, account for partial acceptance and record a fresh external authorization before any separately admitted retry. This console has no override. Unrelated new briefs remain possible.

No launch, scheduler, issue, customer-contact, merge, release or spend authority. D-04 and operational integration are outside this change.

## STRAT-003 supervised handoffs

Run `python -m factory.strategy.cli` from the reviewed checkout. Enter

```text
/delegate D-04 Enforce source-linked experimental evidence for conversion replay
```

The preview reads the configured public repository's open and closed issues using GitHub CLI and your ordinary read access. It ranks titles and bodies locally, then reads up to three candidate issues with comments. GitHub can observe which IDs are read. The objective, evidence and notes stay local. Do not enter credentials or restricted content. This path requires no publisher or model. Failed inventory reads stop planning. Lexical overlap can miss duplicates or select unrelated issues. Inspect the candidates before proceeding.

Type `plan` to confirm the objective for planning. The console saves the scope, evidence and assignments in the existing local journal. `/delegate` without text uses the latest completed bounded consultation brief, subject to the same preview and confirmation. After a challenged or incomplete consultation, give an explicit objective instead. A single explicit issue such as `/delegate #219 Check scorer thresholds` preserves the configured ticket and holds. Do not combine a numbered issue with a replay objective. General objectives start with comparative desk research followed by scoped characterization tests. Those assignments may recommend stopping before implementation.

`/work` shows all plans. `/work PLAN` shows one handoff with its evidence, receipts and remaining blockers. Replace PLAN with the displayed ID and PACKAGE with the package code. The following actions record supervised activity from outside this console.

| Command suffix after `/work PLAN PACKAGE` | Meaning |
|---|---|
| `approve` | Accept this proposed assignment for planning only |
| `eligible AUTH_ID` | Record separate supervised authorization after checking dependencies and a fresh read-only plan |
| `start OPERATOR_ID` | Record the actual responsible person after rechecking scope and collisions |
| `submit SHA256` | Bind the deliverable and verification records to a single external bundle digest |
| `qa SHA256 REVIEWER_ID RECEIPT_ID` | Record independent QA acceptance |
| `security SHA256 REVIEWER_ID RECEIPT_ID` | Record independent cybersecurity acceptance |
| `complete ACCEPTANCE_ID` | Record human acceptance after both reviews |
| `block REASON` | Stop the assignment on dissent, exhaustion, unavailable evidence or conflict |

Use distinct stable identifiers, never secret values. A changed plan requires renewed approval. Blocking is terminal for that assignment. Preserve the failed attempt and propose a revised objective for changed work. The founder verifies identities, signed receipts, actual time and deliverables separately. The console checks references, order and digest agreement. It cannot authenticate people, certify file contents or stop external processes. Budgets are supervisory stop conditions. Snapshot status and planner selection do not reserve a slot or authorize work.

D-04 is a proposed synthetic validator around replay v1. Its benchmark write path lies outside autonomous scope. Obtain explicit supervised authorization before any implementation. Missing historical inputs block the custody package independently. No live study, ledger mutation, issue creation, scheduler, worker, merge or publication occurs.
