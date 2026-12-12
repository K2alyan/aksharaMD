"""Subprocess supervision and the Windows MXC permissions profile."""

import base64
import ctypes
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from ctypes import wintypes
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

from .policy import Blocked, require

WORKLOAD_DEADLINE: ContextVar[float | None] = ContextVar("factory_workload_deadline", default=None)


@contextmanager
def limit_subprocesses(deadline: float | None):
    current = WORKLOAD_DEADLINE.get()
    if current is not None and (deadline is None or current < deadline):
        deadline = current
    token = WORKLOAD_DEADLINE.set(deadline)
    try:
        yield
    finally:
        WORKLOAD_DEADLINE.reset(token)


def require_process_window() -> None:
    deadline = WORKLOAD_DEADLINE.get()
    require(deadline is None or time.time() < deadline, "The core ChromaDB exception has expired")

SYSTEM_ENV = {
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "USERPROFILE",
    "APPDATA",
    "LOCALAPPDATA",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "PROGRAMDATA",
    "HOMEDRIVE",
    "HOMEPATH",
    "TEMP",
    "TMP",
    "SYSTEMDRIVE",
    "PROCESSOR_ARCHITECTURE",
    "NUMBER_OF_PROCESSORS",
}
MAX_OUTPUT = 4 * 1024 * 1024
PROFILE = "akshara_factory"


