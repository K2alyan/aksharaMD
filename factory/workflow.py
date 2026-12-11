"""One issue lifecycle, with independent review and a sealed verification gate."""

import threading
import time
from pathlib import Path

from .adapters import GitHub, Repository
from .app_credential import AppCredential
from .claude import ClaudeReviewer
from .codex import CodexBuilder
from .policy import Blocked, Config, Ticket, eligible, require
from .process import limit_subprocesses
from .publication import draft_body
from .recovery import poll_publications
from .resources import ProviderLimited, toolchain
from .shutdown import ShutdownEvent, StopRequested, stopping
from .state import RUNNING, Ledger
from .verification import Verification


class Agents:
    def __init__(self, codex: str, claude: str, safe_cwd: Path):
        self.builder = CodexBuilder(codex, safe_cwd)
        self.reviewer = ClaudeReviewer(claude, safe_cwd)

    def build(self, path: Path, ticket: Ticket, findings: list[dict], timeout: int) -> dict:
        return self.builder.build(path, ticket, findings, timeout)

    def review(self, ticket: Ticket, patch: str, timeout: int) -> dict:
        return self.reviewer.review(ticket, patch, timeout)


class Workflow:
    def __init__(
        self,
        config: Config,
        ledger: Ledger,
        github: GitHub,
        repo: Repository,
        agents: Agents,
        verification: Verification,
        cancelled: threading.Event,
        credential: AppCredential | None = None,
    ):
        self.config, self.ledger, self.github = config, ledger, github
        self.repo, self.agents, self.verification = repo, agents, verification
        self.cancelled = cancelled
        self.credential = credential

    def run(self, ticket: Ticket, path: Path) -> None:
        expiry = self.cancelled.deadline if isinstance(self.cancelled, ShutdownEvent) else None
        with limit_subprocesses(expiry):
            self._run(ticket, path)

    def _run(self, ticket: Ticket, path: Path) -> None:
        issue = ticket.number
        require(
            self.config.tickets.get(issue) == ticket and bool(ticket.criteria),
            "Task requires matching maintainer-approved acceptance criteria",
        )
        self.ledger.begin_preparation(ticket, path)
        deadline = time.monotonic() + self.config.timeout_seconds

        def remaining() -> int:
            if stopping(self.cancelled, self.ledger.stop_file):
                raise StopRequested("Operator stopped factory")
            remaining_time = deadline - time.monotonic()
            if isinstance(self.cancelled, ShutdownEvent):
                remaining_time = self.cancelled.limit_seconds(remaining_time)
            require(remaining_time >= 1, "Task exceeded its execution deadline")
            return int(remaining_time)

        def check_admission() -> None:
            remaining()
            reason = eligible(ticket, *self.github.candidate(ticket))
            require(reason is None, reason or "")
            remaining()
            require(self.github.existing(ticket.branch) is None, "A PR already exists for this task")
            remaining()
            conflict = self.github.open_work_conflict(ticket)
            require(conflict is None, conflict or "")
            remaining()

        try:
            check_admission()
            self.ledger.event(
                issue,
                "acceptance",
                {
                    "snapshot": ticket.snapshot,
                    "criteria": ticket.criteria,
                    "paths": ticket.paths,
                    "tests": ticket.tests,
                },
            )
            remaining()
            base, baseline = self.repo.prepare(ticket, path)
            self.ledger.event(issue, "worktree", {"branch": ticket.branch, "base": base})
            findings: list[dict[str, str]] = []
            reviews: list[dict] = []
            reviewed: tuple[str, str] | None = None
            for cycle in range(self.config.correction_cycles + 1):
                remaining()
                if reviewed is None:
                    self.repo.validate_checkout(path, ticket, base, baseline)
                else:
                    require(
                        self.repo.patch(path, ticket, base, baseline) == reviewed,
                        "Reviewed files changed before the correction attempt",
                    )
                remaining()
                self.ledger.transition(issue, "building", corrections=cycle)
                models = toolchain()["routing"]
                self.ledger.event(issue, "builder", {
                    "attempt": cycle + 1, "model": {"requested": models["codex-model"], "resolved": None},
                })
                receipt = self.agents.build(path, ticket, findings, remaining())
                model = receipt.get("model")
                usage = {key: value for key, value in receipt.items() if key != "model"}
                self.ledger.event(issue, "builder", {"attempt": cycle + 1, "usage": usage, "model": model})
                remaining()
                patch, tree = self.repo.patch(path, ticket, base, baseline)
                remaining()
                self.ledger.capture_diff(issue, patch, tree)
                captured = self.ledger.implementation_diff(issue, cycle + 1)
                if captured is None or captured != patch.encode("utf-8"):
                    raise Blocked("Captured diff differs from the implementation patch")
                review_context = {"attempt": cycle + 1, "tree": tree}
                self.ledger.event(issue, "reviewer", {
                    **review_context, "model": {"requested": models["claude-model"], "resolved": None},
                })
                review = self.agents.review(ticket, captured.decode("utf-8"), remaining())
                reviews.append(review)
                self.ledger.event(issue, "reviewer", {**review, **review_context})
                remaining()
                if review["verdict"] == "approve":
                    break
                require(review["verdict"] == "changes_requested", "Independent review blocked the task")
                findings = review["findings"]
                reviewed = patch, tree
            else:
                raise Blocked("Independent review correction limit reached")
            require(
                self.repo.patch(path, ticket, base, baseline) == (patch, tree),
                "Reviewed files changed before verification",
            )
            self.ledger.transition(issue, "verifying")
            self.ledger.event(issue, "verification_revision", {"tree": tree, "base": base})
            checks = self.verification.run(ticket, path, remaining)
            remaining()
            require(
                self.repo.patch(path, ticket, base, baseline) == (patch, tree),
                "Reviewed files changed during verification",
            )
            check_admission()
            self.github.require_publisher_policy()
            self.github.require_protected_branches(self.config.governance_mode)
            body = draft_body(ticket, tree, self.repo.changes(path, ticket, base, tree), reviews, checks)
            remaining()
            head = self.repo.seal(path, ticket, base, tree)
            self.ledger.transition(issue, "publishing", head=head, pr_open=1)
            remaining()
            require(self.credential is not None, "GitHub App credential is required for publication")
            assert self.credential is not None
            self.repo.push(ticket, head, self.credential)
            remaining()
            # GitHub does not offer an atomic path-reservation and draft
            # operation. Keep the reservation if a conflict appeared during push.
            conflict = self.github.open_work_conflict(ticket)
            require(conflict is None, conflict or "")
            remaining()
            pr = self.github.draft(ticket, head, body)
            require(pr["draft"] is True, "GitHub did not return a draft PR")
            self.ledger.transition(
                issue, "ci_pending", pr_url=pr["html_url"], pr_number=pr["number"], ci_status="pending"
            )
        except StopRequested as exc:
            self.ledger.interrupt(issue, str(exc))
        except KeyboardInterrupt:
            self.ledger.interrupt(issue, "Operator interrupted factory")
            raise
        except ProviderLimited as exc:
            self.ledger.provider_cooldown(issue, exc.provider, toolchain()["routing"]["cooldown-seconds"])
            self.ledger.transition(issue, "blocked", failure=str(exc))
        except (Blocked, OSError, ValueError, KeyError, TypeError, UnicodeError) as exc:
            status = next(row["status"] for row in self.ledger.list() if row["issue"] == issue)
            if status in RUNNING:
                reason = str(exc) if isinstance(exc, Blocked) else f"Unexpected {type(exc).__name__}"
                # A stopped network request may have created the draft before returning a response.
                stopped = "interrupted" if status == "publishing" else "blocked"
                self.ledger.transition(issue, stopped, failure=reason)

    def poll_ci(self, issue: int | None = None) -> None:
        poll_publications(self.ledger, self.github, issue)
