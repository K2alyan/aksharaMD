"""Portable SQLite snapshots and isolated restore. No host or agent directories."""

import hashlib
import os
import sqlite3
import stat
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from .policy import SECRET, Blocked, require
from .state import SCHEMA_VERSION, Ledger

SNAPSHOT_QUERIES = {
    "tasks": "SELECT * FROM tasks",
    "events": "SELECT * FROM events",
    "implementation_diffs": "SELECT * FROM implementation_diffs",
    "provider_cooldowns": "SELECT * FROM provider_cooldowns",
    "knowledge": "SELECT * FROM knowledge",
    "evidence": "SELECT name, added, sha256 FROM evidence",
}
BACKUP_FILE = "factory.sqlite3.aesgcm"
MAGIC = b"AKSHARA-SQLITE-1\0"
MAX_SNAPSHOT = 32 * 1024 * 1024


def database_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _bytes_contain_credential(content: bytes) -> bool:
    return bool(SECRET.search(content.decode("utf-8", errors="ignore")))


def plain_file(path: Path) -> bool:
    attrs = path.lstat()
    return (
        stat.S_ISREG(attrs.st_mode) and attrs.st_nlink == 1 and path.resolve() == path
        and not (getattr(attrs, "st_file_attributes", 0) & 0x400)
    )


def validate_snapshot(data: bytes) -> dict:
    require(0 < len(data) <= MAX_SNAPSHOT, "Invalid snapshot database size")
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(data)
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        schema = db.execute("PRAGMA user_version").fetchone()[0]
        tables = SNAPSHOT_QUERIES.keys() if schema >= 4 else SNAPSHOT_QUERIES.keys() - {"evidence"}
        objects = db.execute("SELECT type, name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'").fetchall()
        require(
            3 <= schema <= SCHEMA_VERSION
            and {name for kind, name in objects if kind == "table"} == tables
            and all(kind in {"table", "index"} for kind, _ in objects),
            "Unexpected snapshot database schema",
        )
        require(
            db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            and db.execute("PRAGMA foreign_key_check").fetchone() is None,
            "Snapshot database failed integrity validation",
        )
        for table in sorted(tables):
            for row in db.execute(SNAPSHOT_QUERIES[table]):
                require(
                    all(
                        not SECRET.search(value.decode("utf-8") if isinstance(value, bytes) else value)
                        for value in row if isinstance(value, (str, bytes))
                    ),
                    "Snapshot contains credential-like data",
                )
        evidence_count = 0
        if "evidence" in tables:
            for digest, content in db.execute("SELECT sha256, content FROM evidence"):
                require(
                    hashlib.sha256(content).hexdigest() == digest and not _bytes_contain_credential(content),
                    "Stored evidence checksum differs or contains credential-like data",
                )
                evidence_count += 1
        return {
            "format": 1, "schema": schema, "sha256": hashlib.sha256(data).hexdigest(),
            "tasks": db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0],
            "knowledge": db.execute("SELECT COUNT(*) FROM knowledge").fetchone()[0],
            "evidence": evidence_count,
        }


def snapshot_cipher(passphrase: bytes, salt: bytes):
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    except ImportError as exc:
        raise Blocked("The locked cryptography dependency is required for encrypted backups") from exc
    kdf = Scrypt(salt=salt, length=32, n=2**17, r=8, p=1)
    return AESGCM(kdf.derive(passphrase))


class SQLiteSnapshots:
    def __init__(self, ledger: Ledger, root: Path, passphrase: str):
        self.ledger, self.root = ledger, root
        self.passphrase = passphrase.encode("utf-8")
        require(16 <= len(self.passphrase) <= 1024, "Backup passphrase must be 16–1024 UTF-8 bytes")

    def destination(self, path: Path) -> Path:
        absolute = path.absolute()
        require(absolute == path.resolve(), "Snapshot destination must have a canonical path")
        for protected in (self.ledger.directory, self.root):
            require(
                not absolute.is_relative_to(protected) and not protected.is_relative_to(absolute),
                "Snapshot destination overlaps the repository or active state",
            )
        require(not absolute.exists() and absolute.parent.is_dir(), "Snapshot destination must be new")
        return absolute

    def backup(self, destination: Path) -> dict:
        target = self.destination(destination)
        require(self.ledger.file.is_file(), "There is no factory ledger to back up")
        with self.ledger.connect(readonly=True) as source, closing(sqlite3.connect(":memory:")) as copy:
            source.execute("BEGIN")
            pages = source.execute("PRAGMA page_count").fetchone()[0]
            page_bytes = source.execute("PRAGMA page_size").fetchone()[0]
            require(pages * page_bytes <= MAX_SNAPSHOT, "Factory ledger exceeds the backup byte limit")
            source.backup(copy)
            data = copy.serialize()
        summary = validate_snapshot(data)
        salt, nonce = os.urandom(16), os.urandom(12)
        header = MAGIC + salt + nonce
        encrypted = snapshot_cipher(self.passphrase, salt).encrypt(nonce, data, header)
        with TemporaryDirectory(prefix=".factory-snapshot-", dir=target.parent) as scratch:
            bundle = Path(scratch) / "bundle"
            bundle.mkdir()
            with (bundle / BACKUP_FILE).open("xb") as stream:
                stream.write(header)
                stream.write(encrypted)
                stream.flush()
                os.fsync(stream.fileno())
            os.rename(bundle, target)
        return summary

    def restore(self, backup: Path, destination: Path) -> dict:
        target = self.destination(destination)
        source = backup.absolute()
        require(source == backup.resolve() and source.is_dir(), "Invalid backup directory")
        require({path.name for path in source.iterdir()} == {BACKUP_FILE}, "Unexpected backup contents")
        path = source / BACKUP_FILE
        require(plain_file(path), "Invalid encrypted backup file")
        header_size = len(MAGIC) + 28
        max_size = MAX_SNAPSHOT + header_size + 16
        with path.open("rb") as stream:
            encrypted = stream.read(max_size + 1)
        require(header_size + 16 < len(encrypted) <= max_size and encrypted.startswith(MAGIC),
                "Invalid encrypted backup format")
        try:
            from cryptography.exceptions import InvalidTag
        except ImportError as exc:
            raise Blocked("The locked cryptography dependency is required for encrypted restores") from exc

        header = encrypted[:header_size]
        salt, nonce = header[len(MAGIC):-12], header[-12:]
        try:
            data = snapshot_cipher(self.passphrase, salt).decrypt(nonce, encrypted[header_size:], header)
        except InvalidTag as exc:
            raise Blocked("Backup authentication failed") from exc
        verified = validate_snapshot(data)
        with TemporaryDirectory(prefix=".factory-restore-", dir=target.parent) as scratch:
            staged = Path(scratch) / "restore"
            staged.mkdir()
            database = staged / "factory.sqlite3"
            with database.open("xb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            require(database_digest(database) == verified["sha256"], "Restored ledger checksum differs")
            os.rename(staged, target)
        return verified
