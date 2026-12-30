"""Unit tests for immutable EvalGate domain models and validation invariants."""

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest

from evalgate.domain.models import (
    MAX_REGEX_PATTERN_LENGTH,
    ComparisonVerdict,
    CostReport,
    DomainValidationError,
    EvalCase,
    EvalRun,
    GateStatus,
    MetricResult,
    PricingTable,
    RatchetPolicy,
    TaskExecution,
    TokenUsage,
    ensure_utc,
    format_decimal,
    quantize_decimal,
)

VALID_SHA = "a" * 64
UTC_NOW = datetime(2026, 12, 30, 15, 0, tzinfo=UTC)


def _sample_usage() -> TokenUsage:
    return TokenUsage(tokens_in=100, tokens_out=50, cached_tokens=20)


def _sample_task(case_id: str = "case-1", *, succeeded: bool = True) -> TaskExecution:
    return TaskExecution(
        case_id=case_id,
        repeat_index=0,
        output_text="ok",
        retrieved_doc_ids=("doc-1",),
        usage=_sample_usage(),
        latency_ms=Decimal("120.50"),
        ttft_ms=Decimal("30.00"),
        succeeded=succeeded,
    )


def test_domain_validation_error_inherits_value_error() -> None:
    assert issubclass(DomainValidationError, ValueError)


def test_enums_expose_expected_members() -> None:
    assert {s.value for s in GateStatus} == {"PASS", "WARN", "BLOCK"}
    assert {v.value for v in ComparisonVerdict} == {
        "IMPROVED",
        "REGRESSED",
        "UNCHANGED",
        "INCONCLUSIVE_WITHIN_NOISE",
        "SINGLE_RUN_NO_NOISE_ESTIMATE",
        "RESOLVED_KNOWN_FAILURE",
    }


def test_ensure_utc_rejects_naive_and_normalizes_aware_datetimes() -> None:
    with pytest.raises(DomainValidationError, match="UTC"):
        ensure_utc(datetime(2026, 12, 30, 12, 0))

    br_tz = timezone(timedelta(hours=-3))
    normalized = ensure_utc(datetime(2026, 12, 30, 12, 0, tzinfo=br_tz))
    assert normalized.tzinfo == UTC
    assert normalized == datetime(2026, 12, 30, 15, 0, tzinfo=UTC)


def test_quantize_and_format_decimal_use_round_half_up_six_places() -> None:
    assert quantize_decimal(Decimal("0.0000015")) == Decimal("0.000002")
    assert format_decimal(Decimal("0.0000015")) == "0.000002"
    assert format_decimal(Decimal("1.2")) == "1.200000"


