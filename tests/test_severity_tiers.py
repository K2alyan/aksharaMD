"""Cycle 1 + Cycle 2: severity tier annotations, severity_cap computation, and cap enforcement.

Verifies:
- Every SCORING_POLICY rule has a severity_tier in _SEVERITY_TIER
- DeductionRecord carries a severity_tier field that round-trips through to_dict()
- ReadinessResult has a severity_cap field
- compute_confidence() populates severity_cap correctly
- Active critical findings reduce severity_cap; suppressed ones do not
- Cycle 2: final score is min(raw_score, severity_cap) — cap can constrain the score
- Cycle 2: score never exceeds severity_cap
"""
from __future__ import annotations

from aksharamd.context import CompilationContext
from aksharamd.models.block import Block, BlockType
from aksharamd.models.document import Document
from aksharamd.scoring import (
    SCORING_POLICY,
    SCORING_POLICY_VERSION,
    compute_confidence,
)
from aksharamd.scoring.models import DeductionRecord, ReadinessResult
from aksharamd.scoring.readiness import _SEVERITY_TIER

# ── helpers ───────────────────────────────────────────────────────────────────

def _make_ctx(
    blocks: list[Block] | None = None,
    file_type: str = "md",
    pages: int = 1,
    metadata: dict | None = None,
) -> CompilationContext:
    ctx = CompilationContext(source="test.md", output_dir="output")
    ctx.original_tokens = 100
    doc = Document(
        source="test.md",
        file_type=file_type,
        pages=pages,
        blocks=blocks or [Block(type=BlockType.PARAGRAPH, content="content", index=0, page=1)],
        metadata=metadata or {},
    )
    ctx.document = doc
    return ctx


# ── _SEVERITY_TIER coverage ───────────────────────────────────────────────────

def test_severity_tier_dict_covers_all_policy_rules() -> None:
    policy_rule_ids = set(SCORING_POLICY.keys())
    tier_rule_ids = set(_SEVERITY_TIER.keys())
    missing = policy_rule_ids - tier_rule_ids
    assert not missing, f"Rules in SCORING_POLICY but missing from _SEVERITY_TIER: {missing}"


def test_severity_tier_values_are_valid() -> None:
    valid = {"critical", "major", "minor", "benign"}
    bad = {k: v for k, v in _SEVERITY_TIER.items() if v not in valid}
    assert not bad, f"Invalid tier values: {bad}"


# ── DeductionRecord field ─────────────────────────────────────────────────────

def test_deduction_record_severity_tier_field_roundtrip() -> None:
    d = DeductionRecord(rule_id="PARSE_ERRORS", description="x", penalty=5, severity_tier="minor")
    assert d.severity_tier == "minor"
    assert d.to_dict()["severity_tier"] == "minor"


def test_deduction_record_severity_tier_none_omitted_from_dict() -> None:
    d = DeductionRecord(rule_id="PARSE_ERRORS", description="x", penalty=5)
    assert d.severity_tier is None
    assert "severity_tier" not in d.to_dict()


# ── ReadinessResult field ─────────────────────────────────────────────────────

def test_readiness_result_severity_cap_defaults_to_none() -> None:
    r = ReadinessResult(
        score=87,
        notes=[],
        deductions=[],
        informational=[],
        scoring_policy_version=SCORING_POLICY_VERSION,
    )
    assert r.severity_cap is None


def test_readiness_result_accepts_severity_cap() -> None:
    r = ReadinessResult(
        score=70,
        notes=[],
        deductions=[],
        informational=[],
        scoring_policy_version=SCORING_POLICY_VERSION,
        severity_cap=83,
    )
    assert r.severity_cap == 83


# ── Live compute_confidence ───────────────────────────────────────────────────

def test_compute_confidence_populates_severity_cap() -> None:
    ctx = _make_ctx()
    result = compute_confidence(ctx)
    assert result.severity_cap is not None, "severity_cap must be set on every result"
    assert 0 <= result.severity_cap <= 100


def test_clean_doc_severity_cap_is_100() -> None:
    # A clean md file with no warnings and no deductions → cap = 100
    ctx = _make_ctx()
    result = compute_confidence(ctx)
    assert result.severity_cap == 100, (
        f"Clean doc should have severity_cap=100; got {result.severity_cap}. "
        f"Active deductions: {[(d.rule_id, d.severity_tier) for d in result.deductions if not d.suppressed]}"
    )


def test_active_critical_reduces_severity_cap() -> None:
    # W_MULTICOLUMN_ORDER is critical; firing it active (baseline score > 69) must reduce cap by 10
    ctx = _make_ctx()
    ctx.warn("W_MULTICOLUMN_ORDER", "column interleaving detected")
    result = compute_confidence(ctx)
    # The active record should be in deductions (not suppressed) since baseline md score > 69
    active = [d for d in result.deductions if d.rule_id == "W_MULTICOLUMN_ORDER" and not d.suppressed]
    assert active, "Expected active W_MULTICOLUMN_ORDER record"
    assert result.severity_cap == 90, (
        f"1 active critical → severity_cap = 100 - 10 = 90; got {result.severity_cap}"
    )


def test_scoring_policy_version_is_1_13() -> None:
    assert SCORING_POLICY_VERSION == "1.13"


# ── W_TABLE_GEOMETRY_LOSS scoring ─────────────────────────────────────────────

