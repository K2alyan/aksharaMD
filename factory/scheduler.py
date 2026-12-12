"""Bounded dispatch and shutdown for the foreground factory coordinator."""

import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from pathlib import Path

from .adapters import GitHub
from .planner import ranked_candidates
from .policy import Blocked, Config
from .shutdown import STOP_POLL_SECONDS, stopping
from .state import Ledger
from .workflow import Workflow


class Scheduler:
    def __init__(
        self,
        config: Config,
        ledger: Ledger,
        github: GitHub,
        workflow: Workflow,
        worktrees: Path,
        cancelled: threading.Event,
    ):
        self.config, self.ledger, self.github = config, ledger, github
        self.workflow, self.worktrees, self.cancelled = workflow, worktrees, cancelled

    def stopping(self) -> bool:
        return stopping(self.cancelled, self.ledger.stop_file)

    def run(self) -> None:
        active: dict[Future[None], int] = {}
        next_dispatch = next_ci = time.monotonic()
        try:
            with ThreadPoolExecutor(max_workers=self.config.parallel, thread_name_prefix="factory") as pool:
                try:
                    while not self.stopping():
                        if self._reap(active):
                            next_dispatch = time.monotonic()
                        if time.monotonic() >= next_ci:
                            self.workflow.poll_ci()
                            next_ci = time.monotonic() + self.config.poll_seconds
                        if (
                            not self.stopping()
                            and len(active) < self.config.parallel
                            and time.monotonic() >= next_dispatch
                        ):
                            self._dispatch(pool, active)
                            next_dispatch = time.monotonic() + self.config.poll_seconds
                        if self.stopping():
                            break
                        wake = next_ci if len(active) == self.config.parallel else min(next_ci, next_dispatch)
                        delay = max(0, min(STOP_POLL_SECONDS, wake - time.monotonic()))
                        if active:
                            wait(active, timeout=delay, return_when=FIRST_COMPLETED)
                        else:
                            self.cancelled.wait(delay)
                finally:
                    self.cancelled.set()
        finally:
            self._reap(active)

    def _dispatch(self, pool: ThreadPoolExecutor, active: dict[Future[None], int]) -> None:
        candidates = ranked_candidates(self.config, self.github, self.ledger)
        while len(active) < self.config.parallel and not self.stopping():
            item = next(candidates, None)
            if item is None or self.stopping():
                return
            if not item["selected"]:
                continue
            ticket = self.config.tickets[item["issue"]]
            path = self.worktrees / str(ticket.number)
            if not self.ledger.claim(ticket, path, self.config.parallel):
                continue
            if self.stopping():
                self.ledger.interrupt(ticket.number, "Operator stopped factory before worker submission")
                return
            try:
                future = pool.submit(self.workflow.run, ticket, path)
            except RuntimeError as exc:
                self.ledger.interrupt(ticket.number, "Factory worker could not be started")
                raise Blocked("Factory worker could not be started") from exc
            active[future] = ticket.number

    def _reap(self, active: dict[Future[None], int]) -> bool:
        finished = [future for future in active if future.done()]
        for future in finished:
            issue = active.pop(future)
            try:
                future.result()
            except Exception as exc:
                reason = f"Factory worker exited with {type(exc).__name__}"
            else:
                reason = "Factory worker returned without recording a task outcome"
            self.ledger.interrupt(issue, reason)
        return bool(finished)
