"""Local advisory journal. No event or checkpoint grants execution authority."""

import hashlib
import json
import sqlite3
import stat
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from factory.policy import require

ANCHOR = "bc41902c0422293c97b061eac6be31b0945d757406fb4c17682003edf48438bc"
MANIFEST = "checkpoint-008.sha256"
IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def encode(record: dict) -> str:
    return json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False)


def unpack(manifest: bytes) -> dict[str, str]:
    require(digest(manifest) == ANCHOR, "Checkpoint 008 integrity mismatch")
    return {n: h.lower() for h, n in (line.split("  ", 1) for line in manifest.decode().splitlines())}


def _linked(path: Path) -> bool:
    # Python 3.11 exposes Windows junctions through lstat, before Path.is_junction.
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) == IO_REPARSE_TAG_MOUNT_POINT


def read_archive(folder: Path) -> dict[str, bytes]:
    require(not _linked(folder), "Linked archive")
    records = {}
    for item in folder.rglob("*"):
        require(not _linked(item), "Linked archive entry")
        if item.is_dir():
            continue
        require(item.is_file() and item.stat().st_size <= 2_000_000, "Unexpected archive entry")
        records[item.relative_to(folder).as_posix()] = b""
    require(MANIFEST in records, "Missing checkpoint 008")
    manifest = (folder / MANIFEST).read_bytes()
    expected = unpack(manifest)
    require(set(records) == set(expected) | {MANIFEST}, "Archive inventory mismatch")
    records[MANIFEST] = manifest
    for name, sha in expected.items():
        payload = (folder / name).read_bytes()
        require(digest(payload) == sha, "Changed historical evidence")
        records[name] = payload
    return records


class Store:
    def __init__(self, folder: Path):
        try:
            require(not _linked(folder), "Linked strategy directory")
        except FileNotFoundError:
            folder.mkdir(mode=0o700, parents=True)
        self.path = folder / "strategy.sqlite3"
        require(not self.path.is_symlink(), "Linked strategy database")
        with self.connection() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS archive(name TEXT PRIMARY KEY, payload BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS journal(
                seq INTEGER PRIMARY KEY, body TEXT NOT NULL, head TEXT UNIQUE NOT NULL);
            """)
        self.history()

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.execute("PRAGMA trusted_schema=OFF")
            yield db

    def _read(self, db):
        events = []
        prev = ""
        for seq, body, head in db.execute("SELECT seq,body,head FROM journal ORDER BY seq"):
            require(
                seq == len(events) + 1 and digest((prev + body).encode()) == head, "Journal integrity failure"
            )
            events.append(json.loads(body))
            prev = head
        return events, prev

    def history(self) -> list[dict]:
        with self.connection() as db:
            db.execute("BEGIN")
            events, _ = self._read(db)
            records = dict(db.execute("SELECT name,payload FROM archive"))
            if records or any(e["kind"] == "archive" for e in events):
                expected = unpack(records.pop(MANIFEST, b""))
                require({n: digest(b) for n, b in records.items()} == expected, "Damaged local snapshot")
                require(any(e["kind"] == "archive" for e in events), "Archive receipt missing")
            return events

    def append(
        self, kind: str, *, expected: int | None = None, archive: dict | None = None, **values
    ) -> dict:
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            events, head = self._read(db)
            require(expected is None or len(events) == expected, "Session changed. Resume before continuing.")
            if archive:
                db.executemany("INSERT INTO archive VALUES (?,?)", archive.items())
            event = dict(kind=kind, utc=datetime.now(UTC).isoformat(), **values)
            body = encode(event)
            db.execute("INSERT INTO journal(body,head) VALUES (?,?)", (body, digest((head + body).encode())))
            return event

    def migrate(self, folder: Path) -> None:
        events = self.history()
        if not any(e["kind"] == "archive" for e in events):
            records = read_archive(folder)
            self.append("archive", expected=len(events), archive=records, sha=ANCHOR, count=len(records) - 1)

    def documents(self) -> dict[str, str]:
        self.history()
        with self.connection() as db:
            return {
                k: v.decode("utf-8-sig")
                for k, v in db.execute("SELECT name,payload FROM archive ORDER BY name")
            }
