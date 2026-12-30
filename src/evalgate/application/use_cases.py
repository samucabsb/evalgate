"""Application-layer orchestration use cases (no infrastructure or CLI imports)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from evalgate.application.ports import ArtifactReaderPort, ProviderPort
from evalgate.domain.economics import compute_cost_report
from evalgate.domain.gate import CaseOutcome, GateDecision, GateFinding, evaluate_gate
from evalgate.domain.metrics import compute_retrieval_metrics, evaluate_deterministic_checks
from evalgate.domain.models import (
    ComparisonVerdict,
    CostReport,
    DomainValidationError,
    EvalCase,
    GateStatus,
    PricingTable,
    RatchetPolicy,
    TaskExecution,
    ensure_utc,
    quantize_decimal,
)
from evalgate.domain.statistics import MetricComparison, compare_metric

_ZERO = Decimal("0")
DEFAULT_PRICING = PricingTable(
    input_per_1m=Decimal("0"),
    cached_input_per_1m=Decimal("0"),
    output_per_1m=Decimal("0"),
)


@dataclass(frozen=True, slots=True)
class VerificationSummary:
    """Verified SHA-256 digests for a dataset and prompt manifest pair."""

    dataset_path: str
    dataset_sha256: str
    manifest_path: str
    manifest_sha256: str


@dataclass(frozen=True, slots=True)
class RunArtifact:
    """Immutable run output ready for serialization and noise-aware comparison."""

    run_id: str
    provider: str
    dataset_sha256: str
    manifest_sha256: str
    created_at: datetime
    repeats: int
    seed: int
    case_count: int
    latency_p50_ms: Decimal
    latency_p95_ms: Decimal
    cost_report: CostReport
    metric_samples: dict[str, tuple[Decimal, ...]]
    case_outcomes: tuple[CaseOutcome, ...]


@dataclass(frozen=True, slots=True)
class ComparisonReport:
    """Complete noise-aware comparison and ratchet gate decision."""

    baseline_run_id: str
    candidate_run_id: str
    baseline_dataset_sha256: str
    candidate_dataset_sha256: str
    dataset_mismatch: bool
    comparisons: tuple[MetricComparison, ...]
    cost_delta_usd_per_task: Decimal
    latency_p95_delta_ms: Decimal
    decision: GateDecision


def _percentile(values: Sequence[Decimal], pct: float) -> Decimal:
    ordered = sorted(values)
    rank = max(1, math.ceil(pct * len(ordered)))
    return quantize_decimal(ordered[rank - 1])


def verify_artifacts(
    reader: ArtifactReaderPort,
    *,
    dataset_path: str,
    manifest_path: str,
) -> VerificationSummary:
    """Verify both Golden Dataset and prompt manifest via ArtifactReaderPort."""
    dataset = reader.read_verified(dataset_path)
    manifest = reader.read_verified(manifest_path)
    return VerificationSummary(
        dataset_path=dataset.path,
        dataset_sha256=dataset.sha256,
        manifest_path=manifest.path,
        manifest_sha256=manifest.sha256,
    )


def execute_eval_run(
    *,
    run_id: str,
    provider_name: str,
    provider: ProviderPort,
    cases: Sequence[EvalCase],
    dataset_sha256: str,
    manifest_sha256: str,
    pricing: PricingTable = DEFAULT_PRICING,
    repeats: int = 1,
    seed: int = 42,
    k: int = 5,
    created_at: datetime | None = None,
) -> RunArtifact:
    """Execute cases for N repeats, separating retrieval and generation metrics."""
    if not cases:
        raise DomainValidationError("cases must not be empty")
    if isinstance(repeats, bool) or not isinstance(repeats, int) or repeats < 1:
        raise DomainValidationError("repeats must be an integer >= 1")
    timestamp = datetime.now(UTC) if created_at is None else ensure_utc(created_at)

    tasks: list[TaskExecution] = []
    latencies: list[Decimal] = []
    recalls: list[Decimal] = []
    mrrs: list[Decimal] = []
    precisions: list[Decimal] = []
    gen_rates: list[Decimal] = []
    case_passed: dict[str, bool] = {case.case_id: True for case in cases}

    for repeat_idx in range(repeats):
        rep_recalls: list[Decimal] = []
        rep_mrrs: list[Decimal] = []
        rep_precisions: list[Decimal] = []
        rep_gen_pass = 0

        for case in cases:
            resp = provider.evaluate(case, seed=seed, repeat_index=repeat_idx)
            retrieval = compute_retrieval_metrics(case, resp.retrieved_doc_ids, k=k)
            gen = evaluate_deterministic_checks(case, resp.output_text, citations=resp.citations)
            passed = resp.succeeded and gen.passed
            if not passed:
                case_passed[case.case_id] = False
            if gen.passed and resp.succeeded:
                rep_gen_pass += 1

            if retrieval.recall_at_k is not None:
                rep_recalls.append(retrieval.recall_at_k)
            if retrieval.mrr is not None:
                rep_mrrs.append(retrieval.mrr)
            if retrieval.context_precision is not None:
                rep_precisions.append(retrieval.context_precision)

            latencies.append(resp.latency_ms)
            tasks.append(
                TaskExecution(
                    case_id=case.case_id,
                    repeat_index=repeat_idx,
                    output_text=resp.output_text,
                    retrieved_doc_ids=resp.retrieved_doc_ids,
                    usage=resp.usage,
                    latency_ms=resp.latency_ms,
                    ttft_ms=resp.ttft_ms,
                    succeeded=passed,
                )
            )

        if rep_recalls:
            recalls.append(quantize_decimal(sum(rep_recalls, _ZERO) / Decimal(len(rep_recalls))))
        if rep_mrrs:
            mrrs.append(quantize_decimal(sum(rep_mrrs, _ZERO) / Decimal(len(rep_mrrs))))
        if rep_precisions:
            precisions.append(
                quantize_decimal(sum(rep_precisions, _ZERO) / Decimal(len(rep_precisions)))
            )
        gen_rates.append(quantize_decimal(Decimal(rep_gen_pass) / Decimal(len(cases))))

    metric_samples: dict[str, tuple[Decimal, ...]] = {
        "generation_pass_rate": tuple(gen_rates),
        "latency_p95_ms": tuple(
            _percentile([t.latency_ms for t in tasks if t.repeat_index == idx], 0.95)
            for idx in range(repeats)
        ),
    }
    if recalls:
        metric_samples["recall@5"] = tuple(recalls)
    if mrrs:
        metric_samples["mrr"] = tuple(mrrs)
    if precisions:
        metric_samples["context_precision"] = tuple(precisions)

    return RunArtifact(
        run_id=run_id,
        provider=provider_name,
        dataset_sha256=dataset_sha256,
        manifest_sha256=manifest_sha256,
        created_at=timestamp,
        repeats=repeats,
        seed=seed,
        case_count=len(cases),
        latency_p50_ms=_percentile(latencies, 0.50),
        latency_p95_ms=_percentile(latencies, 0.95),
        cost_report=compute_cost_report(tasks, pricing),
        metric_samples=metric_samples,
        case_outcomes=tuple(CaseOutcome(cid, ok) for cid, ok in case_passed.items()),
    )


def compare_run_artifacts(
    baseline: RunArtifact,
    candidate: RunArtifact,
    policy: RatchetPolicy,
    *,
    allow_dataset_mismatch: bool = False,
    strict_warn: bool = False,
) -> ComparisonReport:
    """Compare baseline vs candidate runs with noise floor, G-02 check, and ratchet gate."""
    dataset_mismatch = baseline.dataset_sha256 != candidate.dataset_sha256
    cost_delta = quantize_decimal(
        candidate.cost_report.usd_per_task - baseline.cost_report.usd_per_task
    )
    latency_delta = quantize_decimal(candidate.latency_p95_ms - baseline.latency_p95_ms)

    if dataset_mismatch and not allow_dataset_mismatch:
        finding = GateFinding(
            name="dataset_sha256",
            status=GateStatus.BLOCK,
            verdict=ComparisonVerdict.REGRESSED,
            detail=(
                f"dataset mismatch: baseline={baseline.dataset_sha256} "
                f"candidate={candidate.dataset_sha256}"
            ),
        )
        decision = GateDecision(
            status=GateStatus.BLOCK,
            exit_code=1,
            findings=(finding,),
            resolved_known_failures=(),
        )
        return ComparisonReport(
            baseline_run_id=baseline.run_id,
            candidate_run_id=candidate.run_id,
            baseline_dataset_sha256=baseline.dataset_sha256,
            candidate_dataset_sha256=candidate.dataset_sha256,
            dataset_mismatch=True,
            comparisons=(),
            cost_delta_usd_per_task=cost_delta,
            latency_p95_delta_ms=latency_delta,
            decision=decision,
        )

    lower_set = frozenset(policy.lower_is_better)
    shared_metrics = sorted(set(baseline.metric_samples) & set(candidate.metric_samples))
    comparisons = tuple(
        compare_metric(
            name,
            baseline.metric_samples[name],
            candidate.metric_samples[name],
            higher_is_better=name not in lower_set,
        )
        for name in shared_metrics
    )
    decision = evaluate_gate(
        comparisons,
        policy,
        case_outcomes=candidate.case_outcomes,
        strict_warn=strict_warn,
    )

    if dataset_mismatch:
        warn_finding = GateFinding(
            name="dataset_sha256",
            status=GateStatus.WARN,
            verdict=ComparisonVerdict.UNCHANGED,
            detail=(
                f"dataset mismatch overridden: baseline={baseline.dataset_sha256} "
                f"candidate={candidate.dataset_sha256}"
            ),
        )
        status = GateStatus.BLOCK if decision.status is GateStatus.BLOCK else GateStatus.WARN
        exit_code = 1 if status is GateStatus.BLOCK or strict_warn else 0
        decision = GateDecision(
            status=status,
            exit_code=exit_code,
            findings=(*decision.findings, warn_finding),
            resolved_known_failures=decision.resolved_known_failures,
        )

    return ComparisonReport(
        baseline_run_id=baseline.run_id,
        candidate_run_id=candidate.run_id,
        baseline_dataset_sha256=baseline.dataset_sha256,
        candidate_dataset_sha256=candidate.dataset_sha256,
        dataset_mismatch=dataset_mismatch,
        comparisons=comparisons,
        cost_delta_usd_per_task=cost_delta,
        latency_p95_delta_ms=latency_delta,
        decision=decision,
    )
