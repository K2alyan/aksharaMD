# Test baseline reconciliation and governance

## What the 192 and 164 counts measured

| Report | Exact selection | Observed result |
| --- | --- | --- |
| Step 8 | `python -m pytest tests/test_factory.py tests/test_cli.py tests/test_compiler.py -o addopts= -q --tb=short` | 192 passed. This included the CLI/compiler fast pair. |
| Phase 3 readiness | `python -m pytest tests/test_factory.py tests/test_factory_workflow.py -o addopts= -q --tb=short` | 164 passed. The new workflow module contributed 14 end-to-end scenarios. |
| Phase 3 fast pair | `python -m pytest tests/test_cli.py tests/test_compiler.py -o addopts= -q --tb=short` | 42 passed. Current collection independently reproduces 20 CLI plus 22 compiler cases. |

The evidence accounts for the difference as 192 minus 42 product cases plus
14 workflow cases. Under the readiness selection the 42 product cases were
excluded by the command's file arguments. The previous commands both cleared
repository `addopts` explicitly and supplied the same output and traceback
options. Neither reported skipped or deselected tests in its selected scope.

The factory files were local bootstrap additions. Git history cannot recover
their exact historical node IDs, parametrizations or dirty working-tree SHAs.
The conversation retained commands and counts rather than two historical
pytest collection manifests. The current base commit is
`eb6ef001d5cb74ab8dba265d71df5a22bdafcf2f`. Comparison against the present
bootstrap collection accounts for the scope change. Individual historical
renames or equivalent consolidations cannot be verified from aggregate
counts. No evidence of accidental test removal was found. The three PDF
tests now write via pytest's `tmp_path`. Their fixture selection, node IDs,
assertions, and skip conditions were preserved.

## Version-controlled baseline

`test-baseline.json` records the repository base SHA, a fingerprint of the
working source, Python and tool versions, the command, every collected pytest
node ID, and source fingerprints for discovery inputs and test ASTs. The
manifest has six independently queryable views. The five member groups are
factory unit, factory integration, product, science, and cybersecurity.
Release is their union. Classification uses test file paths so the mapping is
reproducible. Factory unit includes the long-standing `test_factory.py`
file, which contains a mix of unit and component tests. The separate
workflow file is the real-Git end-to-end cohort.

| Baseline view | Collected |
| --- | ---: |
| Factory unit and component | 160 |
| Factory end-to-end | 14 |
| AksharaMD product | 3,104 |
| Science and benchmarks | 472 |
| Cybersecurity and adversarial | 185 |
| Complete release | 3,935 |

The inventory command can also record execution results per node, including
setup/call/teardown duration, and per-module coverage. Collection-only
inventory has no executed outcomes. Treat its zero counters as unknown
rather than evidence of a successful release. Use a matched environment for
coverage and expected-skip comparisons across platforms.

```powershell
$inventory = Join-Path $env:TEMP 'aksharamd-inventory.json'
$coverage = Join-Path $env:TEMP 'aksharamd-coverage.json'
python -m factory tests inventory --output $inventory
python -m factory tests report --inventory $inventory
python -m factory tests compare --inventory $inventory --suite cybersecurity
python -m factory tests inventory --run --coverage $coverage --output $inventory
python -m factory tests compare --inventory $inventory --require-run
```

Use the inventory on the trusted checkout. The task verifier continues to run
candidate product tests in offline MXC. Before starting a task check, it reads
the maintained controller baseline and compares the candidate checkout's
discovery policy and existing tests. This blocks removed or rewritten
assertions and changed fixtures or skip markers, while permitting added test
functions. It is a conservative structural guard, and it does not establish
semantic equivalence or guarantee that a new test is useful.

Changing protected tests or coverage policy requires independently reviewed
maintainer justification. After a successful full execution with coverage,
run `python -m factory tests baseline --inventory $inventory --reason '…'`
as the maintainer. Review removed IDs, waived behavior, new test evidence,
and the inventory environment before committing an intentional baseline
change. The command records the declared rationale and prior baseline digest.
It is local governance. Enforcement of approval identity on GitHub belongs
in branch and review settings.

Future release approval should require `tests compare --require-run` and the
existing CI and independent review. It should evaluate coverage and outcomes
by behavior, rather than use a test-count target. A smaller set can be
approved if its revised traceability proves equivalent protection. The
factory has no automatic release path.

## Requirements-to-test traceability

| Requirement | Regression evidence |
| --- | --- |
| Eligibility, stale snapshots, and protected branch handling | `tests/test_factory_workflow.py::test_factory_workflow_with_real_git` scenarios `stale_issue`, `unprotected`, and `rewritten_remote`. |
| Exact reviewed Git tree and no publication on invalid or stale review | Real-Git scenarios `success`, `changed_worktree`, `invalid_review`, and `correction_limit`. |
| Verification failures block writes | Real-Git `verification_failure` scenario and `tests/test_factory_baseline.py::test_verifier_stops_before_running_a_weakened_candidate`. |
| Credential, binary and unexpected-directory handling | Real-Git `credential`, `binary`, and `sensitive_path` scenarios. |
| Durable PR recovery and CI outcomes | Real-Git `interrupted_post`, `cancelled_ci`, `failed_ci`, and `success` scenarios with unavailable and pending polls. |
| Process isolation and bounded reviewer input | `factory doctor` on the Windows host, `test_claude_print_adapter_uses_no_tools_and_sends_diff_in_stdin`, `test_claude_blocks_over_budget_without_transmitting`, and the file-backed stdin test. |
| Test removals, changed discovery, changed assertions, and outcome or coverage regressions | `tests/test_factory_baseline.py` guards, comparison, and reporter tests. |
| Product ingestion and parser isolation | `tests/test_cli.py`, `tests/test_compiler.py`, `tests/test_compiler_isolation.py`, and `tests/test_security.py`. |
| Scientific evidence and frozen methodology | `tests/test_verify_study_freeze.py`, `tests/test_eval_v1.py`, and `tests/test_track_c_metrics.py`. |
| PDF image placement and backwards compatibility | `tests/test_parsers/test_pdf_image_bbox_metadata.py`. |
| Exact mandatory test IDs and outcomes | `test_mandatory_report_requires_every_parameter_and_outcome` and `test_additions_cannot_replace_approved_cases`. |
| Baseline output aliases and non-Python fixture bytes | `test_coverage_cannot_alias_trusted_baseline` and `test_dirty_non_python_fixture_invalidates_source_fingerprint`. |
| Effective protection and stopped publication recovery | `test_protected_flag_is_insufficient` and `test_failed_publication_can_release_reservation_only_after_remote_absence`. |
| Concurrent Windows review inputs | `test_concurrent_file_input_preserves_empty_control_directory`. |
| Untraced latency and isolated recovery | `test_latency_evidence_requires_all_untraced_samples` and `test_snapshot_restores_knowledge_and_ledger_separately`. |

Release comparison and baseline replacement require full coverage evidence
and a separate untraced latency receipt. The covered test retains the
100-page correctness assertion. The untraced step warms the same workload
once and requires each of ten measurements to stay below 50 ms. Each
inventory run uses a new coverage output path outside the checkout.
Release evidence includes tracked fixture bytes and the Git base SHA.

For live verification, previously approved IDs must appear in fresh MXC
collection and all collected cases must appear once in the run report.
Additional cases must pass. A recorded approved skip or expected failure
has to match the exact case. The controller verifies the patch and staged
Git tree before and after the mandatory checks, then seals the same tree.
