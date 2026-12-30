"""Unit tests for application-layer use cases (zero infrastructure imports)."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from evalgate.application.ports import ProviderResponse, VerifiedArtifact
from evalgate.application.use_cases import (
    ComparisonReport,
    RunArtifact,
    VerificationSummary,
    compare_run_artifacts,
    execute_eval_run,
    verify_artifacts,
)
from evalgate.domain.models import (
    DomainValidationError,
    EvalCase,
    GateStatus,
    PricingTable,
    RatchetPolicy,
    TokenUsage,
)

UTC_NOW = datetime(2026, 12, 30, 17, 0, tzinfo=UTC)
SHA_A = "a" * 64
SHA_B = "b" * 64
PRICING = PricingTable(
    input_per_1m=Decimal("1.00"),
    cached_input_per_1m=Decimal("0.25"),
    output_per_1m=Decimal("4.00"),
)


class _FakeReader:
    def __init__(self, artifacts: dict[str, VerifiedArtifact]) -> None:
        self._artifacts = artifacts

    def read_verified(self, relative_path: str) -> VerifiedArtifact:
        return self._artifacts[relative_path]


class _FakeProvider:
    def __init__(self, *, succeeded: bool = True, retrieve_hits: bool = True) -> None:
        self._succeeded = succeeded
        self._retrieve_hits = retrieve_hits

    def evaluate(self, case: EvalCase, *, seed: int, repeat_index: int) -> ProviderResponse:
        return ProviderResponse(
            output_text="ok",
            retrieved_doc_ids=case.relevant_doc_ids if self._retrieve_hits else (),
            citations=case.evidence_ids if self._succeeded else (),
            usage=TokenUsage(tokens_in=100, tokens_out=50, cached_tokens=20),
            latency_ms=Decimal(100 + repeat_index * 10),
            ttft_ms=Decimal(25 + repeat_index),
            succeeded=self._succeeded,
        )


def test_verify_artifacts_returns_verified_hashes() -> None:
    reader = _FakeReader(
        {
            "d.jsonl": VerifiedArtifact(path="d.jsonl", sha256=SHA_A, content=""),
            "m.json": VerifiedArtifact(path="m.json", sha256=SHA_B, content=""),
        }
    )
    summary = verify_artifacts(reader, dataset_path="d.jsonl", manifest_path="m.json")
    assert isinstance(summary, VerificationSummary)
    assert summary.dataset_sha256 == SHA_A
    assert summary.manifest_sha256 == SHA_B


def test_execute_eval_run_separates_retrieval_generation_and_computes_percentiles() -> None:
    cases = (
        EvalCase(case_id="c-1", query="q1", relevant_doc_ids=("d1",), evidence_ids=("e1",)),
        EvalCase(case_id="c-2", query="q2", relevant_doc_ids=("d2",), evidence_ids=("e2",)),
    )
    artifact = execute_eval_run(
        run_id="run-1",
        provider_name="stub",
        provider=_FakeProvider(succeeded=True, retrieve_hits=True),
        cases=cases,
        dataset_sha256=SHA_A,
        manifest_sha256=SHA_B,
        pricing=PRICING,
        repeats=3,
        seed=42,
        created_at=UTC_NOW,
    )
    assert isinstance(artifact, RunArtifact)
    assert len(artifact.metric_samples["recall@5"]) == 3
    assert len(artifact.metric_samples["mrr"]) == 3
    assert len(artifact.metric_samples["context_precision"]) == 3
    assert len(artifact.metric_samples["generation_pass_rate"]) == 3
    assert artifact.metric_samples["recall@5"] == (
        Decimal("1.000000"),
        Decimal("1.000000"),
        Decimal("1.000000"),
    )
    assert artifact.latency_p50_ms == Decimal("110.000000")
    assert artifact.latency_p95_ms == Decimal("120.000000")
    assert artifact.cost_report.task_count == 6
    assert artifact.cost_report.succeeded_tasks == 6
    assert all(outcome.passed for outcome in artifact.case_outcomes)


def test_execute_eval_run_rejects_empty_cases_or_invalid_repeats() -> None:
    provider = _FakeProvider()
    with pytest.raises(DomainValidationError, match="cases"):
        execute_eval_run(
            run_id="r",
            provider_name="stub",
            provider=provider,
            cases=(),
            dataset_sha256=SHA_A,
            manifest_sha256=SHA_B,
            pricing=PRICING,
            repeats=1,
            seed=1,
            created_at=UTC_NOW,
        )

    case = EvalCase(case_id="c-1", query="q1")
    with pytest.raises(DomainValidationError, match="repeats"):
        execute_eval_run(
            run_id="r",
            provider_name="stub",
            provider=provider,
            cases=(case,),
            dataset_sha256=SHA_A,
            manifest_sha256=SHA_B,
            pricing=PRICING,
            repeats=0,
            seed=1,
            created_at=UTC_NOW,
        )


def test_compare_run_artifacts_enforces_dataset_hash_mismatch_g02() -> None:
    cases = (EvalCase(case_id="c-1", query="q1", relevant_doc_ids=("d1",)),)
    baseline = execute_eval_run(
        run_id="base",
        provider_name="stub",
        provider=_FakeProvider(),
        cases=cases,
        dataset_sha256=SHA_A,
        manifest_sha256=SHA_B,
        pricing=PRICING,
        repeats=2,
        seed=1,
        created_at=UTC_NOW,
    )
    candidate_same = execute_eval_run(
        run_id="cand-same",
        provider_name="stub",
        provider=_FakeProvider(),
        cases=cases,
        dataset_sha256=SHA_A,
        manifest_sha256=SHA_B,
        pricing=PRICING,
        repeats=2,
        seed=2,
        created_at=UTC_NOW,
    )
    candidate_diff = execute_eval_run(
        run_id="cand-diff",
        provider_name="stub",
        provider=_FakeProvider(),
        cases=cases,
        dataset_sha256="c" * 64,
        manifest_sha256=SHA_B,
        pricing=PRICING,
        repeats=2,
        seed=2,
        created_at=UTC_NOW,
    )
    policy = RatchetPolicy(thresholds=(("recall@5", Decimal("0.800000")),))

    ok = compare_run_artifacts(baseline, candidate_same, policy)
    assert isinstance(ok, ComparisonReport)
    assert ok.dataset_mismatch is False
    assert ok.decision.status is GateStatus.PASS
    assert ok.decision.exit_code == 0

    blocked = compare_run_artifacts(baseline, candidate_diff, policy)
    assert blocked.dataset_mismatch is True
    assert blocked.decision.status is GateStatus.BLOCK
    assert blocked.decision.exit_code == 1

    warned = compare_run_artifacts(
        baseline,
        candidate_diff,
        policy,
        allow_dataset_mismatch=True,
    )
    assert warned.dataset_mismatch is True
    assert warned.decision.status is GateStatus.WARN
    assert warned.decision.exit_code == 0

    strict = compare_run_artifacts(
        baseline,
        candidate_diff,
        policy,
        allow_dataset_mismatch=True,
        strict_warn=True,
    )
    assert strict.decision.status is GateStatus.WARN
    assert strict.decision.exit_code == 1


def test_execute_eval_run_uses_dynamic_recall_k_label() -> None:
    case = EvalCase(case_id="c-k3", query="q", relevant_doc_ids=("d1",))
    artifact = execute_eval_run(
        run_id="run-k3",
        provider_name="stub",
        provider=_FakeProvider(),
        cases=(case,),
        dataset_sha256=SHA_A,
        manifest_sha256=SHA_B,
        pricing=PRICING,
        repeats=1,
        seed=1,
        k=3,
        created_at=UTC_NOW,
    )
    assert "recall@3" in artifact.metric_samples
    assert "recall@5" not in artifact.metric_samples
