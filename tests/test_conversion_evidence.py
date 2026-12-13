"""Construct only regional-operations controls. Pins live outside the delivered bundle."""

from __future__ import annotations

import hashlib
import json
import platform
import shutil
from copy import deepcopy

import pytest

from aksharamd import __version__
from benchmarks.conversion_fidelity import evidence as ev
from benchmarks.conversion_fidelity.__main__ import ARTIFACTS, run
from benchmarks.conversion_fidelity.checks import evaluate
from benchmarks.conversion_fidelity.fixture import pymupdf, write_source


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(obj):
    return json.dumps(obj, sort_keys=True).encode()


def inventory(folder):
    return {
        p: {"size": len(data), "sha256": sha(data)} for p in ev.FILES for data in [(folder / p).read_bytes()]
    }


@pytest.fixture(scope="module")
def replay(tmp_path_factory):
    root = tmp_path_factory.mktemp("synthetic")
    write_source(root / "reference.pdf")
    method = {
        "fixture": "regional-operations-v1",
        "compiler_entry_point": "aksharamd.compiler.Compiler.compile",
        "compiler_options": {"safe_mode": True},
        "aksharamd_version": __version__,
        "pymupdf_version": pymupdf.VersionBind,
        "python_version": platform.python_version(),
        "parser_name": "pdf_parser",
        "parser_version": None,
        "parser_configuration_id": None,
    }
    identity = dict(
        source_sha256=sha((root / "reference.pdf").read_bytes()),
        code_sha256=sha(b"synthetic-revision"),
        environment_sha256=sha(b"synthetic-env"),
        method_sha256=ev.method_digest(method),
    )
    study = encode(
        dict(
            schema_version=1,
            study_id="S1",
            case="regional-operations",
            claim="synthetic-consistency",
            slots=["A"],
            protocol_sha256=sha(b"protocol"),
            frozen_utc="2026-01-01T00:00:00Z",
            **identity,
        )
    )
    first = dict(
        schema_version=1,
        slot="A",
        attempt="A",
        retry_of=None,
        study_sha256=sha(study),
        custodian="synthetic-control",
        started_utc="2026-01-01T00:00:01Z",
        **identity,
    )
    second = dict(first, attempt="B", retry_of="A", started_utc="2026-01-01T00:00:03Z")
    openings = {"A": encode(first), "B": encode(second)}
    pinned = {a: sha(o) for a, o in openings.items()}
    cost = {"usd_micros": None, "receipt_sha256": None, "reason": "No measurement"}
    interrupted = dict(
        attempt="A",
        state="interrupted",
        opening_sha256=pinned["A"],
        ended_utc="2026-01-01T00:00:02Z",
        failure_stage="compile",
        cost=cost,
        files={},
    )
    full = root / "delivery"
    report = run(full)
    assert report["status"] == "pass"
    assert report["provenance"]["capture_id"] == identity["source_sha256"]
    bundle = root / "projection"
    (bundle / "converted").mkdir(parents=True)
    for name in ev.FILES:
        shutil.copyfile(full / name, bundle / name)
    reported = dict(
        attempt="B",
        state="reported",
        opening_sha256=pinned["B"],
        ended_utc="2026-01-01T00:00:04Z",
        failure_stage=None,
        cost=cost,
        files=inventory(bundle),
    )
    index = encode(dict(schema_version=1, study_sha256=sha(study), closures=[interrupted, reported]))
    return study, openings, index, bundle, ev.Pins(sha(study), pinned, sha(index))


@pytest.fixture
def case(replay, tmp_path):
    study, openings, index, bundle, pins = replay
    copy = shutil.copytree(bundle, tmp_path / "projection")
    return dict(study=study, openings=openings.copy(), index=index, bundles={"B": copy}, pins=deepcopy(pins))


def replace_index(case, index):
    case["index"] = encode(index)
    old = case["pins"]
    case["pins"] = ev.Pins(old.study, old.openings, sha(case["index"]))


def reseal(case, report):
    """Deliberately re-pin a bad closure to exercise checks beyond hash agreement."""
    folder = case["bundles"]["B"]
    (folder / "report.json").write_bytes(encode(report))
    index = json.loads(case["index"])
    index["closures"][1]["files"] = inventory(folder)
    replace_index(case, index)


def test_native_v1_keeps_interruption_and_unknown_costs(case):
    result = ev.verify(**case)
    assert result["outcomes"] == {"A": "interrupted", "B": "pass"}
    assert result["slots"] == ["A"]
    assert result["unknown_costs"] == ["A", "B"]
    assert not result["savings_supported"]
    assert result["scope"] == "synthetic-consistency"


