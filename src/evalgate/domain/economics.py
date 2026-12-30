"""Exact Decimal unit-economics calculations for evaluation runs."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from evalgate.domain.models import (
    CostReport,
    DomainValidationError,
    PricingTable,
    TaskExecution,
    TokenUsage,
    quantize_decimal,
)

ONE_MILLION = Decimal("1000000")
_ZERO = Decimal("0")


def compute_task_cost_usd(usage: TokenUsage, pricing: PricingTable) -> Decimal:
    """Compute exact unrounded USD cost for a single task execution."""
    uncached_in = usage.tokens_in - usage.cached_tokens
    input_cost = Decimal(uncached_in) * pricing.input_per_1m / ONE_MILLION
    cached_cost = Decimal(usage.cached_tokens) * pricing.cached_input_per_1m / ONE_MILLION
    output_cost = Decimal(usage.tokens_out) * pricing.output_per_1m / ONE_MILLION
    return input_cost + cached_cost + output_cost


def compute_cost_report(tasks: Sequence[TaskExecution], pricing: PricingTable) -> CostReport:
    """Aggregate exact task costs into a quantized 6-decimal CostReport."""
    if not tasks:
        raise DomainValidationError("tasks must not be empty")

    task_count = len(tasks)
    succeeded_tasks = 0
    tokens_in = 0
    tokens_out = 0
    cached_tokens = 0
    exact_total = _ZERO

    for task in tasks:
        if task.succeeded:
            succeeded_tasks += 1
        tokens_in += task.usage.tokens_in
        tokens_out += task.usage.tokens_out
        cached_tokens += task.usage.cached_tokens
        exact_total += compute_task_cost_usd(task.usage, pricing)

    cache_hit_ratio = (
        quantize_decimal(_ZERO)
        if tokens_in == 0
        else quantize_decimal(Decimal(cached_tokens) / Decimal(tokens_in))
    )
    total_usd = quantize_decimal(exact_total)
    usd_per_task = quantize_decimal(exact_total / Decimal(task_count))
    cost_per_successful_task = (
        None if succeeded_tasks == 0 else quantize_decimal(exact_total / Decimal(succeeded_tasks))
    )

    return CostReport(
        task_count=task_count,
        succeeded_tasks=succeeded_tasks,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cached_tokens=cached_tokens,
        cache_hit_ratio=cache_hit_ratio,
        total_usd=total_usd,
        usd_per_task=usd_per_task,
        cost_per_successful_task=cost_per_successful_task,
    )
