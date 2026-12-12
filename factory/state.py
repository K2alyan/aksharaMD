"""Durable local ledger and single-coordinator ownership."""

import builtins
import hashlib
import json
import os
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from .policy import REPOSITORY, Blocked, Ticket, require, review_diff_bytes
from .process import sha
from .reporting import redact_text, safe_details

RUNNING = ("claimed", "preparing", "building", "reviewing", "verifying", "publishing")
TRANSITIONS = {
    "claimed": {"preparing", "building", "blocked", "interrupted"},
    "preparing": {"building", "blocked", "interrupted"},
    "building": {"reviewing", "blocked", "interrupted"},
    "reviewing": {"building", "verifying", "blocked", "interrupted"},
    "verifying": {"publishing", "blocked", "interrupted"},
    "publishing": {"ci_pending", "blocked", "interrupted"},
    "interrupted": {"ci_pending"},
    "ci_pending": {"ci_passed", "ci_failed", "ci_cancelled"},
}
TRANSITION_FIELDS = {
    "building": {"corrections"},
    "publishing": {"head", "pr_open"},
    "ci_pending": {"pr_url", "pr_number", "ci_status", "failure"},
    "ci_passed": {"ci_status"},
    "ci_failed": {"ci_status", "failure"},
    "ci_cancelled": {"ci_status"},
    "blocked": {"failure"},
    "interrupted": {"failure"},
}
SCHEMA_VERSION = 4
SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS tasks (
    issue INTEGER PRIMARY KEY, priority INTEGER NOT NULL, status TEXT NOT NULL,
    branch TEXT NOT NULL UNIQUE, worktree TEXT NOT NULL, paths TEXT NOT NULL,
    started TEXT NOT NULL, ended TEXT, corrections INTEGER NOT NULL DEFAULT 0,
    head TEXT, pr_url TEXT, pr_number INTEGER, pr_open INTEGER NOT NULL DEFAULT 0,
    ci_status TEXT, failure TEXT
)
""",
    """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, issue INTEGER NOT NULL REFERENCES tasks(issue),
    time TEXT NOT NULL, stage TEXT NOT NULL, details TEXT NOT NULL
)
""",
    "CREATE INDEX IF NOT EXISTS events_by_issue ON events(issue, id)",
    """
CREATE TABLE IF NOT EXISTS implementation_diffs (
    issue INTEGER NOT NULL REFERENCES tasks(issue), attempt INTEGER NOT NULL CHECK(attempt BETWEEN 1 AND 3),
    tree TEXT NOT NULL, digest TEXT NOT NULL, patch BLOB NOT NULL,
    PRIMARY KEY(issue, attempt)
)
""",
    "CREATE TABLE IF NOT EXISTS provider_cooldowns (provider TEXT PRIMARY KEY, until_epoch INTEGER NOT NULL)",
    "CREATE TABLE IF NOT EXISTS knowledge (key TEXT PRIMARY KEY, source TEXT NOT NULL, note TEXT NOT NULL)",
    """
