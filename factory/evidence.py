"""Immutable private operational evidence stored with the encrypted-backup ledger."""

import base64
import hashlib
import json
import os
import re
from pathlib import Path

from .policy import SECRET, require
from .process import invoke
from .state import Ledger, now

MAX_EVIDENCE_BYTES = 4 * 1024 * 1024
EVIDENCE_NAME = re.compile(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,139}\.(?:json|md|toml|txt)")
SYNTHETIC_NODE = "tests/test_factory.py::test_claude_accepts_only_successful_scoped_structured_results["
SYNTHETIC_VALUE = "github_pat_" + "synthetic_value"


def evidence_contains_credential(content: bytes) -> bool:
    text = content.decode("utf-8-sig")
    if not SECRET.search(text):
        return False
    # The baseline records this intentionally fake review finding in a
    # parametrized node ID. Keep the original bytes and mask only ID fields
    # in a temporary scanning copy.
    try:
        document = json.loads(text)
    except ValueError:
        return True
    if not (
        isinstance(document, dict) and document.get("schema") == 1
        and isinstance(document.get("node_ids"), list) and isinstance(document.get("results"), dict)
    ):
        return True

    def scan_id(node):
        if isinstance(node, str) and node.startswith(SYNTHETIC_NODE):
            return node.replace(f'"explanation": "{SYNTHETIC_VALUE}"', '"explanation": "[fixture]"')
        return node

    document["node_ids"] = [scan_id(node) for node in document["node_ids"]]
    document["results"] = {scan_id(node): result for node, result in document["results"].items()}
    return bool(SECRET.search(json.dumps(document, ensure_ascii=False)))


def require_private_vault(directory: Path) -> None:
    require(
        os.name == "nt" and directory.name == "factory-commissioning"
        and directory.is_dir() and directory.resolve() == directory,
        "Select the provisioned private Windows commissioning vault",
    )
    powershell = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = """
$ErrorActionPreference = 'Stop'
$path = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::In.ReadToEnd()))
$identity = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$item = Get-Item -LiteralPath $path
$acl = Get-Acl -LiteralPath $path
$owner = $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value
$sids = @($acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) |
    ForEach-Object { $_.IdentityReference.Value })
if ($owner -ne $identity -or -not $acl.AreAccessRulesProtected -or
    ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $identity -notin $sids -or
    @($sids | Where-Object { $_ -ne $identity -and $_ -ne 'S-1-5-18' }).Count) { exit 1 }
"""
    invoke(
        [str(powershell), "-NoProfile", "-NonInteractive", "-Command", script],
        Path.cwd(), data=base64.b64encode(str(directory).encode()), stage="Private evidence vault ACL check",
    )


def _plain_file(path: Path) -> bool:
    return path.is_file() and not path.is_symlink()


def import_evidence(ledger: Ledger, files: list[Path]) -> list[dict]:
    require(1 <= len(files) <= 30, "Import requires between one and 30 private evidence files")
    with ledger.coordinator(), ledger.connect() as db:
        for file in files:
            path = file.absolute()
            require(EVIDENCE_NAME.fullmatch(path.name) is not None and _plain_file(path), "Unsupported evidence file")
            with path.open("rb") as stream:
                content = stream.read(MAX_EVIDENCE_BYTES + 1)
            require(
                0 < len(content) <= MAX_EVIDENCE_BYTES
                and b"\0" not in content and not evidence_contains_credential(content),
                f"Evidence size or credential check failed for {path.name}",
            )
            digest = hashlib.sha256(content).hexdigest()
            existing = db.execute("SELECT sha256 FROM evidence WHERE name = ?", (path.name,)).fetchone()
            require(existing is None or existing[0] == digest, "Evidence name already has different contents")
            db.execute("INSERT OR IGNORE INTO evidence VALUES (?, ?, ?, ?)", (path.name, now(), digest, content))
    return list_evidence(ledger)


def list_evidence(ledger: Ledger) -> list[dict]:
    with ledger.connect(readonly=True) as db:
        return [dict(row) for row in db.execute(
            "SELECT name, added, sha256, length(content) AS bytes FROM evidence ORDER BY name"
        )]


def export_evidence(ledger: Ledger, name: str) -> Path:
    require(EVIDENCE_NAME.fullmatch(name) is not None, "Invalid evidence name")
    with ledger.connect(readonly=True) as db:
        row = db.execute("SELECT sha256, content FROM evidence WHERE name = ?", (name,)).fetchone()
    require(row is not None and hashlib.sha256(row["content"]).hexdigest() == row["sha256"],
            "Missing evidence or invalid checksum")
    directory = ledger.directory / "exports"
    directory.mkdir(exist_ok=True)
    require(directory.resolve() == directory, "Invalid private evidence export directory")
    target = directory / name
    with target.open("xb") as stream:
        stream.write(row["content"])
    return target