def test_wrong_unit_is_valid_negative_only_with_honest_report(case):
    folder = case["bundles"]["B"]
    report = json.loads((folder / "report.json").read_bytes())
    md = folder / ARTIFACTS["converted_markdown"]
    md.write_bytes(md.read_bytes().replace(b"USD", b"EUR", 1))
    report["artifacts"]["converted_markdown"]["sha256"] = sha(md.read_bytes())
    reseal(case, report)
    with pytest.raises(ValueError, match="checks"):
        ev.verify(**case)
    checks, failures = evaluate(md, folder / ARTIFACTS["converted_json"])
    assert not failures and any(c["status"] == "mismatch" for c in checks)
    report.update(status="fail", checks=checks)
    reseal(case, report)
    assert ev.verify(**case)["outcomes"]["B"] == "fail"


@pytest.mark.parametrize("name", sorted(ev.FILES))
def test_one_changed_byte_or_missing_file(case, name):
    path = case["bundles"]["B"] / name
    data = path.read_bytes()
    path.write_bytes(bytes([data[0] ^ 1]) + data[1:])
    with pytest.raises(ValueError, match="changed"):
        ev.verify(**case)
    path.unlink()
    with pytest.raises(ValueError, match="missing"):
        ev.verify(**case)


def test_rewritten_local_index_is_not_an_anchor(case):
    case["index"] += b" "
    with pytest.raises(ValueError, match="unbound"):
        ev.verify(**case)
    case["index"] = encode(json.loads(case["index"]) | {"index_sha256": sha(case["index"])})
    with pytest.raises(ValueError):
        ev.verify(**case)


@pytest.mark.parametrize(
    "change", ["missing", "duplicate", "torn", "zero", "version", "self", "extra", "size", "orphan"]
)
def test_fail_closed_index(case, change):
    index = json.loads(case["index"])
    first, last = index["closures"]
    if change == "missing":
        del case["openings"]["A"]
    elif change == "duplicate":
        index["closures"].append(last)
    elif change == "torn":
        last["opening_sha256"] = first["opening_sha256"]
    elif change == "zero":
        last["cost"]["usd_micros"] = 0
    elif change == "version":
        index["schema_version"] = True
    elif change == "self":
        index["index_sha256"] = sha(case["index"])
    elif change == "extra":
        last["files"]["../source.pdf"] = last["files"]["source.pdf"]
    elif change == "size":
        last["files"]["report.json"]["size"] += 1
    else:
        del case["openings"]["A"]
        del case["pins"].openings["A"]
        index["closures"].pop(0)
    replace_index(case, index)
    with pytest.raises(ValueError):
        ev.verify(**case)


@pytest.mark.parametrize(
    "field",
    [
        "source_sha256",
        "method_sha256",
        "code_sha256",
        "study_sha256",
        "environment_sha256",
        "retry_of",
        "started_utc",
    ],
)
def test_opening_cannot_contradict_frozen_study_or_parent(case, field):
    second = json.loads(case["openings"]["B"])
    second[field] = {"retry_of": "B", "started_utc": "2026-01-01T00:00:01Z"}.get(field, sha(b"other"))
    raw = encode(second)
    case["openings"]["B"] = raw
    case["pins"].openings["B"] = sha(raw)
    index = json.loads(case["index"])
    index["closures"][1]["opening_sha256"] = sha(raw)
    replace_index(case, index)
    with pytest.raises(ValueError):
        ev.verify(**case)


@pytest.mark.parametrize(
    "change",
    [
        "empty",
        "duplicate",
        "spoof",
        "traversal",
        "runtime",
        "capture",
        "version",
        "scope",
        "oversize-grid",
        "manifest",
        "extra",
        "failure",
    ],
)
def test_bad_content_even_under_matching_digests(case, change):
    folder = case["bundles"]["B"]
    report = json.loads((folder / "report.json").read_bytes())
    if change == "empty":
        report["checks"] = []
    elif change == "duplicate":
        report["checks"][1] = report["checks"][0]
    elif change == "spoof":
        report["checks"][0]["candidate_locations"] = [False]
    elif change == "traversal":
        report["artifacts"]["source_pdf"]["path"] = "../source.pdf"
    elif change == "runtime":
        report["provenance"]["python_version"] = "0.1"
    elif change == "capture":
        report["provenance"]["capture_id"] = sha(b"other")
    elif change == "version":
        report["schema_version"] = 2
    elif change == "scope":
        report["scope"] = "global"
    elif change == "extra":
        (folder / "unlisted").write_bytes(b"extra")
    elif change == "failure":
        report["failures"] = ["failed"]
    else:
        name = "compiler_manifest" if change == "manifest" else "converted_json"
        path = folder / ARTIFACTS[name]
        data = json.loads(path.read_bytes())
        if change == "manifest":
            data["capture_id"] = sha(b"other")
        else:
            next(b for b in data["blocks"] if b["type"] == "table")["table_data"]["row_count"] = 10**9
        path.write_bytes(encode(data))
        report["artifacts"][name]["sha256"] = sha(path.read_bytes())
    reseal(case, report)
    with pytest.raises(ValueError):
        ev.verify(**case)


