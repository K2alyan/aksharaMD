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

Run from the trusted bootstrap in PowerShell 7 with the approved CPython
3.12.2 executable and a reviewed prefilled uv cache. Obtain missing
artifacts under separate provisioning approval.

~~~powershell
$python = (Get-Command python.exe -CommandType Application).Source
& $python --version
$env:UV_PROJECT_ENVIRONMENT = Join-Path $env:LOCALAPPDATA 'AksharaMD/factory-deployment-venv'
$cache = Read-Host 'Path to approved uv cache'
uv sync --locked --offline --python $python --dry-run --extra dev --extra index --extra ocr --cache-dir $cache
uv sync --locked --offline --python $python --extra dev --extra index --extra ocr --cache-dir $cache
$factoryPython = Join-Path $env:UV_PROJECT_ENVIRONMENT 'Scripts/python.exe'
uv pip check --python $factoryPython
& $factoryPython -m factory doctor
& $factoryPython -m factory models
~~~

Run the complete inventory and untraced performance gate with that
interpreter before requesting deployment sign-off. Keep the original
environment until the replacement is approved.
