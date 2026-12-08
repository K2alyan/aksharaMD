import json
import subprocess
from dataclasses import replace

import pytest

from factory.backup import BACKUP_FILE, SQLiteSnapshots, database_digest
from factory.index import SourceIndex
from factory.policy import Blocked
from factory.process import local_git_read
from factory.resources import display_summary, rate_limited
from factory.state import Ledger
from factory.test_baseline import valid_performance
from factory.verification import expected_cases
from tests.test_factory import TICKET


def test_additions_cannot_replace_approved_cases():
    source = "tests/test_behavior.py"
    old, new = f"{source}::test_original", f"{source}::test_new"
    baseline = {"node_ids": [old]}
    assert len(expected_cases(baseline, (source,), [old, new])) == 2
    with pytest.raises(Blocked, match="excluded from collection"):
        expected_cases(baseline, (source,), [new])


def test_latency_evidence_requires_all_untraced_samples():
    sample = {
        "gate": "layout-100-pages", "warmup_calls": 1, "threshold_ms": 50,
        "instrumentation": "no trace, profiler, or sys.monitoring tools", "samples_ms": [3.5] * 10,
    }
    assert valid_performance(sample)
    assert not valid_performance({**sample, "samples_ms": [3.5] * 9 + [50]})
    assert not valid_performance({**sample, "samples_ms": [3.5]})
    assert not valid_performance({**sample, "instrumentation": "CTracer"})


def test_snapshot_restores_knowledge_and_ledger_separately(tmp_path):
    ledger = Ledger(tmp_path / "state")
    with ledger.coordinator():
        with ledger.connect() as db:
            db.execute("INSERT INTO knowledge VALUES (?, ?, ?)", ("decision", "test", "Local note"))
        assert ledger.claim(TICKET, tmp_path / "worktree", 2)
    digest = database_digest(ledger.file)
    (ledger.directory / "auth.json").write_text("synthetic unrelated data", encoding="utf-8")
    snapshots = SQLiteSnapshots(ledger, tmp_path / "checkout", "synthetic recovery phrase")
    backup, restore = tmp_path / "backup", tmp_path / "restored"
    manifest = snapshots.backup(backup)
    assert snapshots.restore(backup, restore) == manifest
    assert {path.name for path in backup.iterdir()} == {BACKUP_FILE}
    assert b"Local note" not in (backup / BACKUP_FILE).read_bytes()
    assert {path.name for path in restore.iterdir()} == {"factory.sqlite3"}
    assert Ledger(restore).list() == ledger.list()
    with Ledger(restore).connect(readonly=True) as db:
        assert db.execute("SELECT note FROM knowledge").fetchone()[0] == "Local note"
    assert database_digest(ledger.file) == digest
    with pytest.raises(Blocked, match="overlaps"):
        snapshots.restore(backup, ledger.directory)
    other_key = SQLiteSnapshots(ledger, tmp_path / "checkout", "incorrect synthetic phrase")
    with pytest.raises(Blocked, match="authentication"):
        other_key.restore(backup, tmp_path / "wrong-key")
    with (backup / BACKUP_FILE).open("ab") as stream:
        stream.write(b"altered")
    with pytest.raises(Blocked, match="authentication"):
        snapshots.restore(backup, tmp_path / "tampered")


def test_provider_cooldown_survives_reopening_ledger(tmp_path):
    assert rate_limited(1, b"HTTP 429", b"")
    assert not rate_limited(0, b"HTTP 429", b"")
    assert not rate_limited(1, b"", b"test source: rate_limit_exceeded")
    ledger = Ledger(tmp_path)
    with ledger.coordinator():
        assert ledger.claim(TICKET, tmp_path / "worktree", 2)
        ledger.provider_cooldown(TICKET.number, "Claude", 120)
        assert not Ledger(tmp_path).claim(
            replace(TICKET, number=TICKET.number + 1, paths=("docs/another.md",)), tmp_path / "next", 2
        )


def test_incremental_source_index_and_scoped_graphify_lookup(tmp_path, monkeypatch):
    root = tmp_path / "checkout"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / "docs").mkdir()
    first, second = "docs/first.md", "docs/second.md"
    (root / first).write_text("Parser evidence", encoding="utf-8")
    (root / second).write_text("Parser evidence fixtures", encoding="utf-8")
    subprocess.run(["git", "-C", str(root), "add", "--", first, second], check=True)
    index = SourceIndex(root, tmp_path / "state")
    initial = index.refresh()
    assert initial["changed"] == 2
    assert index.refresh()["changed"] == 0
    graph = tmp_path / "graph.json"
    graph.write_text(json.dumps({
        "nodes": [{"id": 1, "source_file": first}, {"id": 2, "source_file": second}],
        "links": [{"source": 1, "target": 2}],
    }), encoding="utf-8")
    index.refresh(graph, initial["source_sha256"])
    assert index.search("parser", [first])[0]["related"] == []
    found = {item["path"]: item for item in index.search("parser", [first, second])}
    assert found[first]["related"] == [second]
    (root / second).write_text("Updated proof", encoding="utf-8")
    assert index.refresh()["changed"] == 1
    assert index.search("parser", [first, second])[0]["related"] == []
    raw = b"first\nsecond\nthird\n"
    assert display_summary(raw, lines=2)["preview"] == ["first", "third"]
    assert raw == b"first\nsecond\nthird\n"
    monkeypatch.setattr("factory.index.MAX_INDEX_BYTES", 1)
    with pytest.raises(Blocked, match="byte budget"):
        index.refresh()
    assert index.search("updated", [second])[0]["path"] == second


def test_evidence_git_uses_empty_hooks_and_disables_fsmonitor(tmp_path, monkeypatch):
    from types import SimpleNamespace

    def invoke(args, cwd, **options):
        assert cwd == tmp_path
        assert not list(options["scratch"].iterdir())
        assert f'core.hooksPath={options["scratch"].as_posix()}' in args
        assert "core.fsmonitor=false" in args and "--literal-pathspecs" in args
        assert options["offline"] is True
        return SimpleNamespace(stdout=b"test")

    monkeypatch.setattr("factory.process.invoke", invoke)
    monkeypatch.setattr("factory.process.shutil.which", lambda name: name)
    assert local_git_read(tmp_path, "ls-files") == b"test"
    with pytest.raises(Blocked, match="Unsupported local Git query"):
        local_git_read(tmp_path, "push")
