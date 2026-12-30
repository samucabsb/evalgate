"""Pure domain models, metrics, statistics, economics, and ratchet gate rules."""

from evalgate.domain.economics import compute_cost_report, compute_task_cost_usd
from evalgate.domain.models import (
    MAX_REGEX_PATTERN_LENGTH,
    QUANT_6,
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
    require_finite_decimal,
)

__all__ = [
    "MAX_REGEX_PATTERN_LENGTH",
    "QUANT_6",
    "ComparisonVerdict",
    "CostReport",
    "DomainValidationError",
    "EvalCase",
    "EvalRun",
    "GateStatus",
    "MetricResult",
    "PricingTable",
    "RatchetPolicy",
    "TaskExecution",
    "TokenUsage",
    "compute_cost_report",
    "compute_task_cost_usd",
    "ensure_utc",
    "format_decimal",
    "quantize_decimal",
    "require_finite_decimal",
]
