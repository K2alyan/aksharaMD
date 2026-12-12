"""Host contracts. Live execution requires a verified isolation adapter."""

import os
import subprocess
from pathlib import Path
from typing import Protocol

from .policy import require
from .process import Isolation


class ExecutionBoundary(Protocol):
    python: str

    def command(
        self, cwd: Path, *args: str, scratch: Path | None = None, builder: bool = False
    ) -> list[str]:
        pass
    def probe(self, directory: Path) -> None:
        pass
    def probe(self, directory: Path) -> None: ...


class ProcessSupervisor(Protocol):
    def __call__(
        self, args: list[str], cwd: Path, *, data: bytes = b"", timeout: int = 60,
        offline: bool = False, stage: str, check: bool = True, scratch: Path | None = None,
        file_input: bool = False,
    ) -> subprocess.CompletedProcess: ...


class SnapshotStorage(Protocol):
    def backup(self, destination: Path) -> dict: ...

    def restore(self, backup: Path, destination: Path) -> dict:
        pass


class ToolchainProvider(Protocol):
    def __call__(self) -> dict:
        pass


def host_boundary(codex: str, platform: str = os.name) -> ExecutionBoundary:
    require(platform == "nt", "No live isolation adapter has been verified on this platform")
    return Isolation(codex)