@pytest.mark.parametrize(
    "bad_value",
    [0.5, Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")],
)
def test_decimal_helpers_reject_float_and_non_finite_values(bad_value: Any) -> None:
    with pytest.raises(DomainValidationError):
        quantize_decimal(bad_value)


def test_pricing_table_validation_and_immutability() -> None:
    pricing = PricingTable(
        input_per_1m=Decimal("1.50"),
        cached_input_per_1m=Decimal("0.50"),
        output_per_1m=Decimal("6.00"),
    )
    with pytest.raises(FrozenInstanceError):
        pricing.input_per_1m = Decimal("2.00")  # type: ignore[misc]

    for kwargs in (
        {"input_per_1m": 1.5, "cached_input_per_1m": Decimal("0"), "output_per_1m": Decimal("1")},
        {
            "input_per_1m": Decimal("-0.01"),
            "cached_input_per_1m": Decimal("0"),
            "output_per_1m": Decimal("1"),
        },
        {
            "input_per_1m": Decimal("NaN"),
            "cached_input_per_1m": Decimal("0"),
            "output_per_1m": Decimal("1"),
        },
        {
            "input_per_1m": Decimal("1"),
            "cached_input_per_1m": Decimal("0"),
            "output_per_1m": Decimal("Infinity"),
        },
    ):
        with pytest.raises(DomainValidationError):
            PricingTable(**kwargs)


def test_token_usage_validation_and_bool_rejection() -> None:
    usage = _sample_usage()
    with pytest.raises(FrozenInstanceError):
        usage.tokens_in = 10  # type: ignore[misc]

    with pytest.raises(DomainValidationError, match="tokens_in"):
        TokenUsage(tokens_in=-1, tokens_out=0, cached_tokens=0)

    with pytest.raises(DomainValidationError, match="tokens_out"):
        TokenUsage(tokens_in=10, tokens_out=-1, cached_tokens=0)

    with pytest.raises(DomainValidationError, match="cached_tokens"):
        TokenUsage(tokens_in=10, tokens_out=0, cached_tokens=-1)

    with pytest.raises(DomainValidationError, match="cached_tokens"):
        TokenUsage(tokens_in=10, tokens_out=0, cached_tokens=11)

    with pytest.raises(DomainValidationError, match="bool"):
        TokenUsage(tokens_in=True, tokens_out=0, cached_tokens=0)

    with pytest.raises(DomainValidationError, match="bool"):
        TokenUsage(tokens_in=10, tokens_out=False, cached_tokens=0)

    with pytest.raises(DomainValidationError, match="bool"):
        TokenUsage(tokens_in=10, tokens_out=0, cached_tokens=True)


def test_eval_case_validation_and_regex_cap() -> None:
    case = EvalCase(
        case_id="rag-01",
        query="Is a guarantor required?",
        relevant_doc_ids=("doc-1",),
        required_patterns=(r"not required",),
        forbidden_patterns=(r"always required",),
    )
    with pytest.raises(FrozenInstanceError):
        case.case_id = "other"  # type: ignore[misc]

    with pytest.raises(DomainValidationError, match="case_id"):
        EvalCase(case_id="   ", query="q")

    too_long = "a" * (MAX_REGEX_PATTERN_LENGTH + 1)
    with pytest.raises(DomainValidationError, match="200"):
        EvalCase(case_id="c1", query="q", required_patterns=(too_long,))

    with pytest.raises(DomainValidationError, match="200"):
        EvalCase(case_id="c2", query="q", forbidden_patterns=(too_long,))


def test_metric_result_validation_and_immutability() -> None:
    metric = MetricResult(name="recall@5", value=Decimal("0.8"))
    assert metric.value == Decimal("0.8")
    assert MetricResult(name="mrr", value=None).value is None

    with pytest.raises(FrozenInstanceError):
        metric.name = "other"  # type: ignore[misc]

    with pytest.raises(DomainValidationError, match="name"):
        MetricResult(name="", value=Decimal("0.5"))

    with pytest.raises(DomainValidationError):
        MetricResult(name="m", value=0.5)  # type: ignore[arg-type]

    with pytest.raises(DomainValidationError):
        MetricResult(name="m", value=Decimal("NaN"))


def test_task_execution_latency_invariants_and_immutability() -> None:
    task = _sample_task()
    with pytest.raises(FrozenInstanceError):
        task.succeeded = False  # type: ignore[misc]

    with pytest.raises(DomainValidationError, match="latency_ms"):
        TaskExecution(
            case_id="c1",
            repeat_index=0,
            output_text="x",
            retrieved_doc_ids=(),
            usage=_sample_usage(),
            latency_ms=Decimal("-1"),
            ttft_ms=Decimal("0"),
            succeeded=True,
        )

    with pytest.raises(DomainValidationError, match="ttft_ms"):
        TaskExecution(
            case_id="c1",
            repeat_index=0,
            output_text="x",
            retrieved_doc_ids=(),
            usage=_sample_usage(),
            latency_ms=Decimal("50"),
            ttft_ms=Decimal("60"),
            succeeded=True,
        )

    with pytest.raises(DomainValidationError, match="repeat_index"):
        TaskExecution(
            case_id="c1",
            repeat_index=-1,
            output_text="x",
            retrieved_doc_ids=(),
            usage=_sample_usage(),
            latency_ms=Decimal("50"),
            ttft_ms=Decimal("10"),
            succeeded=True,
        )


def test_cost_report_and_ratchet_policy_are_frozen() -> None:
    report = CostReport(
        task_count=1,
        succeeded_tasks=1,
        tokens_in=100,
        tokens_out=50,
        cached_tokens=20,
        cache_hit_ratio=Decimal("0.200000"),
        total_usd=Decimal("0.001000"),
        usd_per_task=Decimal("0.001000"),
        cost_per_successful_task=Decimal("0.001000"),
    )
    policy = RatchetPolicy(
        thresholds=(("recall@5", Decimal("0.800000")),),
        known_floor=(("recall@5", Decimal("0.750000")),),
        known_failure=("case-known-1",),
    )
    with pytest.raises(FrozenInstanceError):
        report.task_count = 2  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        policy.known_failure = ()  # type: ignore[misc]


def test_eval_run_validation_and_immutability() -> None:
    run = EvalRun(
        run_id="run-001",
        provider="stub",
        dataset_sha256=VALID_SHA,
        manifest_sha256=VALID_SHA,
        created_at=UTC_NOW,
        repeats=2,
        seed=42,
        tasks=(_sample_task(),),
        metrics=(MetricResult(name="recall@5", value=Decimal("1")),),
    )
    with pytest.raises(FrozenInstanceError):
        run.repeats = 3  # type: ignore[misc]

    with pytest.raises(DomainValidationError, match="repeats"):
        EvalRun(
            run_id="r1",
            provider="stub",
            dataset_sha256=VALID_SHA,
            manifest_sha256=VALID_SHA,
            created_at=UTC_NOW,
            repeats=0,
            seed=1,
            tasks=(_sample_task(),),
        )

    with pytest.raises(DomainValidationError, match="seed"):
        EvalRun(
            run_id="r1",
            provider="stub",
            dataset_sha256=VALID_SHA,
            manifest_sha256=VALID_SHA,
            created_at=UTC_NOW,
            repeats=1,
            seed=True,
            tasks=(_sample_task(),),
        )

    with pytest.raises(DomainValidationError, match="dataset_sha256"):
        EvalRun(
            run_id="r1",
            provider="stub",
            dataset_sha256="not-a-sha",
            manifest_sha256=VALID_SHA,
            created_at=UTC_NOW,
            repeats=1,
            seed=1,
            tasks=(_sample_task(),),
        )

    with pytest.raises(DomainValidationError, match="manifest_sha256"):
        EvalRun(
            run_id="r1",
            provider="stub",
            dataset_sha256=VALID_SHA,
            manifest_sha256="A" * 64,
            created_at=UTC_NOW,
            repeats=1,
            seed=1,
            tasks=(_sample_task(),),
        )

    with pytest.raises(DomainValidationError, match="tasks"):
        EvalRun(
            run_id="r1",
            provider="stub",
            dataset_sha256=VALID_SHA,
            manifest_sha256=VALID_SHA,
            created_at=UTC_NOW,
            repeats=1,
            seed=1,
            tasks=(),
        )

    with pytest.raises(DomainValidationError, match="UTC"):
        EvalRun(
            run_id="r1",
            provider="stub",
            dataset_sha256=VALID_SHA,
            manifest_sha256=VALID_SHA,
            created_at=datetime(2026, 12, 30, 12, 0),
            repeats=1,
            seed=1,
            tasks=(_sample_task(),),
        )


@pytest.mark.parametrize("bad_sha", ["a" * 64 + "\n"])
def test_eval_run_rejects_sha256_with_trailing_newline(bad_sha: str) -> None:
    with pytest.raises(DomainValidationError, match="dataset_sha256"):
        EvalRun(
            run_id="r1",
            provider="stub",
            dataset_sha256=bad_sha,
            manifest_sha256=VALID_SHA,
            created_at=UTC_NOW,
            repeats=1,
            seed=1,
            tasks=(_sample_task(),),
        )

    with pytest.raises(DomainValidationError, match="manifest_sha256"):
        EvalRun(
            run_id="r1",
            provider="stub",
            dataset_sha256=VALID_SHA,
            manifest_sha256=bad_sha,
            created_at=UTC_NOW,
            repeats=1,
            seed=1,
            tasks=(_sample_task(),),
        )


@pytest.mark.parametrize("bad_repeats", [True, "2", 1.5])
def test_eval_run_rejects_non_int_repeats(bad_repeats: Any) -> None:
    with pytest.raises(DomainValidationError, match="repeats"):
        EvalRun(
            run_id="r1",
            provider="stub",
            dataset_sha256=VALID_SHA,
            manifest_sha256=VALID_SHA,
            created_at=UTC_NOW,
            repeats=bad_repeats,
            seed=1,
            tasks=(_sample_task(),),
        )


def test_cost_report_cross_field_invariants() -> None:
    with pytest.raises(DomainValidationError, match="succeeded_tasks"):
        CostReport(
            task_count=1,
            succeeded_tasks=2,
            tokens_in=100,
            tokens_out=50,
            cached_tokens=0,
            cache_hit_ratio=Decimal("0.000000"),
            total_usd=Decimal("0.001000"),
            usd_per_task=Decimal("0.001000"),
            cost_per_successful_task=Decimal("0.000500"),
        )

    with pytest.raises(DomainValidationError, match="cached_tokens"):
        CostReport(
            task_count=1,
            succeeded_tasks=1,
            tokens_in=100,
            tokens_out=50,
            cached_tokens=101,
            cache_hit_ratio=Decimal("1.000000"),
            total_usd=Decimal("0.001000"),
            usd_per_task=Decimal("0.001000"),
            cost_per_successful_task=Decimal("0.001000"),
        )

    with pytest.raises(DomainValidationError, match="cost_per_successful_task"):
        CostReport(
            task_count=1,
            succeeded_tasks=0,
            tokens_in=100,
            tokens_out=50,
            cached_tokens=0,
            cache_hit_ratio=Decimal("0.000000"),
            total_usd=Decimal("0.001000"),
            usd_per_task=Decimal("0.001000"),
            cost_per_successful_task=Decimal("0.001000"),
        )

    with pytest.raises(DomainValidationError, match="cost_per_successful_task"):
        CostReport(
            task_count=1,
            succeeded_tasks=1,
            tokens_in=100,
            tokens_out=50,
            cached_tokens=0,
            cache_hit_ratio=Decimal("0.000000"),
            total_usd=Decimal("0.001000"),
            usd_per_task=Decimal("0.001000"),
            cost_per_successful_task=None,
        )


def test_ratchet_policy_rejects_duplicates_and_incoherent_floors() -> None:
    # Duplicate keys across all policy collections
    with pytest.raises(DomainValidationError, match="duplicate"):
        RatchetPolicy(
            thresholds=(("recall@5", Decimal("0.80")), ("recall@5", Decimal("0.85"))),
        )

    with pytest.raises(DomainValidationError, match="duplicate"):
        RatchetPolicy(
            thresholds=(("recall@5", Decimal("0.80")),),
            known_floor=(("recall@5", Decimal("0.70")), ("recall@5", Decimal("0.75"))),
        )

    with pytest.raises(DomainValidationError, match="duplicate"):
        RatchetPolicy(known_failure=("c-1", "c-1"))

    with pytest.raises(DomainValidationError, match="duplicate"):
        RatchetPolicy(lower_is_better=("latency_p95_ms", "latency_p95_ms"))

    # known_floor must reference an existing threshold
    with pytest.raises(DomainValidationError, match="thresholds"):
        RatchetPolicy(
            thresholds=(("recall@5", Decimal("0.80")),),
            known_floor=(("mrr", Decimal("0.50")),),
        )

    # Higher-is-better: known_floor must be <= threshold
    with pytest.raises(DomainValidationError, match="known_floor"):
        RatchetPolicy(
            thresholds=(("recall@5", Decimal("0.80")),),
            known_floor=(("recall@5", Decimal("0.90")),),
        )

    # Lower-is-better: known_floor (ceiling) must be >= threshold
    with pytest.raises(DomainValidationError, match="known_floor"):
        RatchetPolicy(
            thresholds=(("latency_p95_ms", Decimal("200")),),
            known_floor=(("latency_p95_ms", Decimal("150")),),
            lower_is_better=("latency_p95_ms",),
        )

    valid_lower = RatchetPolicy(
        thresholds=(("latency_p95_ms", Decimal("200")),),
        known_floor=(("latency_p95_ms", Decimal("250")),),
        lower_is_better=("latency_p95_ms",),
    )
    assert valid_lower.lower_is_better == ("latency_p95_ms",)
