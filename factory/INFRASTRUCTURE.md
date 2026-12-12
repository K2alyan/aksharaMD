# Host inventory and tool proposal

This inventory covers the repository, the active Windows Python, executables on
`PATH`, and integrations visible to this session. A tool absent from these
surfaces may exist elsewhere on the host. No global configuration, agent
authentication directory, or unrelated project was inspected.

The host reported 20 logical CPUs, 31.7 GiB of RAM, and 269.2 GiB free on
the workspace volume. These are observations rather than allocations.

| Tool | Observed installation | Purpose, compatibility, and relative cost | License and decision |
| --- | --- | --- | --- |
| Graphify | 0.9.14. No `graphify-out` directory or tracked graph artifacts found in this checkout | Cross-language graph and navigation. Windows CLI works. Full semantic indexing can consume substantial time and provider tokens | Apache-2.0. Optional, benchmark against local indexing. [Upstream](https://github.com/Graphify-Labs/graphify) |
| RTK | Absent from `PATH` | Command-output filtering. Windows and Linux binaries are available upstream. Low local work, with the cost of validating adapters against exact exits and full evidence | Apache-2.0. Optional. [Upstream](https://github.com/rtk-ai/rtk) |
| ripgrep | 16.0.0 with PCRE2 | Fast text and file discovery. Native Windows and Linux. Low cost | MIT or Unlicense. Essential for discovery. [Upstream](https://github.com/BurntSushi/ripgrep) |
| ast-grep | `ast-grep` and `sg` absent from `PATH` | Structural, multi-language queries. Tree-sitter setup and language support add maintenance. Low to moderate processing cost | MIT. Optional for structural queries beyond Python. [Upstream](https://github.com/ast-grep/ast-grep) |
| Python AST | Python 3.12.2, parse probe passed | Syntax trees and regression fingerprints without importing target files. Native Windows and Linux. Low cost | PSF-2.0. Essential. [Python license](https://docs.python.org/3/license.html) |
| jq | 1.8.1 | JSON filtering. Native Windows and Linux. Low cost | MIT. Optional where Python or `gh --jq` already covers the query. [Upstream](https://github.com/jqlang/jq) |
| uv | 0.11.24 | Python dependency lock, portable env and offline lock checks. Low command overhead; cache scales with optional extras | MIT or Apache-2.0. Essential. [Upstream](https://github.com/astral-sh/uv) |
| Python verification tools | Ruff 0.15.11, mypy 2.2.0, Bandit 1.9.4, pytest 9.0.3, pytest-cov 7.1.0, coverage 7.13.5 | Existing verification stack on Windows and CI. First-pass typing and full suites are the expensive stages | MIT for Ruff, mypy, pytest, pytest-cov. Apache-2.0 for Bandit and coverage. Essential. [Ruff](https://github.com/astral-sh/ruff) [mypy](https://github.com/python/mypy) [Bandit](https://github.com/PyCQA/bandit) [pytest](https://github.com/pytest-dev/pytest) [pytest-cov](https://github.com/pytest-dev/pytest-cov) [coverage](https://github.com/nedbat/coveragepy) |
| SQLite / FTS5 | SQLite 3.43.1 via Python. FTS5 virtual-table creation passed. Standalone CLI absent | Durable state and local lexical retrieval. Cross-platform database format. Low disk and memory at this scale | Public domain. Essential. [SQLite copyright](https://www.sqlite.org/copyright.html) [FTS5](https://www.sqlite.org/fts5.html) |
| Hypothesis | Absent in active Python | Property-based, deterministic regression generation. Windows and Linux. Cost governed by example count and test duration | MPL-2.0. Recommended as a proposed dev-only extra if a scoped parser/property plan needs it. [Upstream](https://github.com/HypothesisWorks/hypothesis) |
| pip-audit | Absent from active Python and `PATH`. Prior disposable tool ran successfully enough to produce findings | Python advisory reporting. Network or preloaded advisory data, lock export and bounded concurrency | Apache-2.0. Essential in dependency and release checks. Prefer the existing CI tool. [Upstream](https://github.com/pypa/pip-audit) |
| Gitleaks | Absent from `PATH` | Dedicated secret scanning with local redacted reports. Windows/Linux binaries; Git history scanning costs more than diff scanning | MIT. Recommended for a separately approved release/security lane. [Upstream](https://github.com/gitleaks/gitleaks) |
| Semgrep | Absent from `PATH` and active Python | Rule-based source analysis. Evaluate native Windows feature parity or use a Linux runner. Cost depends on rules and dataflow | LGPL-2.1 engine. Rules and hosted features have separate terms. Optional while Bandit and CodeQL cover present needs. [Upstream](https://github.com/semgrep/semgrep) |
| CodeQL | CLI absent from `PATH`. GitHub Actions pins v4.38.3 | Semantic analysis via the existing GitHub workflow. Database creation is comparatively CPU and disk intensive | Query sources MIT. CLI and service use separate terms. Release-only on this host; retain existing CI. [Queries](https://github.com/github/codeql) [Terms](https://github.com/github/codeql-cli-binaries/blob/main/LICENSE.md) |
| OSV-Scanner | Absent from `PATH` | Cross-ecosystem audit and alternate advisory source. Windows/Linux binaries; advisory lookups need network or mirrors | Apache-2.0. Optional as an independent release cross-check, not a second Python hot-path scanner. [Upstream](https://github.com/google/osv-scanner) |
| CycloneDX | `cyclonedx-py` and `cyclonedx-bom` absent | SBOM for release provenance. Run on resolved platform-specific environments. Low to moderate size | Python generator Apache-2.0. Release-only. [Upstream](https://github.com/CycloneDX/cyclonedx-python) |
| Docker | CLI absent from `PATH` | Reproducible Linux packaging and optional integration runs. Needs engine, images and significant disk/RAM | Engine Apache-2.0, Desktop subscription terms separate. Optional and deferred. [Engine](https://github.com/moby/moby) [Desktop terms](https://docs.docker.com/subscription/desktop-license/) |
| WSL 2 | WSL 2.6.1.0, kernel 6.6.87.2-1. No installed distro | Potential Linux dev and test environment. Distro, packages, storage, and isolation policy required | WSL project MIT and Linux kernel GPL-2.0-only, with component-specific terms. Optional and deferred. [WSL](https://github.com/microsoft/WSL) |
| Linux fuzz-testing | No local WSL distro, `clang`, `cargo`, or Python Atheris detected | Use deterministic bounded parser invariants first. Native fuzz instrumentation requires an approved Linux runner, explicit CPU/time/storage caps, and synthetic/public fixtures | Atheris Apache-2.0. Release-only proposal. [Upstream](https://github.com/google/atheris) |
| psutil | 7.2.2 | Local process/RAM measurements and peak-memory experiments, cross-platform, low overhead | BSD-3-Clause. Recommended for diagnostics, optional for factory runtime. [Upstream](https://github.com/giampaolo/psutil) |
| Rich | 15.0.0 | Local operator display, cross-platform, low overhead | MIT. Optional for presentation. [Upstream](https://github.com/Textualize/rich) |
| DuckDB | Absent in active Python | Columnar artifact or Parquet analysis. Windows/Linux. RAM scales with query | MIT. Optional after SQLite hits a measured analytics limit. [Upstream](https://github.com/duckdb/duckdb) |

Codex 0.174.0 and Claude Code 2.1.117 use separate provider subscriptions. The
factory disables agent hooks, MCP, and tool integrations on review launches
and uses an empty control directory. The interactive session exposes workflow
skills including architecture, design, test, review, task planning, and issue
coordination. It also exposes GitHub and interactive connectors for workspace
content, document control, Figma, and Sites. An AksharaMD product MCP server
exists in source. Individual connector authentication was not interrogated.
Connector availability does not imply factory approval or
global enablement. Global hooks, agent settings, and other workspaces were
outside the inventory boundary. Git reports a configured hook path outside
this checkout. Its hook programs were not inspected. Factory Git launches
override the hook path with an empty controlled directory.

## Installation proposal for maintainer approval

1. Keep the Windows essential stack. Record selected host binary hashes and
   lock Python tools through reviewed manifests. Capture cold and warm check
   durations and resource peaks with existing facilities before adding tools.
2. Pilot Python AST, FTS5, and ripgrep together using a scoped worktree. Compare
   measured retrieval against already-installed Graphify, without its install
   command, hooks, remote exports or global config writes. Defer RTK and
   ast-grep unless retrieval or output-size measurements justify them.
3. Approve a per-project Hypothesis dev-extra trial after selecting specific
   invariants. Keep fixed seeds or saved examples and strict deadlines. Use the
   existing audit and CodeQL CI. Evaluate Gitleaks with redacted output before
   adding an overlapping package or secrets scanner.
4. Approve platform-specific SBOM output and any Linux runner separately. Use
   explicit download source, artifact digest, version, license, resource budget,
   rollback location, and offline re-use. Preserve Windows MXC as a separate
   verified boundary. No new host installations were made.