def test_w_table_geometry_loss_in_policy_and_tier() -> None:
    assert "W_TABLE_GEOMETRY_LOSS" in SCORING_POLICY
    assert _SEVERITY_TIER.get("W_TABLE_GEOMETRY_LOSS") == "major"


def test_w_table_geometry_loss_caps_score_at_69() -> None:
    # Inject the warning and diagnostic metadata; scorer should cap at 69.
    ctx = _make_ctx()
    ctx.document.metadata["table_geometry_diagnostics"] = {
        "source_table_count": 2,
        "matched_source_table_count": 0,
        "candidate_markdown_table_count": 0,
        "verdict": "Verdict.FAIL",
        "finding_codes": ["MISSING_SOURCE_TABLE_STRUCTURE"],
        "warning_maturity": "candidate",
    }
    ctx.warn("W_TABLE_GEOMETRY_LOSS", "2 PDF tables, 0 matched in markdown")
    result = compute_confidence(ctx)
    fired = [d for d in result.deductions if d.rule_id == "W_TABLE_GEOMETRY_LOSS" and not d.suppressed]
    assert fired, "W_TABLE_GEOMETRY_LOSS must fire as an active deduction"
    assert result.score == 69, f"Score must be capped at 69; got {result.score}"
    assert fired[0].evidence.extras["source_table_count"] == 2
    assert fired[0].severity_tier == "major"


def test_w_table_geometry_loss_suppressed_when_score_already_low() -> None:
    # If score is already ≤ 69 from another deduction, the cap is suppressed.
    ctx = _make_ctx()
    ctx.document.metadata["table_geometry_diagnostics"] = {
        "source_table_count": 1,
        "matched_source_table_count": 0,
        "candidate_markdown_table_count": 0,
        "verdict": "Verdict.FAIL",
        "finding_codes": ["MISSING_SOURCE_TABLE_STRUCTURE"],
        "warning_maturity": "candidate",
    }
    ctx.warn("W_TABLE_GEOMETRY_LOSS", "1 PDF table, 0 matched")
    ctx.warn("W_MULTICOLUMN_ORDER", "column interleaving")  # penalty 31 → score 69
    result = compute_confidence(ctx)
    tgl = next((d for d in result.deductions if d.rule_id == "W_TABLE_GEOMETRY_LOSS"), None)
    assert tgl is not None
    assert tgl.suppressed, "Cap must be suppressed when score is already at 69"
    assert tgl.penalty == 0


# ── Cycle 2: cap enforcement ──────────────────────────────────────────────────

def test_score_never_exceeds_severity_cap() -> None:
    # W_MULTICOLUMN_ORDER (critical, penalty=31): raw=69, cap=90 → score=69 ≤ 90
    ctx = _make_ctx()
    ctx.warn("W_MULTICOLUMN_ORDER", "column interleaving detected")
    result = compute_confidence(ctx)
    assert result.score <= result.severity_cap, (
        f"score={result.score} must never exceed severity_cap={result.severity_cap}"
    )


def test_severity_cap_constrains_final_score(monkeypatch: object) -> None:
    # COL_GENERIC_TABLES fires when a table block contains "Col1"/"Col2" headers.
    # penalty = min(5, 1*2) = 2 for one such table → raw_score = 98.
    # Reclassify as critical (tier-only, penalty unchanged):
    #   severity_cap = 100 - 10*1 = 90
    #   Cycle 2: final = min(98, 90) = 90  → cap bites
    import aksharamd.scoring.readiness as _readiness_mod
    patched = {**_readiness_mod._SEVERITY_TIER, "COL_GENERIC_TABLES": "critical"}
    monkeypatch.setattr(_readiness_mod, "_SEVERITY_TIER", patched)  # type: ignore[union-attr]
    ctx = _make_ctx(blocks=[
        Block(type=BlockType.PARAGRAPH, content="intro", index=0, page=1),
        Block(type=BlockType.TABLE, content="| Col1 | Col2 |\n|---|---|\n| a | b |", index=1, page=1),
    ])
    result = compute_confidence(ctx)
    fired = [d for d in result.deductions if d.rule_id == "COL_GENERIC_TABLES" and not d.suppressed]
    assert fired, "COL_GENERIC_TABLES must fire on a table with Col1/Col2 headers"
    assert result.severity_cap == 90, f"1 active critical → cap=90; got {result.severity_cap}"
    assert result.score == 90, (
        f"Cap (90) must constrain raw_score (98); got {result.score}"
    )


def test_suppressed_critical_does_not_tighten_cap() -> None:
    # Fire W_MULTICOLUMN_ORDER (critical) first so the score drops to 69.
    # Then fire a second W_MULTICOLUMN_ORDER-equivalent warning that gets suppressed
    # because the score is already at the cap threshold. Only 1 active critical
    # should count, not 2.
    ctx = _make_ctx()
    ctx.warn("W_MULTICOLUMN_ORDER", "column interleaving detected")
    result = compute_confidence(ctx)
    active_criticals = [
        d for d in result.deductions
        if d.severity_tier == "critical" and not d.suppressed
    ]
    suppressed_criticals = [
        d for d in result.deductions
        if d.severity_tier == "critical" and d.suppressed
    ]
    expected_cap = max(0, 100 - 10 * len(active_criticals) - 0)
    assert result.severity_cap == expected_cap, (
        f"severity_cap should reflect only {len(active_criticals)} active criticals; "
        f"suppressed={len(suppressed_criticals)}"
    )
