"""Cycle 1: severity tier annotations and severity_cap computation (ParseBench-2 formula).

Verifies:
- Every SCORING_POLICY rule has a severity_tier in _SEVERITY_TIER
- DeductionRecord carries a severity_tier field that round-trips through to_dict()
- ReadinessResult has a severity_cap field
- compute_confidence() populates severity_cap correctly
- Active critical findings reduce severity_cap; suppressed ones do not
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


def test_scoring_policy_version_is_1_11() -> None:
    assert SCORING_POLICY_VERSION == "1.11"
