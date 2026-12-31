"""Unit tests for ratchet gating (known_floor / known_failure)."""

from dataclasses import FrozenInstanceError
from decimal import Decimal
from typing import Any

import pytest

from evalgate.domain.gate import CaseOutcome, GateDecision, GateFinding, evaluate_gate
from evalgate.domain.models import (
    ComparisonVerdict,
    DomainValidationError,
    GateStatus,
    RatchetPolicy,
)
from evalgate.domain.statistics import compare_metric


def test_evaluate_gate_pass_and_preserves_noise_and_single_run_verdicts() -> None:
    within_noise = compare_metric(
        "recall@5",
        (Decimal("0.80"), Decimal("0.84")),
        (Decimal("0.82"), Decimal("0.84")),
    )
    single_run = compare_metric("mrr", (Decimal("0.75"),), (Decimal("0.80"),))
    policy = RatchetPolicy(thresholds=(("recall@5", Decimal("0.80")), ("mrr", Decimal("0.75"))))

    decision = evaluate_gate((within_noise, single_run), policy)
    assert isinstance(decision, GateDecision)
    assert decision.status is GateStatus.PASS
    assert decision.exit_code == 0
    assert decision.resolved_known_failures == ()
    verdicts = {f.name: f.verdict for f in decision.findings}
    assert verdicts["recall@5"] is ComparisonVerdict.INCONCLUSIVE_WITHIN_NOISE
    assert verdicts["mrr"] is ComparisonVerdict.SINGLE_RUN_NO_NOISE_ESTIMATE
    assert all(isinstance(f, GateFinding) for f in decision.findings)

    with pytest.raises(FrozenInstanceError):
        decision.status = GateStatus.BLOCK  # type: ignore[misc]


def test_evaluate_gate_blocks_below_known_floor_or_threshold_without_floor() -> None:
    dropped = compare_metric(
        "recall@5",
        (Decimal("0.80"), Decimal("0.80")),
        (Decimal("0.70"), Decimal("0.70")),
    )
    below_floor_policy = RatchetPolicy(
        thresholds=(("recall@5", Decimal("0.80")),),
        known_floor=(("recall@5", Decimal("0.75")),),
    )
    d1 = evaluate_gate((dropped,), below_floor_policy)
    assert d1.status is GateStatus.BLOCK
    assert d1.exit_code == 1

    no_floor_policy = RatchetPolicy(thresholds=(("recall@5", Decimal("0.80")),))
    d2 = evaluate_gate((dropped,), no_floor_policy)
    assert d2.status is GateStatus.BLOCK
    assert d2.exit_code == 1


def test_evaluate_gate_warns_between_threshold_and_known_floor() -> None:
    metric = compare_metric(
        "recall@5",
        (Decimal("0.77"), Decimal("0.77")),
        (Decimal("0.77"), Decimal("0.77")),
    )
    policy = RatchetPolicy(
        thresholds=(("recall@5", Decimal("0.80")),),
        known_floor=(("recall@5", Decimal("0.75")),),
    )
    warn_decision = evaluate_gate((metric,), policy)
    assert warn_decision.status is GateStatus.WARN
    assert warn_decision.exit_code == 0

    strict_decision = evaluate_gate((metric,), policy, strict_warn=True)
    assert strict_decision.status is GateStatus.WARN
    assert strict_decision.exit_code == 1


def test_evaluate_gate_blocks_significant_regression_even_above_threshold() -> None:
    regressed = compare_metric(
        "recall@5",
        (Decimal("0.94"), Decimal("0.96")),
        (Decimal("0.84"), Decimal("0.86")),
    )
    policy = RatchetPolicy(thresholds=(("recall@5", Decimal("0.80")),))
    decision = evaluate_gate((regressed,), policy)
    assert decision.status is GateStatus.BLOCK
    assert decision.exit_code == 1

    # Even with no explicit threshold configured
    empty_policy = RatchetPolicy()
    assert evaluate_gate((regressed,), empty_policy).status is GateStatus.BLOCK


def test_evaluate_gate_lower_is_better_ceiling_and_warning_band() -> None:
    policy = RatchetPolicy(
        thresholds=(("latency_p95_ms", Decimal("200")),),
        known_floor=(("latency_p95_ms", Decimal("250")),),
        lower_is_better=("latency_p95_ms",),
    )
    # 220 is worse than threshold (200) but <= ceiling (250) -> WARN
    warn_cmp = compare_metric(
        "latency_p95_ms",
        (Decimal("220"), Decimal("220")),
        (Decimal("220"), Decimal("220")),
        higher_is_better=False,
    )
    assert evaluate_gate((warn_cmp,), policy).status is GateStatus.WARN

    # 260 exceeds ceiling (250) -> BLOCK
    block_cmp = compare_metric(
        "latency_p95_ms",
        (Decimal("260"), Decimal("260")),
        (Decimal("260"), Decimal("260")),
        higher_is_better=False,
    )
    assert evaluate_gate((block_cmp,), policy).status is GateStatus.BLOCK


