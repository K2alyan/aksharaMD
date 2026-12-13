"""Offline receipt verification for the regional-operations synthetic replay only.

Use verify(study_bytes, opening_bytes_by_id, index_bytes, bundles_by_id, pins=...).
Study, Opening and Index describe strict UTF-8 JSON records. SHA-256 always covers
the original bytes. The trusted caller supplies Pins independently: a frozen study
digest, one externally recorded pre-attempt digest per opening, then the current
index head. Never derive pins from the candidate. Chronology, custody, identities
and permission require external verification. No signatures or human approvals
are inferred here.

Supply private, stationary, read-only projections containing report.json and
only the five ARTIFACTS from v1. Leave compiler side products in the original
run directory. No path is taken from a receipt. Only validated snapshots of
the two exports are passed to the existing checker. A rejection raises ValueError.
Results describe synthetic consistency only, never human or population performance,
clinical use, comparative effectiveness, or savings.
"""

from __future__ import annotations

import hashlib
import json
import stat
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .__main__ import ARTIFACTS, DEFAULT_CASE
from .checks import evaluate
from .fixture import write_plain_text, write_source

MAX_BYTES = 2 * 1024 * 1024
FILES = frozenset((*ARTIFACTS.values(), "report.json"))
# Reviewed regional v1 roster at 2a05a30. SHA-256 of canonical, sorted
# [artifact, id] pairs, eleven per export. Do not derive from a candidate run.
ROSTER = "20e6ba0e5b2aa574d19471db421086f31835dd3b9a9cd25295c6803137797bfd"
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}$")]
Timestamp = Annotated[str, Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z$")]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Study(_Strict):
    schema_version: int
    study_id: Name
    claim: Literal["synthetic-consistency"]
    case: Literal["regional-operations"]
    slots: list[Name] = Field(min_length=1, max_length=32)
    source_sha256: Digest
    protocol_sha256: Digest
    code_sha256: Digest
    environment_sha256: Digest
    method_sha256: Digest
    frozen_utc: Timestamp


class Opening(_Strict):
    schema_version: int
    study_sha256: Digest
    attempt: Name
    slot: Name
    retry_of: Name | None
    source_sha256: Digest
    code_sha256: Digest
    environment_sha256: Digest
    method_sha256: Digest
    custodian: Name
    started_utc: Timestamp


class FileReceipt(_Strict):
    sha256: Digest
    size: int = Field(ge=0, le=MAX_BYTES)


class Cost(_Strict):
    """An amount in USD micros requires a separate usage/rate receipt, even for zero."""

    usd_micros: int | None = Field(ge=0)
    receipt_sha256: Digest | None
    reason: str = Field(min_length=1, max_length=200)


class Closure(_Strict):
    attempt: Name
    opening_sha256: Digest
    ended_utc: Timestamp
    state: Literal["reported", "interrupted", "preflight-failed"]
    failure_stage: Name | None
    files: dict[str, FileReceipt]
    cost: Cost


class Index(_Strict):
    schema_version: int
    study_sha256: Digest
    closures: list[Closure] = Field(min_length=1, max_length=64)


@dataclass(frozen=True)
class Pins:
    study: str
    openings: dict[str, str]
    index: str


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _object(pairs: list) -> dict:
    obj = dict(pairs)
    _require(len(pairs) == len(obj), "duplicate JSON key")
    return obj


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def _decode(data: bytes) -> dict:
    _require(type(data) is bytes and len(data) <= MAX_BYTES, "invalid record size")
    try:
        obj = json.loads(data.decode("utf-8"), object_pairs_hook=_object)
        _canonical(obj)  # Also reject NaN, Infinity and overflow to non-finite floats.
    except (UnicodeError, RecursionError, json.JSONDecodeError):
        raise ValueError("invalid JSON record") from None
    _require(isinstance(obj, dict), "expected JSON object")
    return obj


def _record(raw: bytes, pin: str) -> dict:
    _require(len(raw) <= MAX_BYTES and _sha(raw) == pin, "unbound record")
    obj = _decode(raw)
    version = obj.get("schema_version")
    _require(type(version) is int and version == 1, "unsupported record version")
    return obj


def method_digest(provenance: dict) -> str:
    """Bind the declared v1 method including explicit null native parser fields."""
    return _sha(_canonical({k: v for k, v in provenance.items() if k != "capture_id"}))


def _plain(path: Path, *, folder: bool) -> None:
    info = path.lstat()
    _require(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT, "reparse point")
    if folder:
        _require(stat.S_ISDIR(info.st_mode), "linked or missing directory")
    else:
        _require(
            stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= MAX_BYTES,
            "linked, special or oversized file",
        )


def _snapshot(root: Path, files: dict[str, FileReceipt]) -> dict[str, bytes]:
    _require(set(files) == FILES, "incorrect receipt inventory")
    _require(root.is_absolute() and ".." not in root.parts, "unsafe projection root")
    for parent in (*reversed(root.parents), root, root / "converted"):
        _plain(parent, folder=True)
    for directory, expected in (
        (root, {p.split("/")[0] for p in FILES}),
        (root / "converted", {p.split("/")[1] for p in FILES if "/" in p}),
    ):
        remaining = expected.copy()
        for path in directory.iterdir():
            _require(path.name in remaining, "unexpected bundle entry")
            remaining.remove(path.name)
        _require(not remaining, "missing bundle entry")
    result = {}
    for name in FILES:
        path = root / name
        _plain(path, folder=False)
        with path.open("rb") as stream:
            data = stream.read(MAX_BYTES + 1)
        _require(
            len(data) == files[name].size and _sha(data) == files[name].sha256, "changed artifact or report"
        )
        result[name] = data
    return result


def _check_exports(data: dict[str, bytes], study: Study) -> str:
    report = _decode(data["report.json"])
    _require(
        set(report) == {"schema_version", "scope", "provenance", "artifacts", "checks", "failures", "status"}
        and type(report["schema_version"]) is int
        and report["schema_version"] == 1,
        "invalid v1 report",
    )
    _require(
        report["scope"] == "source-authored synthetic native-text PDF with two captioned tables",
        "wrong scope",
    )
    expected = {name: {"path": path, "sha256": _sha(data[path])} for name, path in ARTIFACTS.items()}
    _require(report["artifacts"] == expected, "v1 artifact mismatch")
    source = expected["source_pdf"]["sha256"]
    provenance = report["provenance"]
    _require(
        source == study.source_sha256
        and isinstance(provenance, dict)
        and provenance.get("capture_id") == source,
        "wrong source or capture",
    )
    _require(
        provenance.get("fixture") == f"{DEFAULT_CASE}-v1"
        and provenance.get("compiler_entry_point") == "aksharamd.compiler.Compiler.compile"
        and _canonical(provenance.get("compiler_options")) == b'{"safe_mode":true}'
        and provenance.get("parser_name") == "pdf_parser"
        and all(provenance.get(k, False) is None for k in ("parser_configuration_id", "parser_version"))
        and all(
            isinstance(provenance.get(k), str) and provenance[k].strip()
            for k in ("python_version", "aksharamd_version", "pymupdf_version")
        )
        and method_digest(provenance) == study.method_sha256,
        "unbound method",
    )
    manifest = _decode(data[ARTIFACTS["compiler_manifest"]])
    document = _decode(data[ARTIFACTS["converted_json"]])
    _require(
        manifest.get("capture_id") == document.get("capture_id") == source
        and all(
            isinstance(document.get(k), str) and document[k] and document[k] == manifest.get(k)
            for k in ("source_id", "document_id")
        ),
        "inconsistent export identities",
    )
    # Bound expansion before the native grid checker allocates rows or expands merged cells.
    blocks = document.get("blocks")
    _require(isinstance(blocks, list) and len(blocks) <= 256, "invalid synthetic block roster")
    for block in blocks:
        _require(isinstance(block, dict), "invalid block")
        _require(
            all(block.get(k) is None or type(block[k]) is int for k in ("page", "level")),
            "invalid page or heading level",
        )
        table = block.get("table_data")
        if table is not None:
            _require(
                isinstance(table, dict)
                and all(
                    type(table.get(k)) is int and 0 <= table[k] <= 64 for k in ("row_count", "column_count")
                ),
                "invalid synthetic table dimensions",
            )
    with TemporaryDirectory() as tmp:
        # Regenerate only the trusted fixture. Never open a submitted PDF with a parser.
        reference, baseline = Path(tmp) / "source.pdf", Path(tmp) / "baseline.txt"
        write_source(reference)
        _require(reference.read_bytes() == data[ARTIFACTS["source_pdf"]], "not the synthetic fixture")
        write_plain_text(reference, baseline)
        _require(baseline.read_bytes() == data[ARTIFACTS["plain_text_baseline"]], "wrong baseline")
        md, doc = Path(tmp) / "document.md", Path(tmp) / "document.json"
        md.write_bytes(data[ARTIFACTS["converted_markdown"]])
        doc.write_bytes(data[ARTIFACTS["converted_json"]])
        checks, failures = evaluate(md, doc, case=study.case)
    _require(
        not failures
        and report["failures"] == []
        and _sha(_canonical(sorted((c["artifact"], c["id"]) for c in checks))) == ROSTER
        and all(
            c["status"]
            == ("verified" if _canonical(c["expected"]) == _canonical(c["observed"]) else "mismatch")
            for c in checks
        )
        and _canonical(report["checks"]) == _canonical(checks),
        "unreconciled replay checks",
    )
    outcome = "pass" if all(c["status"] == "verified" for c in checks) else "fail"
    _require(report["status"] == outcome, "inconsistent outcome")
    return outcome


def verify(
    study: bytes,
    openings: dict[str, bytes],
    index: bytes,
    bundles: dict[str, Path],
    *,
    pins: Pins,
) -> dict:
    """Verify one externally anchored synthetic index without writing to it.

    Slots are ordered first-attempt IDs. Retries must immediately follow their
    parent in that slot's history. All attempts, including non-reporting ones,
    require separate pre-opening pins, closure and cost records. A supplied
    bundle is required exactly for each reported attempt.
    """
    frozen = Study.model_validate(_record(study, pins.study))
    ledger = Index.model_validate(_record(index, pins.index))
    _require(ledger.study_sha256 == pins.study, "wrong study")
    attempts = [row.attempt for row in ledger.closures]
    _require(
        len(set(attempts)) == len(attempts) and set(attempts) == set(openings) == set(pins.openings),
        "missing or duplicate attempt",
    )
    reported = {row.attempt for row in ledger.closures if row.state == "reported"}
    _require(set(bundles) == reported, "unexpected or missing projection")
    last: dict[str, str] = {}
    ended: dict[str, datetime] = {}
    for close in ledger.closures:
        aid = close.attempt
        opened = Opening.model_validate(_record(openings[aid], pins.openings[aid]))
        _require(
            opened.attempt == aid
            and opened.study_sha256 == pins.study
            and close.opening_sha256 == pins.openings[aid],
            "wrong opening",
        )
        _require(
            all(
                getattr(opened, k) == getattr(frozen, k)
                for k in ("source_sha256", "method_sha256", "environment_sha256", "code_sha256")
            ),
            "attempt differs from study",
        )
        slot = opened.slot
        _require(
            slot in frozen.slots and opened.retry_of == last.get(slot) and (slot in last or slot == aid),
            "invalid slot or retry",
        )
        start = datetime.fromisoformat(opened.started_utc)
        end = datetime.fromisoformat(close.ended_utc)
        _require(
            ended.get(slot, datetime.fromisoformat(frozen.frozen_utc)) < start < end, "invalid chronology"
        )
        last[slot] = aid
        ended[slot] = end
        _require(
            bool(close.cost.reason.strip())
            and ((close.cost.usd_micros is None) == (close.cost.receipt_sha256 is None)),
            "cost requires evidence or reasoned null",
        )
        if close.state == "reported":
            _require(close.failure_stage is None and set(close.files) == FILES, "invalid reported closure")
        else:
            _require(close.failure_stage is not None and not close.files, "unexplained non-reporting attempt")
    _require(list(last) == frozen.slots, "unreconciled planned slots")

    outcomes = {}
    for row in ledger.closures:
        if row.state != "reported":
            outcomes[row.attempt] = row.state
            continue
        try:
            data = _snapshot(bundles[row.attempt], row.files)
            outcomes[row.attempt] = _check_exports(data, frozen)
        except (OSError, TypeError, AttributeError, KeyError, IndexError, OverflowError, RecursionError):
            raise ValueError("invalid or inaccessible synthetic replay") from None
    return {
        "scope": frozen.claim,
        "index_sha256": pins.index,
        "slots": frozen.slots,
        "outcomes": outcomes,
        "unknown_costs": [c.attempt for c in ledger.closures if c.cost.usd_micros is None],
        "savings_supported": False,
    }
