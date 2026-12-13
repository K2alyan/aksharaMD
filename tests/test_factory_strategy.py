import hashlib
import json
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from factory.policy import Blocked
from factory.strategy import store
from factory.strategy.advisor import checked, parse
from factory.strategy.cli import console, display_archive, open_store
from factory.strategy.director import report


def checkpoint(home, monkeypatch):
    root = home / "AksharaMD-Strategy"
    root.mkdir()
    rows = []
    for i in range(40):
        path = root / f"{i}.md"
        path.write_text(f"private-{i}", encoding="utf8")
        rows.append(hashlib.sha256(path.read_bytes()).hexdigest() + "  " + path.name)
    manifest = root / store.MANIFEST
    manifest.write_text("\n".join(rows), encoding="utf8")
    monkeypatch.setattr(store, "ANCHOR", store.digest(manifest.read_bytes()))
    return root


@pytest.mark.parametrize("mode, tag", [(stat.S_IFLNK, 0), (stat.S_IFDIR, 0xA0000003)])
def test_linked_storage_rejected_without_path_is_junction(tmp_path, monkeypatch, mode, tag):
    root = checkpoint(tmp_path, monkeypatch)
    original = Path.lstat
    monkeypatch.delattr(Path, "is_junction", raising=False)

    def metadata(path):
        if path == linked:
            return SimpleNamespace(st_mode=mode, st_reparse_tag=tag)
        return original(path)

    linked = root
    monkeypatch.setattr(Path, "lstat", metadata)
    with pytest.raises(Blocked, match="Linked strategy directory"):
        store.Store(root)
    with pytest.raises(Blocked, match="Linked archive"):
        store.read_archive(root)
    linked = root / "1.md"
    with pytest.raises(Blocked, match="Linked archive entry"):
        store.read_archive(root)


def test_40_record_migration_restart_and_tamper(tmp_path, monkeypatch):
    root = checkpoint(tmp_path, monkeypatch)
    s = open_store(tmp_path)
    assert len(s.documents()) == 41
    assert display_archive(s, "1.md") == "private-1"
    assert "private-" not in report(s)
    with pytest.raises(Blocked):
        display_archive(s, "../x")
    assert open_store(tmp_path).history() == s.history()
    (root / "1.md").write_text("changed", encoding="utf8")
    assert open_store(tmp_path).documents()["1.md"] == "private-1"
    with s.connection() as db:
        db.execute("DELETE FROM archive WHERE name='2.md'")
    with pytest.raises(Blocked):
        open_store(tmp_path)


@pytest.mark.parametrize("change", ["changed", "extra", "deleted", "anchor"])
def test_invalid_source_is_atomic(tmp_path, monkeypatch, change):
    root = checkpoint(tmp_path, monkeypatch)
    if change == "changed":
        (root / "2.md").write_text("changed", encoding="utf8")
    elif change == "extra":
        (root / "extra").touch()
    elif change == "deleted":
        (root / "2.md").unlink()
    else:
        monkeypatch.setattr(store, "ANCHOR", "a" * 64)
    with pytest.raises(Blocked):
        open_store(tmp_path)
    assert not store.Store(tmp_path / ".aksharamd-advisory").history()


def test_private_conversation_restart(tmp_path):
    s = open_store(tmp_path)
    lines = iter(
        [
            "/value evidence",
            "/value privacy",
            "/decision withhold",
            "negative finding",
            "/research public",
            "decline",
            "/quit",
        ]
    )
    console(s, lambda _: next(lines), lambda _: None)
    resumed = open_store(tmp_path)
    assert [e["kind"] for e in resumed.history()] == ["value", "value", "decision", "note", "objective"]
    assert all(
        t in report(resumed, True) for t in ("evidence", "privacy", "withhold", "negative finding", "public")
    )
    with resumed.connection() as db:
        db.execute("UPDATE journal SET body='{}' WHERE seq=1")
    with pytest.raises(Blocked):
        resumed.history()


def test_invalid_text():
    for text in ("a\x1b[32m", "x" * 2100, "bearer " + "q" * 45):
        with pytest.raises(Blocked):
            checked(text)


def test_response_restrictions():
    good = dict(
        type="result",
        subtype="success",
        is_error=False,
        modelUsage={"expected": {}},
        structured_output=dict(finding="x", limitation="y", next_step="z", outcome="bounded"),
    )
    assert parse(json.dumps(good).encode(), "expected")["result"]["finding"] == "x"
    for change in (
        {"is_error": True},
        {"permission_denials": ["x"]},
        {"stop_reason": "max_tokens"},
        {"modelUsage": {"other": {}}},
        {"structured_output": {}},
    ):
        with pytest.raises(Blocked):
            parse(json.dumps(good | change).encode(), "expected")


def test_console_recovery_prompts_are_local(tmp_path, monkeypatch):
    from factory.strategy import cli

    s = open_store(tmp_path)
    calls = []

    def fake_run(store, obj, read):
        calls.append(obj["brief"])

    monkeypatch.setattr(cli, "run", fake_run)
    commands = iter(["/value private policy", "/decision local decision", "/ask approved summary", "/quit"])
    console(s, lambda _: next(commands), lambda _: None)
    assert calls == ["approved summary"]
    assert "private policy" in report(open_store(tmp_path))


def test_consultation_reuses_restricted_transport(monkeypatch):
    from types import SimpleNamespace

    from factory.strategy import advisor

    calls = []
    monkeypatch.setattr(advisor, "native_cli", lambda name: "claude.exe")
    monkeypatch.setattr(advisor, "require_subscription", lambda *_: calls.append("subscription"))

    def invoke(args, cwd, **kwargs):
        assert calls == ["subscription"]
        assert not list(cwd.iterdir())
        assert args[args.index("--tools") + 1] == ""
        assert args[args.index("--permission-mode") + 1] == "dontAsk"
        assert "--strict-mcp-config" in args and "--no-session-persistence" in args
        assert json.loads(args[args.index("--mcp-config") + 1]) == {"mcpServers": {}}
        assert json.loads(args[args.index("--settings") + 1])["disableAllHooks"]
        assert kwargs["file_input"] and "extra_env" not in kwargs
        assert json.loads(kwargs["data"]) == {"brief": "synthetic"}
        return SimpleNamespace(returncode=1, stdout=b"", stderr=b"failure")

    monkeypatch.setattr(advisor, "invoke", invoke)
    with pytest.raises(Blocked):
        advisor.consult("science", {"brief": "synthetic"}, 10)
    assert calls == ["subscription"]


@pytest.mark.parametrize("bad", [None, 1, ["x"], {"a": "b"}])
def test_non_text_fields_rejected(bad):
    msg = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "modelUsage": {"expected": {}},
        "structured_output": {
            "finding": bad,
            "limitation": "bounded",
            "next_step": "stop",
            "outcome": "bounded",
        },
    }
    with pytest.raises(Blocked, match="Invalid field types"):
        parse(json.dumps(msg).encode(), "expected")
