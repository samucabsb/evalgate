"""Ratchet CI gating over noise-aware metric comparisons and case outcomes."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from evalgate.domain.models import (
    ComparisonVerdict,
    DomainValidationError,
    GateStatus,
    RatchetPolicy,
)
from evalgate.domain.statistics import MetricComparison


@dataclass(frozen=True, slots=True)
class CaseOutcome:
    """Pass/fail result for an individual Golden Set case."""

    case_id: str
    passed: bool

    def __post_init__(self) -> None:
        if not self.case_id or not self.case_id.strip():
            raise DomainValidationError("case_id must not be blank")
        if not isinstance(self.passed, bool):
            raise DomainValidationError("passed must be a bool")


@dataclass(frozen=True, slots=True)
class GateFinding:
    """Per-metric or per-case finding emitted by the ratchet gate."""

    name: str
    status: GateStatus
    verdict: ComparisonVerdict
    detail: str


@dataclass(frozen=True, slots=True)
class GateDecision:
    """Final non-mutating ratchet gate decision."""

    status: GateStatus
    exit_code: int
    findings: tuple[GateFinding, ...]
    resolved_known_failures: tuple[str, ...]


def _evaluate_metric(
    comparison: MetricComparison,
    threshold: Decimal | None,
    known_floor: Decimal | None,
    *,
    lower_is_better: bool,
) -> GateFinding:
    value = comparison.candidate.mean
    if known_floor is not None:
        breached_floor = value > known_floor if lower_is_better else value < known_floor
        if breached_floor:
            return GateFinding(
                name=comparison.name,
                status=GateStatus.BLOCK,
                verdict=ComparisonVerdict.REGRESSED,
                detail=f"value {value} breached known_floor {known_floor}",
            )

    if threshold is not None:
        breached_threshold = value > threshold if lower_is_better else value < threshold
        if breached_threshold:
            if known_floor is not None:
                return GateFinding(
                    name=comparison.name,
                    status=GateStatus.WARN,
                    verdict=comparison.verdict,
                    detail=f"value {value} missed threshold {threshold} (above known_floor)",
                )
            return GateFinding(
                name=comparison.name,
                status=GateStatus.BLOCK,
                verdict=ComparisonVerdict.REGRESSED,
                detail=f"value {value} missed threshold {threshold}",
            )

    if comparison.verdict is ComparisonVerdict.REGRESSED:
        return GateFinding(
            name=comparison.name,
            status=GateStatus.BLOCK,
            verdict=comparison.verdict,
            detail=f"significant regression delta {comparison.delta}",
        )

    return GateFinding(
        name=comparison.name,
        status=GateStatus.PASS,
        verdict=comparison.verdict,
        detail=f"value {value} within gate policy",
    )


def evaluate_gate(
    comparisons: Sequence[MetricComparison],
    policy: RatchetPolicy,
    *,
    case_outcomes: Sequence[CaseOutcome] = (),
    strict_warn: bool = False,
) -> GateDecision:
    """Apply ratchet policy (known_floor / known_failure) without mutating inputs."""
    if not comparisons and not case_outcomes:
        raise DomainValidationError("at least one comparison or case outcome is required")

    threshold_map = dict(policy.thresholds)
    floor_map = dict(policy.known_floor)
    known_failures = frozenset(policy.known_failure)
    lower_set = frozenset(policy.lower_is_better)

    seen_metrics: set[str] = set()
    findings: list[GateFinding] = []
    for cmp_item in comparisons:
        if cmp_item.name in seen_metrics:
            raise DomainValidationError(f"duplicate metric comparison: '{cmp_item.name}'")
        in_lower = cmp_item.name in lower_set
        if cmp_item.higher_is_better == in_lower:
            raise DomainValidationError(
                f"direction mismatch for metric '{cmp_item.name}' between comparison and policy"
            )
        seen_metrics.add(cmp_item.name)
        findings.append(
            _evaluate_metric(
                cmp_item,
                threshold_map.get(cmp_item.name),
                floor_map.get(cmp_item.name),
                lower_is_better=in_lower,
            )
        )

    missing_thresholds = [name for name in threshold_map if name not in seen_metrics]
    if missing_thresholds:
        raise DomainValidationError(
            f"missing threshold metrics from comparisons: {', '.join(missing_thresholds)}"
        )

    seen_cases: set[str] = set()
    resolved: list[str] = []
    for outcome in case_outcomes:
        if outcome.case_id in seen_cases:
            raise DomainValidationError(f"duplicate case outcome: '{outcome.case_id}'")
        seen_cases.add(outcome.case_id)
        label = f"case:{outcome.case_id}"
        if outcome.case_id in known_failures:
            if outcome.passed:
                resolved.append(outcome.case_id)
                findings.append(
                    GateFinding(
                        name=label,
                        status=GateStatus.PASS,
                        verdict=ComparisonVerdict.RESOLVED_KNOWN_FAILURE,
                        detail="tracked known_failure now passes (policy left unchanged)",
                    )
                )
            else:
                findings.append(
                    GateFinding(
                        name=label,
                        status=GateStatus.WARN,
                        verdict=ComparisonVerdict.UNCHANGED,
                        detail="tracked known_failure still failing",
                    )
                )
        elif not outcome.passed:
            findings.append(
                GateFinding(
                    name=label,
                    status=GateStatus.BLOCK,
                    verdict=ComparisonVerdict.REGRESSED,
                    detail="new case failure",
                )
            )

    statuses = {f.status for f in findings}
    if GateStatus.BLOCK in statuses:
        overall = GateStatus.BLOCK
    elif GateStatus.WARN in statuses:
        overall = GateStatus.WARN
    else:
        overall = GateStatus.PASS

    exit_code = (
        1 if overall is GateStatus.BLOCK or (overall is GateStatus.WARN and strict_warn) else 0
    )
    return GateDecision(
        status=overall,
        exit_code=exit_code,
        findings=tuple(findings),
        resolved_known_failures=tuple(resolved),
    )
