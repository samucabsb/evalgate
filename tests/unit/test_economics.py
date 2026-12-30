"""Unit tests for exact Decimal unit economics and JSON serialization."""

import json
from decimal import Decimal

import pytest

from evalgate.domain.economics import compute_cost_report, compute_task_cost_usd
from evalgate.domain.models import (
    DomainValidationError,
    PricingTable,
    TaskExecution,
    TokenUsage,
)


def _make_task(
    case_id: str,
    *,
    tokens_in: int,
    tokens_out: int,
    cached_tokens: int = 0,
    succeeded: bool = True,
) -> TaskExecution:
    return TaskExecution(
        case_id=case_id,
        repeat_index=0,
        output_text="ok",
        retrieved_doc_ids=(),
        usage=TokenUsage(
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cached_tokens=cached_tokens,
        ),
        latency_ms=Decimal("100"),
        ttft_ms=Decimal("20"),
        succeeded=succeeded,
    )


def test_compute_task_cost_usd_separates_uncached_cached_and_output_tokens() -> None:
    pricing = PricingTable(
        input_per_1m=Decimal("2.00"),
        cached_input_per_1m=Decimal("0.50"),
        output_per_1m=Decimal("8.00"),
    )
    usage = TokenUsage(tokens_in=1_000, tokens_out=500, cached_tokens=400)
    # uncached = 600*2/1e6 = 0.0012; cached = 400*0.5/1e6 = 0.0002; out = 500*8/1e6 = 0.004
    assert compute_task_cost_usd(usage, pricing) == Decimal("0.0054")


def test_compute_cost_report_avoids_intermediate_rounding_drift() -> None:
    # Each task costs 0.0000004 USD (rounds to 0.000000 individually).
    # 10 tasks must sum to 0.000004 USD, not 0.000000 USD.
    tiny_pricing = PricingTable(
        input_per_1m=Decimal("0.40"),
        cached_input_per_1m=Decimal("0.00"),
        output_per_1m=Decimal("0.00"),
    )
    tiny_tasks = [_make_task(f"c-{i}", tokens_in=1, tokens_out=0) for i in range(10)]
    report = compute_cost_report(tiny_tasks, tiny_pricing)
    assert report.total_usd == Decimal("0.000004")
    assert report.usd_per_task == Decimal("0.000000")
    assert report.cost_per_successful_task == Decimal("0.000000")


def test_compute_cost_report_partial_success_and_cache_hit_ratio() -> None:
    pricing = PricingTable(
        input_per_1m=Decimal("1.00"),
        cached_input_per_1m=Decimal("0.25"),
        output_per_1m=Decimal("4.00"),
    )
    tasks = [
        _make_task("c-1", tokens_in=1_000, tokens_out=250, cached_tokens=500, succeeded=True),
        _make_task("c-2", tokens_in=1_000, tokens_out=250, cached_tokens=0, succeeded=False),
    ]
    # c-1: (500*1 + 500*0.25 + 250*4)/1e6 = 1625/1e6 = 0.001625
    # c-2: (1000*1 + 0 + 250*4)/1e6 = 2000/1e6 = 0.002000
    # total = 0.003625, usd_per_task = 0.0018125 -> 0.001813 (ROUND_HALF_UP)
    report = compute_cost_report(tasks, pricing)
    assert report.task_count == 2
    assert report.succeeded_tasks == 1
    assert report.tokens_in == 2_000
    assert report.tokens_out == 500
    assert report.cached_tokens == 500
    assert report.cache_hit_ratio == Decimal("0.250000")
    assert report.total_usd == Decimal("0.003625")
    assert report.usd_per_task == Decimal("0.001813")
    assert report.cost_per_successful_task == Decimal("0.003625")


def test_compute_cost_report_zero_successes_and_zero_input_tokens() -> None:
    pricing = PricingTable(
        input_per_1m=Decimal("1.00"),
        cached_input_per_1m=Decimal("0.50"),
        output_per_1m=Decimal("2.00"),
    )
    tasks = [_make_task("c-1", tokens_in=0, tokens_out=100, cached_tokens=0, succeeded=False)]
    report = compute_cost_report(tasks, pricing)
    assert report.cache_hit_ratio == Decimal("0.000000")
    assert report.total_usd == Decimal("0.000200")
    assert report.cost_per_successful_task is None

    payload = report.to_dict()
    encoded = json.dumps(payload)
    decoded = json.loads(encoded)
    assert decoded["cache_hit_ratio"] == "0.000000"
    assert decoded["total_usd"] == "0.000200"
    assert decoded["usd_per_task"] == "0.000200"
    assert decoded["cost_per_successful_task"] is None


def test_compute_cost_report_rejects_empty_tasks() -> None:
    pricing = PricingTable(
        input_per_1m=Decimal("1.00"),
        cached_input_per_1m=Decimal("0.50"),
        output_per_1m=Decimal("2.00"),
    )
    with pytest.raises(DomainValidationError, match="tasks"):
        compute_cost_report([], pricing)