def test_nested_duplicate_key(case):
    raw = case["index"].replace(b'"cost":', b'"cost":null,"cost":', 1)
    case["index"] = raw
    pins = case["pins"]
    case["pins"] = ev.Pins(pins.study, pins.openings, sha(raw))
    with pytest.raises(ValueError, match="duplicate"):
        ev.verify(**case)


def test_hardlink(case, tmp_path):
    (tmp_path / "alias").hardlink_to(case["bundles"]["B"] / "source.pdf")
    with pytest.raises(ValueError, match="linked"):
        ev.verify(**case)


def test_linked_directory(case, tmp_path):
    converted = case["bundles"]["B"] / "converted"
    original = converted.rename(tmp_path / "other")
    try:
        converted.symlink_to(original, target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation unavailable")
    with pytest.raises(ValueError):
        ev.verify(**case)


def test_non_reporting_only(case):
    del case["openings"]["B"]
    del case["pins"].openings["B"]
    case["bundles"].clear()
    index = json.loads(case["index"])
    index["closures"].pop()
    index["closures"][0]["state"] = "preflight-failed"
    replace_index(case, index)
    assert ev.verify(**case)["outcomes"] == {"A": "preflight-failed"}


@pytest.mark.parametrize("end, valid", [("03.000001", True), ("03.000000", False), ("02.999999", False)])
def test_subsecond_order(case, end, valid):
    index = json.loads(case["index"])
    index["closures"][1]["ended_utc"] = f"2026-01-01T00:00:{end}Z"
    replace_index(case, index)
    if valid:
        assert ev.verify(**case)["outcomes"]["B"] == "pass"
    else:
        with pytest.raises(ValueError, match="chronology"):
            ev.verify(**case)


def test_separate_preopening_pin(case):
    case["pins"].openings["B"] = sha(b"different opening at freeze")
    with pytest.raises(ValueError, match="unbound"):
        ev.verify(**case)


def test_zero_requires_receipt_and_cannot_clear_savings(case):
    index = json.loads(case["index"])
    index["closures"][0]["cost"].update(usd_micros=0, receipt_sha256=sha(b"control"), reason="No charge")
    replace_index(case, index)
    result = ev.verify(**case)
    assert result["unknown_costs"] == ["B"]
    assert result["savings_supported"] is False


def test_matching_truncated_evaluator_is_not_a_roster(case, monkeypatch):
    folder = case["bundles"]["B"]
    report = json.loads((folder / "report.json").read_bytes())
    report["checks"].pop()
    monkeypatch.setattr(ev, "evaluate", lambda *a, **kw: (report["checks"], []))
    reseal(case, report)
    with pytest.raises(ValueError, match="checks"):
        ev.verify(**case)


def test_boolean_page_cannot_verify_integer(case):
    folder = case["bundles"]["B"]
    report = json.loads((folder / "report.json").read_bytes())
    path = folder / ARTIFACTS["converted_json"]
    data = json.loads(path.read_bytes())
    next(b for b in data["blocks"] if b["type"] == "table" and b["page"] == 1)["page"] = True
    path.write_bytes(encode(data))
    report["artifacts"]["converted_json"]["sha256"] = sha(path.read_bytes())
    checks, failures = evaluate(folder / ARTIFACTS["converted_markdown"], path)
    report.update(checks=checks, failures=failures)
    reseal(case, report)
    with pytest.raises(ValueError, match="page"):
        ev.verify(**case)


def test_altered_baseline_even_when_rehashed(case):
    folder = case["bundles"]["B"]
    report = json.loads((folder / "report.json").read_bytes())
    path = folder / ARTIFACTS["plain_text_baseline"]
    path.write_bytes(b"replaced")
    report["artifacts"]["plain_text_baseline"]["sha256"] = sha(path.read_bytes())
    reseal(case, report)
    with pytest.raises(ValueError, match="baseline"):
        ev.verify(**case)
