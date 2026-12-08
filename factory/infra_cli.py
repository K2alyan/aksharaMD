"""Operator commands for offline infrastructure maintenance."""

import getpass
import re
import sys
from pathlib import Path

from .backup import SQLiteSnapshots
from .evidence import export_evidence, import_evidence, list_evidence, require_private_vault
from .index import SourceIndex
from .policy import SECRET, require
from .resources import tool_inventory


def cli(parser):
    sub = parser.add_subparsers(dest="infra_action", required=True)
    sub.add_parser("tools")
    evidence = sub.add_parser("evidence").add_subparsers(dest="evidence_action", required=True)
    evidence.add_parser("list")
    evidence.add_parser("import").add_argument("files", nargs="+", type=Path)
    evidence.add_parser("export").add_argument("name")
    refresh = sub.add_parser("index")
    refresh.add_argument("--graph", type=Path)
    refresh.add_argument("--graph-for")
    search = sub.add_parser("context")
    search.add_argument("query")
    search.add_argument("--path", action="append", required=True)
    note = sub.add_parser("knowledge")
    note.add_argument("--key")
    note.add_argument("--source")
    note.add_argument("--note")
    sub.add_parser("backup").add_argument("destination", type=Path)
    restore = sub.add_parser("restore")
    restore.add_argument("backup", type=Path)
    restore.add_argument("destination", type=Path)


def run(args, root, ledger):
    action = args.infra_action
    if action == "tools":
        return tool_inventory()
    if action == "evidence":
        require_private_vault(ledger.directory)
        if args.evidence_action == "import":
            return import_evidence(ledger, args.files)
        if args.evidence_action == "export":
            return {"path": str(export_evidence(ledger, args.name))}
        return list_evidence(ledger)
    if action == "index":
        return SourceIndex(root, ledger.directory).refresh(args.graph, args.graph_for)
    if action == "context":
        return SourceIndex(root, ledger.directory).search(args.query, args.path)
    if action in {"backup", "restore"}:
        require(sys.stdin.isatty() and sys.stderr.isatty(), "Backups and restores require a private console")
        passphrase = getpass.getpass("Backup passphrase: ")
        if action == "backup":
            require(passphrase == getpass.getpass("Confirm backup passphrase: "), "Passphrases differ")
        snapshots = SQLiteSnapshots(ledger, root, passphrase)
        if action == "backup":
            return snapshots.backup(args.destination)
        return snapshots.restore(args.backup, args.destination)
    if any((args.key, args.source, args.note)):
        require(
            bool(re.fullmatch(r"[a-z0-9_-]{1,60}", args.key or ""))
            and bool(args.source and len(args.source) <= 200 and not SECRET.search(args.source))
            and bool(args.note and len(args.note) <= 4000 and not SECRET.search(args.note)),
            "Knowledge entries require a key, a source, and a bounded credential-free note",
        )
        with ledger.coordinator(), ledger.connect() as db:
            db.execute("INSERT OR REPLACE INTO knowledge VALUES (?, ?, ?)", (args.key, args.source, args.note))
    if not ledger.file.exists():
        return []
    with ledger.connect(readonly=True) as db:
        return [dict(row) for row in db.execute("SELECT * FROM knowledge ORDER BY key LIMIT 100")]