def test_evaluate_gate_preserves_verdict_when_known_floor_or_threshold_breached() -> None:
    improved_but_above_floor = compare_metric(
        "latency_p95_ms",
        (Decimal("60649.757600"), Decimal("62912.804300"), Decimal("70166.527000")),
        (Decimal("61200.654600"), Decimal("60450.069800"), Decimal("57786.940500")),
        higher_is_better=False,
    )
    floor_policy = RatchetPolicy(
        thresholds=(("latency_p95_ms", Decimal("30000")),),
        known_floor=(("latency_p95_ms", Decimal("30000")),),
        lower_is_better=("latency_p95_ms",),
    )
    d_floor = evaluate_gate((improved_but_above_floor,), floor_policy)
    assert d_floor.status is GateStatus.BLOCK
    assert d_floor.findings[0].verdict is ComparisonVerdict.IMPROVED
    assert "breached known_floor 30000" in d_floor.findings[0].detail

    unchanged_below_threshold = compare_metric(
        "recall@5",
        (Decimal("0.60"), Decimal("0.60")),
        (Decimal("0.60"), Decimal("0.60")),
    )
    no_floor_policy = RatchetPolicy(thresholds=(("recall@5", Decimal("0.80")),))
    d_thresh = evaluate_gate((unchanged_below_threshold,), no_floor_policy)
    assert d_thresh.status is GateStatus.BLOCK
    assert d_thresh.findings[0].verdict is ComparisonVerdict.UNCHANGED
    assert "missed threshold 0.80" in d_thresh.findings[0].detail

    noisy_below_floor = compare_metric(
        "recall@5",
        (Decimal("0.60"), Decimal("0.70")),
        (Decimal("0.63"), Decimal("0.69")),
    )
    noise_floor_policy = RatchetPolicy(
        thresholds=(("recall@5", Decimal("0.80")),),
        known_floor=(("recall@5", Decimal("0.75")),),
    )
    d_noisy = evaluate_gate((noisy_below_floor,), noise_floor_policy)
    assert d_noisy.status is GateStatus.BLOCK
    assert d_noisy.findings[0].verdict is ComparisonVerdict.INCONCLUSIVE_WITHIN_NOISE


def test_evaluate_gate_case_known_failure_warn_resolved_and_new_block() -> None:
    policy = RatchetPolicy(known_failure=("case-known-1", "case-known-2"))
    # case-known-1 still failing -> WARN; case-known-2 now passing -> RESOLVED_KNOWN_FAILURE
    outcomes = (
        CaseOutcome(case_id="case-known-1", passed=False),
        CaseOutcome(case_id="case-known-2", passed=True),
        CaseOutcome(case_id="case-ok", passed=True),
    )
    decision = evaluate_gate((), policy, case_outcomes=outcomes)
    assert decision.status is GateStatus.WARN
    assert decision.exit_code == 0
    assert decision.resolved_known_failures == ("case-known-2",)
    # Policy must never be mutated (G-03)
    assert policy.known_failure == ("case-known-1", "case-known-2")
    resolved_finding = next(f for f in decision.findings if f.name == "case:case-known-2")
    assert resolved_finding.verdict is ComparisonVerdict.RESOLVED_KNOWN_FAILURE

    # Only resolved known failure + passing cases -> PASS
    all_pass = evaluate_gate((), policy, case_outcomes=(CaseOutcome("case-known-2", True),))
    assert all_pass.status is GateStatus.PASS
    assert all_pass.exit_code == 0
    assert all_pass.resolved_known_failures == ("case-known-2",)

    # Untracked failing case -> BLOCK
    new_fail = evaluate_gate(
        (),
        policy,
        case_outcomes=(
            CaseOutcome("case-known-1", False),
            CaseOutcome("case-new-bug", False),
        ),
    )
    assert new_fail.status is GateStatus.BLOCK
    assert new_fail.exit_code == 1


def test_evaluate_gate_validation_errors_and_case_outcome_guards() -> None:
    with pytest.raises(DomainValidationError, match="case_id"):
        CaseOutcome(case_id="  ", passed=True)

    bad_bool: Any = 1
    with pytest.raises(DomainValidationError, match="bool"):
        CaseOutcome(case_id="c1", passed=bad_bool)

    dup_a = compare_metric("recall@5", (Decimal("0.8"),), (Decimal("0.8"),))
    dup_b = compare_metric("recall@5", (Decimal("0.9"),), (Decimal("0.9"),))
    with pytest.raises(DomainValidationError, match="duplicate"):
        evaluate_gate((dup_a, dup_b), RatchetPolicy())

    with pytest.raises(DomainValidationError, match="duplicate"):
        evaluate_gate(
            (),
            RatchetPolicy(),
            case_outcomes=(CaseOutcome("c1", True), CaseOutcome("c1", False)),
        )


def test_evaluate_gate_fail_closed_direction_empty_and_missing_thresholds() -> None:
    # Empty comparisons and case_outcomes must fail closed (no silent PASS)
    with pytest.raises(DomainValidationError, match="at least one"):
        evaluate_gate((), RatchetPolicy())

    # Metric marked lower_is_better in policy, but comparison passed higher_is_better=True
    wrong_high = compare_metric("latency_p95_ms", (Decimal("100"),), (Decimal("100"),))
    lower_policy = RatchetPolicy(
        thresholds=(("latency_p95_ms", Decimal("200")),),
        lower_is_better=("latency_p95_ms",),
    )
    with pytest.raises(DomainValidationError, match="direction mismatch"):
        evaluate_gate((wrong_high,), lower_policy)

    # Metric NOT in lower_is_better, but comparison passed higher_is_better=False
    wrong_low = compare_metric(
        "latency_p95_ms",
        (Decimal("100"),),
        (Decimal("100"),),
        higher_is_better=False,
    )
    higher_policy = RatchetPolicy(thresholds=(("latency_p95_ms", Decimal("200")),))
    with pytest.raises(DomainValidationError, match="direction mismatch"):
        evaluate_gate((wrong_low,), higher_policy)

    # Threshold declared in policy but missing from comparisons
    recall = compare_metric("recall@5", (Decimal("0.9"),), (Decimal("0.9"),))
    missing_policy = RatchetPolicy(
        thresholds=(("recall@5", Decimal("0.8")), ("mrr", Decimal("0.7"))),
    )
    with pytest.raises(DomainValidationError, match="mrr"):
        evaluate_gate((recall,), missing_policy)
