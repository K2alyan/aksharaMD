# AksharaMD agent instructions

These instructions apply to all coding agents working in this repository.

## Product and engineering principles
- Preserve AksharaMD's evidence-first posture. Do not describe heuristic readiness as calibrated confidence, semantic correctness, or proof of safe ingestion.
- Treat extraction provenance, assessment disposition, readiness bands, and evaluation claims according to the existing documentation and tests.
- Read the relevant architecture decision records and evaluation-claims documentation before changing those areas.
- Prefer the smallest complete change. Do not perform unrelated refactors.

## Required task workflow
1. Read the linked GitHub issue completely and convert it into explicit acceptance criteria.
2. Inspect relevant implementation and tests before editing.
3. Create or use a task-specific branch/worktree. Never work on `main`.
4. Add or update regression tests for behavior changes.
5. Run the narrowest relevant tests, then the repository fast checks.
6. Review the final diff for scope, correctness, security, and documentation impact.
7. Commit and push only the task branch, then open a draft PR.
8. Report exact commands and outcomes. Never claim a check passed unless it actually ran and passed.

## Existing repository checks
Use the repository's current `uv` environment and workflow definitions as the source of truth. At minimum, the contributor guide documents:

```powershell
ruff check aksharamd/ tests/
mypy aksharamd/ --ignore-missing-imports --no-error-summary
python -m pytest tests/test_cli.py tests/test_compiler.py -q --tb=short
bandit -r aksharamd/ -ll -q
```

Do not replace or weaken CI checks to make a task pass.

## Safety boundaries
- Never merge a pull request.
- Never push to `main`, force-push, delete branches, alter branch protection, change repository secrets/settings, publish releases, or deploy.
- Never modify tests merely to hide a product defect. If an acceptance criterion conflicts with existing documented behavior, explain the conflict.
- Do not access, print, copy, or commit credentials, tokens, `.env` files, or local agent-auth directories.
- Do not run destructive commands or alter user data.
- Stop and report when the task requires a product decision, ambiguous behavior, a security exception, or a breaking public API change.

## AksharaMD-specific caution
The README explicitly distinguishes the legacy AI Readiness Score from evidence that meaning survived conversion. Preserve that distinction in code, tests, docs, examples, and PR descriptions.
