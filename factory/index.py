"""Local tracked-source index, with optional offline Graphify evidence."""

import ast
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from .backup import plain_file
from .policy import require
from .process import local_git_read
from .resources import source_text

MAX_INDEX_BYTES = 32 * 1024 * 1024


class SourceIndex:
    def __init__(self, root: Path, state: Path):
        self.root, self.path = root, state / "source-index.sqlite3"

    def refresh(self, graph: Path | None = None, graph_for: str | None = None) -> dict:
        tracked = local_git_read(self.root, "ls-files", "-z", "--", "aksharamd", "tests", "docs")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        require(not self.path.exists() or plain_file(self.path), "Invalid source index database")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS sources (path TEXT PRIMARY KEY, digest TEXT NOT NULL)")
            db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS code USING fts5(path UNINDEXED, symbols, text)")
            db.execute("CREATE TABLE IF NOT EXISTS edges (source TEXT, target TEXT, PRIMARY KEY(source, target))")
            db.execute("CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            previous = dict(db.execute("SELECT path, digest FROM sources"))
            current = {}
            changed = 0
            bytes_indexed = 0
            for path in sorted(set(tracked.decode("utf-8").split("\0"))):
                if not path.endswith((".py", ".md", ".txt")):
                    continue
                content = source_text(self.root, path)
                if content is None:
                    continue
                encoded = content.encode()
                bytes_indexed += len(encoded)
                require(bytes_indexed <= MAX_INDEX_BYTES, "Source index refresh exceeded its byte budget")
                digest = hashlib.sha256(encoded).hexdigest()
                current[path] = digest
                if previous.get(path) != digest:
                    symbols = []
                    if path.endswith(".py"):
                        try:
                            tree = ast.parse(content)
                        except SyntaxError:
                            tree = None
                        if tree is not None:
                            symbols = [
                                node.name for node in ast.walk(tree)
                                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                            ]
                    db.execute("DELETE FROM code WHERE path = ?", (path,))
                    db.execute("INSERT INTO code VALUES (?, ?, ?)", (path, " ".join(symbols), content))
                    db.execute("INSERT OR REPLACE INTO sources VALUES (?, ?)", (path, digest))
                    changed += 1
            for path in previous.keys() - current.keys():
                db.execute("DELETE FROM code WHERE path = ?", (path,))
                db.execute("DELETE FROM sources WHERE path = ?", (path,))
            source_sha = hashlib.sha256(json.dumps(current, sort_keys=True).encode()).hexdigest()
            if previous != current or graph is not None:
                db.execute("DELETE FROM edges")
                db.execute("DELETE FROM metadata WHERE key = 'graph_sha256'")
            if graph is not None:
                require(graph_for == source_sha, "Graphify input does not identify the indexed sources")
                graph_sha = self._import_graph(db, graph.absolute(), current)
                db.execute("INSERT INTO metadata VALUES ('graph_sha256', ?)", (graph_sha,))
            db.execute("INSERT OR REPLACE INTO metadata VALUES ('source_sha256', ?)", (source_sha,))
            return {"source_sha256": source_sha, "indexed": len(current), "changed": changed,
                    "removed": len(previous.keys() - current.keys()), "bytes_indexed": bytes_indexed}

    @staticmethod
    def _import_graph(db: sqlite3.Connection, path: Path, sources: dict[str, str]) -> str:
        require(plain_file(path) and path.stat().st_size <= 4 * 1024 * 1024, "Invalid Graphify artifact")
        raw = path.read_bytes()
        graph = json.loads(raw)
        nodes = {
            node["id"]: node["source_file"] for node in graph["nodes"]
            if isinstance(node.get("id"), (str, int)) and node.get("source_file") in sources
        }
        links = graph.get("links", graph.get("edges"))
        require(isinstance(links, list), "Graphify artifact has no edge list")
        db.executemany(
            "INSERT OR IGNORE INTO edges VALUES (?, ?)",
            ((nodes[edge["source"]], nodes[edge["target"]]) for edge in links
             if edge["source"] in nodes and edge["target"] in nodes),
        )
        return hashlib.sha256(raw).hexdigest()

    def search(self, query: str, paths: list[str], limit: int = 10) -> list[dict]:
        require(bool(paths) and len(paths) <= 100 and 1 <= limit <= 20, "Search requires bounded source paths")
        require(plain_file(self.path), "Invalid source index database")
        tokens = re.findall(r"[a-zA-Z0-9_]+", query)[:12]
        require(bool(tokens), "Search requires at least one word")
        fts_query = " OR ".join(f'"{token}"' for token in tokens)
        placeholders = ",".join("?" for _ in paths)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            rows = db.execute(
                "SELECT path, snippet(code, 2, '', '', ' … ', 20) FROM code "
                f"WHERE code MATCH ? AND path IN ({placeholders}) ORDER BY rank, path LIMIT ?",  # nosec B608
                (fts_query, *paths, limit),
            ).fetchall()
            return [
                {"path": path, "excerpt": excerpt[:1200], "related": [
                    row[0] for row in db.execute(
                        f"SELECT target FROM edges WHERE source = ? AND target IN ({placeholders}) "  # nosec B608
                        "ORDER BY target LIMIT 10", (path, *paths)
                    )
                ]}
                for path, excerpt in rows
            ]
