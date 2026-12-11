# Windows deployment approval

The verification host ran Windows 11 build 26300, AMD64, CPython 3.12.2
and SQLite 3.43.1 with FTS5. Required host tools are PowerShell 7.7.0,
Git 2.50.1.windows.1, GitHub CLI 2.92.0, uv 0.11.24, Codex CLI 0.174.0,
Claude Code 2.1.117 and the verified MXC adapter. Ripgrep 16.0.0 was used
for discovery. Source replacement installers from their publishers and
record version and digest before provisioning. Installer provenance was
not reconstructed from existing binaries.

The successful workstation setup used pytest 9.0.3, pytest-cov 7.1.0,
coverage 7.13.5, pytest-mock 3.15.1, Ruff 0.15.11, mypy 2.2.0, Bandit 1.9.4
and cryptography 48.0.0. The private environment inventory records the
current installed distribution set. The workstation differs from the
proposed lock, including coverage, Ruff, mypy and cryptography. Evidence
from the workstation does not certify a fresh locked deployment.

The exact manifests are [toolchain.toml](toolchain.toml),
[pyproject.toml](../pyproject.toml), [uv.lock](../uv.lock) and
[CI workflow](../.github/workflows/ci.yml). The lock SHA-256 is
9008d6ba2be72a349e591976769bb758121887ef2a5249d0f66bcc937db7f0b6.
It contains 250 package records, sources registry artifacts from PyPI,
and lists SHA-256 hashes for all locked artifacts. A Windows dev, index,
and OCR dry-run selected 175 installations and reported that downloads
would be needed with a fresh cache. No environment was installed.
Provision the approved cached embedding model and separately approved
native OCR utilities if the profile requires them. Model weights and
redistribution rights are outside the dependency lock.

AST/FTS5, scoped context, SQLite, encrypted backups, tool-disabled review
and cooldowns are implemented. Graphify is installed and supports an
optional local import. RTK evaluation, hard provider token quotas and
Linux/macOS execution isolation are proposed or partially implemented.
[Infrastructure inventory](INFRASTRUCTURE.md)

## Commands after explicit approval

Run from the trusted bootstrap in PowerShell 7 with the approved patched
CPython 3.12 executable and a reviewed prefilled uv cache. Obtain missing
artifacts under separate provisioning approval.

~~~powershell
$python = Read-Host 'Path to the approved patched CPython 3.12 executable'
& $python --version
$env:UV_PROJECT_ENVIRONMENT = Join-Path $env:LOCALAPPDATA 'AksharaMD/factory-deployment-venv'
$cache = Read-Host 'Path to approved uv cache'
uv sync --locked --offline --python $python --dry-run --extra dev --extra index --extra ocr --cache-dir $cache
uv sync --locked --offline --python $python --extra dev --extra index --extra ocr --cache-dir $cache
$factoryPython = Join-Path $env:UV_PROJECT_ENVIRONMENT 'Scripts/python.exe'
uv pip check --python $factoryPython
& $factoryPython -m factory core-check
& $factoryPython -m factory doctor
& $factoryPython -m factory models
~~~

Run the complete inventory and untraced performance gate with that
interpreter before requesting deployment sign-off. Keep the original
environment until the replacement is approved.

## Initial core factory deployment

Use a dedicated, approved patched Windows Python 3.12 environment with
only the locked `dev`, `index`, and `ocr` extras. Python 3.11 remains
supported by AksharaMD and its compatibility checks. Use a maintained 3.11
patch release for those checks so the lock selects the patched Soup Sieve
branch. The factory controller still requires Windows and Python 3.12+.

Run `python -m factory core-check` in the exact controller environment.
The check and factory startup refuse any installed or importable Marker,
Indra, or Surya package. Keep their environments and model directories
outside the trusted runtime and worker-accessible roots. Direct imports
of the deferred adapters into the approved core environment must fail.
The existing non-vision extraction routes remain available.

The index exception is a separate security decision. The proposed scope
is application-owned, single-tenant embedded indexes. The maintainer
accepted that scope for CVE-2026-45829, CVE-2026-45830, CVE-2026-45831,
and CVE-2026-45833 through 2027-01-07 at 21:42:22 UTC. The permanent
approval record identifies the locked runtime, package and evidence.

Task execution checks the Windows AMD64 CPython 3.12.16 virtual
environment, ChromaDB 1.5.9, the approved lock digest, and the complete
approved installed package name and version inventory. Keep the
controller clock synchronized. The cutoff rejects new execution,
limits worker timeouts, and closes supervised Windows process trees
when the UTC deadline is detected. Stop and recovery use existing safe
boundaries. Automatic extension is prohibited.

The controller and its isolated workers are the approved execution paths.
Standalone servers, remote connections, multi-tenant deployments,
untrusted database imports, and unmanaged index sharing are prohibited.
Keep application-owned index data outside worker-accessible directories.
Keep the controller environment private to the authorized operator.
These access restrictions also apply to direct use of the interpreter
or package tools outside the factory entry point.

### Deferred product workstream — optional Marker vision

Preserve the optional product extras and source, the public asset
manifest, and the synthetic MXC cache-isolation evidence. Reopen this
workstream only for a separately approved vision profile. It includes
model license decisions, trusted provisioning of immutable assets,
isolation of the real Marker worker and selected inference backend, and
real offline extraction goldens. None of these tasks is a prerequisite
for the scoped core factory deployment.