CREATE TABLE IF NOT EXISTS evidence (
    name TEXT PRIMARY KEY, added TEXT NOT NULL, sha256 TEXT NOT NULL, content BLOB NOT NULL
)
""",
)


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Ledger:
    def __init__(self, directory: Path):
        self.directory = directory
        self.file = directory / "factory.sqlite3"

    @contextmanager
    def connect(self, *, readonly: bool = False):
        location = self.file.resolve().as_uri() + "?mode=ro" if readonly else str(self.file)
        try:
            with closing(sqlite3.connect(location, uri=readonly, timeout=15)) as db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA foreign_keys = ON")
                version = db.execute("PRAGMA user_version").fetchone()[0]
                require(0 <= version <= SCHEMA_VERSION, "Unsupported factory ledger schema version")
                with db:
                    yield db
        except sqlite3.Error as exc:
            raise Blocked("Factory ledger operation failed") from exc

    @contextmanager
    def coordinator(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        with (self.directory / "coordinator.lock").open("a+b") as lock:
            lock.seek(0)
            if os.name == "nt":
                import msvcrt

                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError as exc:
                    raise Blocked("A factory coordinator is already active") from exc
            else:
                import fcntl

                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError as exc:
                    raise Blocked("A factory coordinator is already active") from exc
            with self.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                for statement in SCHEMA:
                    db.execute(statement)
                db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            yield

    def list(self) -> list[dict]:
        if not self.file.exists():
            return []
        with self.connect(readonly=True) as db:
            return [self._task(row) for row in db.execute("SELECT * FROM tasks ORDER BY issue")]

    @staticmethod
    def _task(row: sqlite3.Row) -> dict:
        task = dict(row)
        if isinstance(task["failure"], str):
            task["failure"] = redact_text(task["failure"])
        return task

    @staticmethod
    def _event(row: sqlite3.Row) -> dict:
        return {
            **row,
            "stage": redact_text(row["stage"]),
            "details": safe_details(json.loads(row["details"])),
        }

    def detail(self, issue: int) -> dict | None:
        if not self.file.exists():
            return None
        with self.connect(readonly=True) as db:
            db.execute("BEGIN")
            task = db.execute("SELECT * FROM tasks WHERE issue = ?", (issue,)).fetchone()
            if task is None:
                return None
            events = db.execute(
                "SELECT id, time, stage, details FROM events WHERE issue = ? ORDER BY id", (issue,)
            )
            return {
                "task": self._task(task),
                "events": [self._event(row) for row in events],
            }

    def events(self, issue: int | None = None, *, after: int = 0, limit: int = 100) -> builtins.list[dict]:
        require(
            type(after) is int and 0 <= after <= 2**63 - 1, "Event cursor must be a valid non-negative ID"
        )
        require(type(limit) is int and 1 <= limit <= 1000, "Event limit must be between 1 and 1000")
        if not self.file.exists():
            return []
        with self.connect(readonly=True) as db:
            if issue is None:
                rows = db.execute("SELECT * FROM events WHERE id > ? ORDER BY id LIMIT ?", (after, limit))
            else:
                rows = db.execute(
                    "SELECT * FROM events WHERE issue = ? AND id > ? ORDER BY id LIMIT ?",
                    (issue, after, limit),
                )
            return [self._event(row) for row in rows]

    def report_records(self, issue: int | None = None) -> tuple[builtins.list[dict], builtins.list[dict]]:
        if not self.file.exists():
            return [], []
        with self.connect(readonly=True) as db:
            db.execute("BEGIN")
            tasks = db.execute(
                "SELECT * FROM tasks WHERE (? IS NULL OR issue = ?) ORDER BY issue", (issue, issue)
            )
            events = db.execute(
                "SELECT events.* FROM events JOIN tasks USING (issue) WHERE (? IS NULL OR issue = ?) "
                "AND stage IN ('builder', 'reviewer', 'verification', 'ci') ORDER BY id",
                (issue, issue),
            )
            return [self._task(row) for row in tasks], [self._event(row) for row in events]

    def claim(self, ticket: Ticket, worktree: Path, parallel: int) -> bool:
        require(type(parallel) is int and 1 <= parallel <= 2, "Invalid factory worker limit")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM provider_cooldowns WHERE until_epoch > ?", (int(time.time()),)).fetchone():
                return False
            rows = db.execute("SELECT issue, status, paths, pr_open FROM tasks").fetchall()
            if any(row["issue"] == ticket.number for row in rows):
                return False
            active = [row for row in rows if row["status"] in RUNNING]
            owned = {
                path.casefold()
                for row in rows
                if row["status"] in RUNNING or row["pr_open"]
                for path in json.loads(row["paths"])
            }
            if len(active) >= parallel or owned.intersection(path.casefold() for path in ticket.paths):
                return False
            db.execute(
                "INSERT INTO tasks (issue, priority, status, branch, worktree, paths, started) VALUES "
                "(?, ?, 'claimed', ?, ?, ?, ?)",
                (
                    ticket.number,
                    ticket.priority,
                    ticket.branch,
                    str(worktree),
                    json.dumps(ticket.paths),
                    now(),
                ),
            )
            self._record(db, ticket.number, "transition", {"from": None, "to": "claimed"})
            return True

    def transition(self, issue: int, status: str, **values) -> None:
        require(values.keys() <= TRANSITION_FIELDS.get(status, set()), "Invalid ledger fields for task stage")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM tasks WHERE issue = ?", (issue,)).fetchone()
            if row is None or status not in TRANSITIONS.get(row["status"], set()):
                raise Blocked("Invalid task transition")
            self._transition(db, row, status, values)

    def begin_preparation(self, ticket: Ticket, worktree: Path) -> None:
        """Admit exactly one worker for the reserved issue, path, and scope."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM tasks WHERE issue = ?", (ticket.number,)).fetchone()
            if (
                row is None
                or row["status"] != "claimed"
                or row["branch"] != ticket.branch
                or Path(row["worktree"]) != worktree
                or json.loads(row["paths"]) != list(ticket.paths)
            ):
                raise Blocked("Task worker requires a matching unstarted claim")
            self._transition(db, row, "preparing", {})

    def capture_diff(self, issue: int, patch: str, tree: str) -> None:
        """Persist the exact review input and enter review in one transaction."""
        data = review_diff_bytes(patch)
        tree = sha(tree)
        digest = hashlib.sha256(data).hexdigest()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM tasks WHERE issue = ?", (issue,)).fetchone()
            if row is None or row["status"] != "building":
                raise Blocked("Diff capture requires an active implementation attempt")
            attempt = row["corrections"] + 1
            db.execute(
                "INSERT INTO implementation_diffs(issue, attempt, tree, digest, patch) VALUES (?, ?, ?, ?, ?)",
                (issue, attempt, tree, digest, data),
            )
            self._record(
                db,
                issue,
                "diff_captured",
                {"attempt": attempt, "tree": tree, "sha256": digest, "bytes": len(data)},
            )
            self._transition(db, row, "reviewing", {})

    def implementation_diff(self, issue: int, attempt: int) -> bytes | None:
        """Read one captured patch explicitly, outside the event and report interfaces."""
        require(type(attempt) is int and 1 <= attempt <= 3, "Invalid implementation attempt")
        if not self.file.exists():
            return None
        with self.connect(readonly=True) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] < 2:
                return None
            row = db.execute(
                "SELECT digest, patch FROM implementation_diffs WHERE issue = ? AND attempt = ?",
                (issue, attempt),
            ).fetchone()
        if row is None:
            return None
        data = row["patch"]
        require(hashlib.sha256(data).hexdigest() == row["digest"], "Captured diff checksum mismatch")
        return review_diff_bytes(data.decode("utf-8"))

    def _transition(self, db: sqlite3.Connection, row: sqlite3.Row, status: str, values: dict) -> None:
        updated = dict(row)
        updated.update(values, status=status)
        if isinstance(updated["failure"], str):
            updated["failure"] = redact_text(updated["failure"])
        corrections = updated["corrections"]
        require(
            type(corrections) is int and row["corrections"] <= corrections <= 2, "Invalid correction count"
        )
        if status in {"publishing", "ci_pending"}:
            head = updated["head"]
            require(
                isinstance(head, str)
                and bool(re.fullmatch(r"[0-9a-f]{40}", head))
                and updated["pr_open"] == 1,
                "Missing publication commit or reservation",
            )
        if status == "ci_pending":
            number = updated["pr_number"]
            require(
                type(number) is int
                and number > 0
                and updated["ci_status"] == "pending"
                and updated["pr_url"] == f"https://github.com/{REPOSITORY}/pull/{number}",
                "Invalid draft PR receipt",
            )
        updated["ended"] = None if status in RUNNING or status == "ci_pending" else now()
        db.execute(
            "UPDATE tasks SET status = :status, ended = :ended, corrections = :corrections, "
            "head = :head, pr_url = :pr_url, pr_number = :pr_number, pr_open = :pr_open, "
            "ci_status = :ci_status, failure = :failure WHERE issue = :issue",
            updated,
        )
        details = {"from": row["status"], "to": status}
        if values.get("failure"):
            details["failure"] = values["failure"]
        self._record(db, row["issue"], "transition", details)

    @staticmethod
    def _record(db: sqlite3.Connection, issue: int, stage: str, details: dict) -> None:
        db.execute(
            "INSERT INTO events (issue, time, stage, details) VALUES (?, ?, ?, ?)",
            (issue, now(), redact_text(stage), json.dumps(safe_details(details))),
        )

    def event(self, issue: int, stage: str, details: dict) -> None:
        with self.connect() as db:
            self._record(db, issue, stage, details)

    def provider_cooldown(self, issue: int, provider: str, seconds: int) -> None:
        require(provider in {"Codex", "Claude"} and 1 <= seconds <= 3600, "Invalid provider cooldown")
        until = int(time.time()) + seconds
        with self.connect() as db:
            db.execute(
                "INSERT INTO provider_cooldowns VALUES (?, ?) ON CONFLICT(provider) DO UPDATE "
                "SET until_epoch = MAX(until_epoch, excluded.until_epoch)",
                (provider, until),
            )
            self._record(db, issue, "provider_cooldown", {"provider": provider, "until_epoch": until})

    def record_ci(self, issue: int, status: str, checks: dict) -> None:
        require(status in {"pending", "unavailable", "passed", "failed", "cancelled"}, "Invalid CI status")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM tasks WHERE issue = ?", (issue,)).fetchone()
            if row is None or row["status"] != "ci_pending":
                raise Blocked("CI update requires a pending task")
            previous = db.execute(
                "SELECT details FROM events WHERE issue = ? AND stage = 'ci' ORDER BY id DESC LIMIT 1",
                (issue,),
            ).fetchone()
            if row["ci_status"] != status or previous is None or json.loads(previous[0]) != checks:
                self._record(db, issue, "ci", checks)
            if status in {"pending", "unavailable"}:
                db.execute("UPDATE tasks SET ci_status = ? WHERE issue = ?", (status, issue))
            else:
                self._transition(db, row, f"ci_{status}", {"ci_status": status})

    def close_pr(self, issue: int) -> None:
        with self.connect() as db:
            updated = db.execute(
                "UPDATE tasks SET pr_open = 0 WHERE issue = ? AND pr_number IS NOT NULL AND pr_open = 1",
                (issue,),
            )
            if updated.rowcount:
                self._record(db, issue, "pr_closed", {})

    def release_unpublished(self, issue: int, head: str) -> None:
        with self.connect() as db:
            updated = db.execute(
                "UPDATE tasks SET pr_open = 0 WHERE issue = ? AND head = ? "
                "AND status = 'interrupted' AND pr_number IS NULL AND pr_open = 1",
                (issue, head),
            )
            require(updated.rowcount == 1, "Publication reservation changed during reconciliation")
            self._record(db, issue, "unpublished_reservation_released", {"head": head})

    def recover(self, issue: int | None = None) -> None:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for row in db.execute(
                "SELECT * FROM tasks WHERE (? IS NULL OR issue = ?) ORDER BY issue", (issue, issue)
            ).fetchall():
                if row["status"] in RUNNING:
                    self._transition(
                        db, row, "interrupted", {"failure": "Previous coordinator exited during the task"}
                    )

    def interrupt(self, issue: int, failure: str) -> None:
        """Preserve a claim when its worker exits without a durable outcome."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM tasks WHERE issue = ?", (issue,)).fetchone()
            if row is not None and row["status"] in RUNNING:
                self._transition(db, row, "interrupted", {"failure": failure})

    @property
    def stop_file(self) -> Path:
        return self.directory / "stop"