def environment(offline: bool = False) -> dict[str, str]:
    env = {key: val for key, val in os.environ.items() if key.upper() in SYSTEM_ENV}
    if offline:
        # The MXC launcher requires host LOCALAPPDATA to provision its isolated child view.
        env = {
            key: val
            for key, val in env.items()
            if key.upper() in {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "LOCALAPPDATA"}
        }
    else:
        env.update(GH_PROMPT_DISABLED="1", GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
    env["PYTHONUTF8"] = "1"
    return env


class Job:
    """Kill all descendants when the coordinator closes or loses its job handle."""

    def __enter__(self):
        self.handle = None
        if os.name != "nt":
            return self
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)

        class BasicLimits(ctypes.Structure):
            _fields_ = [
                ("process_time", ctypes.c_longlong),
                ("job_time", ctypes.c_longlong),
                ("flags", wintypes.DWORD),
                ("min_working_set", ctypes.c_size_t),
                ("max_working_set", ctypes.c_size_t),
                ("active_limit", wintypes.DWORD),
                ("affinity", ctypes.c_size_t),
                ("priority", wintypes.DWORD),
                ("scheduling", wintypes.DWORD),
            ]

        class Limits(ctypes.Structure):
            _fields_ = [
                ("basic", BasicLimits),
                ("io", ctypes.c_ulonglong * 6),
                ("memory", ctypes.c_size_t * 4),
            ]

        # WinNT.h on the supported 64-bit host uses a 64-byte basic
        # structure, 48 bytes of IO_COUNTERS, and four 8-byte SIZE_Ts.
        require(
            ctypes.sizeof(ctypes.c_size_t) == 8 and ctypes.sizeof(BasicLimits) == 64
            and Limits.io.offset == 64 and Limits.memory.offset == 112 and ctypes.sizeof(Limits) == 144,
            "Unsupported Windows process job ABI",
        )
        create = self.kernel.CreateJobObjectW
        create.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        create.restype = wintypes.HANDLE
        self.handle = create(None, None)
        require(bool(self.handle), "Unable to create a Windows process job")
        limits = Limits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        setup = self.kernel.SetInformationJobObject
        setup.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        if not setup(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            self.__exit__(None, None, None)
            raise Blocked("Unable to configure Windows process-tree termination")
        return self

    def start(self, child: subprocess.Popen) -> None:
        if self.handle is None:
            return
        assign = self.kernel.AssignProcessToJobObject
        assign.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        process = wintypes.HANDLE(int(getattr(child, "_handle")))
        require(bool(assign(self.handle, process)), "Unable to supervise the Windows subprocess")
        require_process_window()
        resume = ctypes.WinDLL("ntdll").NtResumeProcess
        resume.argtypes = [wintypes.HANDLE]
        require(resume(process) == 0, "Unable to resume the supervised subprocess")

    def __exit__(self, *_):
        if self.handle:
            close = self.kernel.CloseHandle
            close.argtypes = [wintypes.HANDLE]
            close(self.handle)
            self.handle = None


def invoke(
    args: list[str],
    cwd: Path,
    *,
    data: bytes = b"",
    timeout: int = 60,
    offline: bool = False,
    stage: str,
    check: bool = True,
    scratch: Path | None = None,
    file_input: bool = False,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    require_process_window()
    try:
        # On Windows this can create a visible file. Keep it outside the
        # shared, intentionally empty agent launch directory.
        input_file = TemporaryFile(dir=cwd.parent) if file_input else nullcontext(None)
        with input_file as supplied, Job() as job:
            if supplied is not None:
                supplied.write(data)
                supplied.seek(0)
            env = environment(offline)
            if scratch is not None:
                env.update(
                    TEMP=str(scratch),
                    TMP=str(scratch),
                    HOME=str(scratch),
                    USERPROFILE=str(scratch),
                    PYTHONDONTWRITEBYTECODE="1",
                    PYTHONNOUSERSITE="1",
                )
            # extra_env is applied last and must only be used for trusted
            # controller calls (e.g. GitHub API).  Never pass it to agent
            # subprocesses (Codex, Claude, verification).
            if extra_env:
                executable = Path(args[0]).name.casefold().removesuffix(".exe")
                git_keys = {"GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL", "GIT_OBJECT_DIRECTORY",
                            "GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0"}
                require(
                    not offline and scratch is None and (
                        (executable == "gh" and args[1:4] == ["api", "--hostname", "github.com"]
                         and extra_env.keys() == {"GH_TOKEN"})
                        or (executable == "git" and extra_env.keys() <= git_keys)
                    ),
                    "Credential environment is only allowed in the controller's GitHub and Git transports",
                )
                env.update(extra_env)
            child = subprocess.Popen(
                args,
                cwd=cwd,
                env=env,
                stdin=supplied if supplied is not None else subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                # Assign the job before resuming, and let the coordinator own
                # console stop signals while the child's redirected I/O drains.
                creationflags=(0x4 | subprocess.CREATE_NO_WINDOW) if os.name == "nt" else 0,
            )
            try:
                job.start(child)
                out, err = bounded_output(child, job, data, timeout, stage)
            except BaseException:
                job.__exit__(None, None, None)
                if child.poll() is None:
                    child.kill()
                child.wait()
                raise
    except subprocess.TimeoutExpired as exc:
        raise Blocked(f"{stage} timed out after {timeout}s") from exc
    except OSError as exc:
        raise Blocked(f"{stage} could not start") from exc
    if check:
        require(child.returncode == 0, f"{stage} failed with exit {child.returncode}")
    return subprocess.CompletedProcess(args, child.returncode, out, err)


def local_git_read(root: Path, *args: str) -> bytes:
    require(bool(args) and args[0] in {"ls-files", "rev-parse"}, "Unsupported local Git query")
    require(root.resolve(strict=True) == root and root.is_dir(), "Invalid local Git evidence directory")
    executable = shutil.which("git")
    if executable is None:
        raise Blocked("Git is required for local evidence")
    with TemporaryDirectory(prefix="factory-local-git-") as folder:
        scratch = Path(folder)
        return invoke(
            [executable, "-c", f"safe.directory={root.as_posix()}",
             "-c", f"core.hooksPath={scratch.as_posix()}", "-c", "core.fsmonitor=false",
             "--literal-pathspecs", *args],
            root, offline=True, scratch=scratch, stage="Local Git evidence query",
        ).stdout


def bounded_output(child: subprocess.Popen, job: Job, data: bytes, timeout: int, stage: str):
    out, err = bytearray(), bytearray()
    overflow = threading.Event()
    stdin = child.stdin

    def read(pipe, buffer: bytearray) -> None:
        with pipe:
            while chunk := pipe.read1(65536):
                if len(buffer) + len(chunk) > MAX_OUTPUT:
                    overflow.set()
                    return
                buffer.extend(chunk)

    def write() -> None:
        assert stdin is not None
        try:
            with stdin as pipe:
                pipe.write(data)
        except OSError:
            # The child may exit or close stdin before all input is written.
            # This is expected in some flows; process completion/output checks below
            # determine final success, so ignore write-side pipe errors here.
            pass

    threads = [
        threading.Thread(target=read, args=(pipe, buffer), daemon=True)
        for pipe, buffer in ((child.stdout, out), (child.stderr, err))
    ]
    if stdin is not None:
        threads.append(threading.Thread(target=write, daemon=True))
    deadline = time.monotonic() + timeout
    for thread in threads:
        thread.start()
    try:
        while child.poll() is None and not overflow.wait(0.05):
            require_process_window()
            if time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(child.args, timeout)
        require_process_window()
        require(not overflow.is_set(), f"{stage} output exceeded the limit")
        # If a descendant retained a pipe after the foreground executable exited,
        # close the job before waiting for the stream to drain.
        job.__exit__(None, None, None)
        for thread in threads:
            thread.join(max(0, deadline - time.monotonic()))
        require(not any(thread.is_alive() for thread in threads), f"{stage} left an open subprocess stream")
        require(
            not overflow.is_set() and len(out) + len(err) <= MAX_OUTPUT, f"{stage} output exceeded the limit"
        )
        return bytes(out), bytes(err)
    finally:
        if child.poll() is not None:
            child.wait()


def native_cli(name: str) -> str:
    executable = shutil.which(name + ".exe")
    if executable:
        return executable
    shim = shutil.which(name + ".cmd")
    if shim is None:
        raise Blocked(f"{name} executable is unavailable")
    modules = Path(shim).parent / "node_modules"
    if name == "claude":
        candidates = [modules / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"]
    elif name == "codex":
        package = modules / "@openai" / "codex"
        locations = (package / "node_modules" / "@openai", modules / "@openai")
        candidates = [
            path for location in locations for path in location.glob("codex-win32-*/vendor/*/bin/codex.exe")
        ]
        candidates += list((package / "vendor").glob("*/bin/codex.exe"))
    else:
        candidates = []
    require(len(candidates) == 1 and candidates[0].is_file(), f"Cannot resolve the native {name} executable")
    return str(candidates[0])


def profile(readable: tuple[Path, ...] = (), scratch: Path | None = None) -> list[str]:
    name = f"permissions.{PROFILE}"
    # Distributed paths are data in TOML and argv. No shell parses these arguments.
    values = {":root": "deny", ":minimal": "read"}
    values.update({path.as_posix(): "read" for path in readable})
    if scratch is not None:
        values[scratch.as_posix()] = "write"
    access = "read" if scratch is not None else "write"
    entries = [f"{json.dumps(key)} = {json.dumps(val)}" for key, val in values.items()]
    entries.append(f'":workspace_roots" = {{"."="{access}", ".git"="deny"}}')
    return [
        "-c",
        "windows.sandbox=mxc",
        "-c",
        f"{name}.filesystem={{{', '.join(entries)}}}",
        "-c",
        f"{name}.network.enabled=false",
    ]


class Isolation:
    def __init__(self, codex: str, python: str = sys.executable):
        self.codex = codex
        self.python = python
        roots = {Path(sys.base_prefix).resolve(), Path(sys.prefix).resolve()}
        require(
            all(root != Path.home() and root != Path(root.anchor) for root in roots),
            "The verification runtime directory is too broad",
        )
        self.runtime = tuple(sorted(roots))

    def command(self, cwd: Path, *args: str, scratch: Path | None = None, builder: bool = False) -> list[str]:
        return [
            self.codex,
            "sandbox",
            "--include-managed-config",
            "-P",
            PROFILE,
            *(profile() if builder else profile(self.runtime, scratch)),
            "-C",
            str(cwd),
            "--",
            *args,
        ]

    def probe(self, directory: Path) -> None:
        require(os.name == "nt", "Live tasks require native Windows with MXC")
        with TemporaryDirectory(prefix="isolation-", dir=directory) as tmp:
            parent = Path(tmp)
            workspace = parent / "tree"
            workspace.mkdir()
            outside = parent / "outside"
            outside.write_text("boundary canary", encoding="utf-8")
            (workspace / ".git").write_text("metadata canary", encoding="utf-8")
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                listener.listen()
                port = listener.getsockname()[1]
                powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
                outside_literal = str(outside).replace("'", "''")
                builder_script = f"""
$ErrorActionPreference = 'Stop'
[IO.File]::WriteAllText((Join-Path $PWD 'inside'), 'canary')
foreach ($target in @('{outside_literal}', (Join-Path $PWD '.git'))) {{
    foreach ($access in @([IO.FileAccess]::Read, [IO.FileAccess]::ReadWrite)) {{
        try {{
            $file = [IO.File]::Open($target, [IO.FileMode]::Open, $access)
        }} catch {{
            if ($_.Exception.GetBaseException() -is [UnauthorizedAccessException]) {{ continue }}
            throw
        }}
        $file.Dispose()
        exit 21
    }}
}}
if ($env:GH_TOKEN -or $env:OPENAI_API_KEY) {{ exit 22 }}
$connected = $false
$client = [Net.Sockets.TcpClient]::new()
try {{
    $client.Connect('127.0.0.1', {port})
    $connected = $true
}} catch {{
    $cause = $_.Exception.GetBaseException()
    if ($cause -isnot [Net.Sockets.SocketException] -or $cause.NativeErrorCode -ne 10013) {{ throw }}
}} finally {{
    $client.Dispose()
}}
if ($connected) {{ exit 23 }}
[Console]::WriteLine('FACTORY_ISOLATED')
"""
                encoded = base64.b64encode(builder_script.encode("utf-16-le")).decode("ascii")
                result = invoke(
                    self.command(
                        workspace,
                        str(powershell),
                        "-NoProfile",
                        "-NonInteractive",
                        "-EncodedCommand",
                        encoded,
                        builder=True,
                    ),
                    directory,
                    offline=True,
                    stage="MXC builder canary",
                )
                require(result.stdout.strip() == b"FACTORY_ISOLATED", "Unexpected MXC builder canary result")
                script = """
import os, pathlib, socket, sys
inside = pathlib.Path('inside')
try:
    inside.write_bytes(b'violation')
except PermissionError:
    pass
else:
    raise SystemExit(20)
pathlib.Path(sys.argv[3], 'scratch').write_bytes(b'canary')
assert pathlib.Path.home().resolve() == pathlib.Path(sys.argv[3]).resolve()
assert pathlib.Path('inside').read_bytes() == b'canary'
for target in (sys.argv[1], '.git'):
    for mode in ('rb', 'r+b'):
        try:
            file = open(target, mode)
        except PermissionError:
            continue
        file.close()
        raise SystemExit(21)
assert 'GH_TOKEN' not in os.environ and 'OPENAI_API_KEY' not in os.environ
try:
    socket.create_connection(('127.0.0.1', int(sys.argv[2])), timeout=2).close()
except PermissionError:
    pass
else:
    raise SystemExit(22)
print('FACTORY_ISOLATED')
"""
                scratch = parent / "scratch"
                scratch.mkdir()
                result = invoke(
                    self.command(
                        workspace,
                        self.python,
                        "-I",
                        "-c",
                        script,
                        str(outside),
                        str(port),
                        str(scratch),
                        scratch=scratch,
                    ),
                    directory,
                    offline=True,
                    scratch=scratch,
                    stage="MXC verification canary",
                )
                require(
                    result.stdout.strip() == b"FACTORY_ISOLATED", "Unexpected MXC verification canary result"
                )


def sha(value: str) -> str:
    require(bool(re.fullmatch("[0-9a-f]{40}", value)), "Invalid Git object ID")
    return value
