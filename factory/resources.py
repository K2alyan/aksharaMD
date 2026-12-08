"""Factory tool policy and bounded context and display processing."""

import hashlib
import json
import re
import shutil
import tomllib
from pathlib import Path

from .policy import SECRET, Blocked, require, safe_path
from .reporting import redact_text

MANIFEST = Path(__file__).with_name("toolchain.toml")


class ProviderLimited(Blocked):
    def __init__(self, provider: str):
        self.provider = provider
        super().__init__(f"{provider} subscription reported a rate limit")


def toolchain() -> dict:
    with MANIFEST.open("rb") as stream:
        document = tomllib.load(stream)
    require(document["schema"] == 1, "Unsupported factory toolchain manifest")
    validate_model_policy(document["routing"])
    return document


def validate_model_policy(routing: dict) -> None:
    for provider, pattern in (
        ("codex", r"gpt-\d+(?:\.\d+)+-[a-z0-9-]+"),
        ("claude", r"claude-[a-z][a-z0-9-]*-\d+-\d+(?:-\d{8})?"),
    ):
        approved = routing.get(f"{provider}-approved")
        selected = routing.get(f"{provider}-model")
        require(
            isinstance(approved, list) and bool(approved)
            and all(isinstance(model, str) and re.fullmatch(pattern, model) for model in approved)
            and len(set(approved)) == len(approved) and selected in approved,
            f"{provider} requires an approved explicit versioned model identifier",
        )
        require(
            routing.get(f"{provider}-effort") in ("low", "medium", "high"),
            f"Unsupported {provider} reasoning effort",
        )


def model_receipt(requested: str, observations: list[str]) -> dict:
    require(
        all(isinstance(value, str) and value == requested for value in observations),
        "Provider returned a different model from the approved selection",
    )
    return {"requested": requested, "resolved": requested if observations else None}


def tool_inventory() -> dict:
    manifest = toolchain()
    names = ("git", "gh", "uv", "pwsh", "codex", "claude", "rg", "graphify", "rtk")
    return {
        "manifest_sha256": hashlib.sha256(MANIFEST.read_bytes()).hexdigest(),
        "availability": {name: shutil.which(name) is not None for name in names},
        "policy": manifest,
    }


def source_text(root: Path, name: str, limit: int = 128 * 1024) -> str | None:
    if not safe_path(name):
        return None
    path = root / name
    if path.is_symlink() or path.resolve() != path or not path.is_file():
        return None
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit or b"\0" in raw:
        return None
    try:
        content = raw.decode("utf-8")
    except UnicodeError:
        return None
    return None if SECRET.search(content) else content


def compact_context(root: Path, paths: tuple[str, ...], byte_limit: int) -> list[dict]:
    """Include readable approved paths within one serialized request budget."""
    result: list[dict[str, str]] = []
    for name in dict.fromkeys(paths):
        if name.casefold().endswith((".py", ".md", ".toml")):
            content = source_text(root, name)
            if content is None:
                continue
            item = {
                "path": name,
                "sha256": hashlib.sha256(content.encode()).hexdigest(),
                "excerpt": content[:2400],
            }
            if len(json.dumps([*result, item], ensure_ascii=False).encode()) <= byte_limit:
                result.append(item)
    return result


def display_summary(raw: bytes, *, lines: int = 30) -> dict:
    """Derive a display preview without changing the authoritative bytes."""
    require(type(lines) is int and 1 <= lines <= 200, "Invalid display line budget")
    decoded = raw.decode("utf-8", errors="replace").splitlines()
    head = (lines + 1) // 2
    excerpt = decoded if len(decoded) <= lines else [*decoded[:head], *decoded[-(lines - head):]]
    if lines == 1 and len(decoded) > 1:
        excerpt = decoded[:1]
    return {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "omitted_lines": len(decoded) - len(excerpt),
        "preview": [redact_text(line)[:500] for line in excerpt],
    }


def rate_limited(returncode: int, stderr: bytes, stdout: bytes) -> bool:
    if returncode == 0:
        return False
    if re.search(rb"\b(?:HTTP(?: status)?\s+429|rate_limit_error|rate limit exceeded|usage limit reached)\b",
                 stderr, re.IGNORECASE):
        return True
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        if isinstance(event, dict) and event.get("type") in {"error", "result", "turn.failed"}:
            error = event.get("error")
            if isinstance(error, dict) and error.get("code") in {"rate_limit_exceeded", "rate_limit_error"}:
                return True
            if event.get("subtype") == "error_rate_limit":
                return True
    return False
