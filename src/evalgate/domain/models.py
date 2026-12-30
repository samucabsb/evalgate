"""Immutable pure-stdlib domain models and strict validation helpers for EvalGate."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

QUANT_6 = Decimal("0.000001")
MAX_REGEX_PATTERN_LENGTH = 200
_SHA256_RE = re.compile(r"[0-9a-f]{64}")


class DomainValidationError(ValueError):
    """Raised when a domain invariant or input contract is violated."""


class GateStatus(StrEnum):
    """Final ratchet gate status for a run comparison."""

    PASS = "PASS"
    WARN = "WARN"
    BLOCK = "BLOCK"


class ComparisonVerdict(StrEnum):
    """Per-metric or per-case comparison classification."""

    IMPROVED = "IMPROVED"
    REGRESSED = "REGRESSED"
    UNCHANGED = "UNCHANGED"
    INCONCLUSIVE_WITHIN_NOISE = "INCONCLUSIVE_WITHIN_NOISE"
    SINGLE_RUN_NO_NOISE_ESTIMATE = "SINGLE_RUN_NO_NOISE_ESTIMATE"
    RESOLVED_KNOWN_FAILURE = "RESOLVED_KNOWN_FAILURE"


def ensure_utc(dt: datetime) -> datetime:
    """Validate that a datetime is timezone-aware and normalize it to UTC."""
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise DomainValidationError("datetime must be timezone-aware (UTC)")
    return dt.astimezone(UTC)


def require_finite_decimal(
    value: Decimal,
    field_name: str,
    *,
    allow_negative: bool = False,
) -> Decimal:
    """Ensure a value is a finite Decimal (never float/NaN/Infinity)."""
    if not isinstance(value, Decimal):
        raise DomainValidationError(f"{field_name} must be a Decimal, got {type(value).__name__}")
    if not value.is_finite():
        raise DomainValidationError(f"{field_name} must be a finite Decimal")
    if not allow_negative and value < Decimal("0"):
        raise DomainValidationError(f"{field_name} must be non-negative")
    return value


def quantize_decimal(value: Decimal) -> Decimal:
    """Quantize a finite Decimal to 6 decimal places using ROUND_HALF_UP."""
    checked = require_finite_decimal(value, "value", allow_negative=True)
    return checked.quantize(QUANT_6, rounding=ROUND_HALF_UP)


def format_decimal(value: Decimal) -> str:
    """Serialize a finite Decimal as a 6-decimal-place string (ROUND_HALF_UP)."""
    return f"{quantize_decimal(value):.6f}"


def _require_non_blank(value: str, field_name: str) -> str:
    if not value or not value.strip():
        raise DomainValidationError(f"{field_name} must not be blank")
    return value


def _require_non_negative_int(value: int, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise DomainValidationError(f"{field_name} must be an int (not bool)")
    if value < 0:
        raise DomainValidationError(f"{field_name} must be non-negative")
    return value


def _require_sha256(value: str, field_name: str) -> str:
    if not _SHA256_RE.fullmatch(value):
        raise DomainValidationError(f"{field_name} must be a 64-char lowercase hex SHA-256")
    return value


def _validate_patterns(patterns: tuple[str, ...], field_name: str) -> None:
    for pattern in patterns:
        if len(pattern) > MAX_REGEX_PATTERN_LENGTH:
            raise DomainValidationError(
                f"{field_name} pattern length exceeds {MAX_REGEX_PATTERN_LENGTH} chars"
            )


@dataclass(frozen=True, slots=True)
class PricingTable:
    """Per-1M-token pricing rates stored strictly as non-negative finite Decimals."""

    input_per_1m: Decimal
    cached_input_per_1m: Decimal
    output_per_1m: Decimal

    def __post_init__(self) -> None:
        require_finite_decimal(self.input_per_1m, "input_per_1m")
        require_finite_decimal(self.cached_input_per_1m, "cached_input_per_1m")
        require_finite_decimal(self.output_per_1m, "output_per_1m")


@dataclass(frozen=True, slots=True)
class TokenUsage:
    """Token counts for a single model execution."""

    tokens_in: int
    tokens_out: int
    cached_tokens: int = 0

    def __post_init__(self) -> None:
        _require_non_negative_int(self.tokens_in, "tokens_in")
        _require_non_negative_int(self.tokens_out, "tokens_out")
        _require_non_negative_int(self.cached_tokens, "cached_tokens")
        if self.cached_tokens > self.tokens_in:
            raise DomainValidationError("cached_tokens must not exceed tokens_in")


@dataclass(frozen=True, slots=True)
class EvalCase:
    """Single Golden Set evaluation case."""

    case_id: str
    query: str
    relevant_doc_ids: tuple[str, ...] = ()
    evidence_ids: tuple[str, ...] = ()
    expected_schema: tuple[tuple[str, str], ...] = ()
    required_patterns: tuple[str, ...] = ()
    forbidden_patterns: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _require_non_blank(self.case_id, "case_id")
        _validate_patterns(self.required_patterns, "required_patterns")
        _validate_patterns(self.forbidden_patterns, "forbidden_patterns")


@dataclass(frozen=True, slots=True)
class MetricResult:
    """Single named evaluation metric with optional finite Decimal value."""

    name: str
    value: Decimal | None

    def __post_init__(self) -> None:
        _require_non_blank(self.name, "name")
        if self.value is not None:
            require_finite_decimal(self.value, "value", allow_negative=True)


@dataclass(frozen=True, slots=True)
class TaskExecution:
    """Recorded execution result for one case and repeat index."""

    case_id: str
    repeat_index: int
    output_text: str
    retrieved_doc_ids: tuple[str, ...]
    usage: TokenUsage
    latency_ms: Decimal
    ttft_ms: Decimal
    succeeded: bool

    def __post_init__(self) -> None:
        _require_non_blank(self.case_id, "case_id")
        _require_non_negative_int(self.repeat_index, "repeat_index")
        require_finite_decimal(self.latency_ms, "latency_ms")
        require_finite_decimal(self.ttft_ms, "ttft_ms")
        if self.ttft_ms > self.latency_ms:
            raise DomainValidationError("ttft_ms must not exceed latency_ms")


@dataclass(frozen=True, slots=True)
class CostReport:
    """Aggregated unit-economics report quantized to 6 decimal places."""

    task_count: int
    succeeded_tasks: int
    tokens_in: int
    tokens_out: int
    cached_tokens: int
    cache_hit_ratio: Decimal
    total_usd: Decimal
    usd_per_task: Decimal
    cost_per_successful_task: Decimal | None

    def __post_init__(self) -> None:
        _require_non_negative_int(self.task_count, "task_count")
        _require_non_negative_int(self.succeeded_tasks, "succeeded_tasks")
        _require_non_negative_int(self.tokens_in, "tokens_in")
        _require_non_negative_int(self.tokens_out, "tokens_out")
        _require_non_negative_int(self.cached_tokens, "cached_tokens")
        require_finite_decimal(self.cache_hit_ratio, "cache_hit_ratio")
        require_finite_decimal(self.total_usd, "total_usd")
        require_finite_decimal(self.usd_per_task, "usd_per_task")
        if self.cost_per_successful_task is not None:
            require_finite_decimal(self.cost_per_successful_task, "cost_per_successful_task")
        if self.succeeded_tasks > self.task_count:
            raise DomainValidationError("succeeded_tasks must not exceed task_count")
        if self.cached_tokens > self.tokens_in:
            raise DomainValidationError("cached_tokens must not exceed tokens_in")
        if self.succeeded_tasks == 0 and self.cost_per_successful_task is not None:
            raise DomainValidationError(
                "cost_per_successful_task must be None when succeeded_tasks == 0"
            )
        if self.succeeded_tasks > 0 and self.cost_per_successful_task is None:
            raise DomainValidationError(
                "cost_per_successful_task is required when succeeded_tasks > 0"
            )

    def to_dict(self) -> dict[str, int | str | None]:
        """Serialize report to JSON-compatible dict with 6dp Decimal strings (G-07)."""
        return {
            "task_count": self.task_count,
            "succeeded_tasks": self.succeeded_tasks,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "cached_tokens": self.cached_tokens,
            "cache_hit_ratio": format_decimal(self.cache_hit_ratio),
            "total_usd": format_decimal(self.total_usd),
            "usd_per_task": format_decimal(self.usd_per_task),
            "cost_per_successful_task": (
                None
                if self.cost_per_successful_task is None
                else format_decimal(self.cost_per_successful_task)
            ),
        }


def _require_unique_names(names: tuple[str, ...], field_name: str) -> set[str]:
    seen: set[str] = set()
    for name in names:
        _require_non_blank(name, field_name)
        if name in seen:
            raise DomainValidationError(f"duplicate {field_name}: '{name}'")
        seen.add(name)
    return seen


@dataclass(frozen=True, slots=True)
class RatchetPolicy:
    """Ratchet policy defining thresholds, known floors, and tracked known failures."""

    thresholds: tuple[tuple[str, Decimal], ...] = ()
    known_floor: tuple[tuple[str, Decimal], ...] = ()
    known_failure: tuple[str, ...] = ()
    lower_is_better: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        threshold_map: dict[str, Decimal] = {}
        for name, val in self.thresholds:
            _require_non_blank(name, "threshold name")
            if name in threshold_map:
                raise DomainValidationError(f"duplicate threshold name: '{name}'")
            threshold_map[name] = require_finite_decimal(
                val, f"threshold[{name}]", allow_negative=True
            )

        lower_set = _require_unique_names(self.lower_is_better, "lower_is_better")
        _require_unique_names(self.known_failure, "known_failure case_id")

        seen_floors: set[str] = set()
        for name, floor_val in self.known_floor:
            _require_non_blank(name, "known_floor name")
            if name in seen_floors:
                raise DomainValidationError(f"duplicate known_floor name: '{name}'")
            seen_floors.add(name)
            checked_floor = require_finite_decimal(
                floor_val, f"known_floor[{name}]", allow_negative=True
            )
            if name not in threshold_map:
                raise DomainValidationError(
                    f"known_floor '{name}' must reference a metric in thresholds"
                )
            threshold_val = threshold_map[name]
            if name in lower_set and checked_floor < threshold_val:
                raise DomainValidationError(
                    f"known_floor '{name}' ({checked_floor}) must be >= threshold ({threshold_val})"
                )
            if name not in lower_set and checked_floor > threshold_val:
                raise DomainValidationError(
                    f"known_floor '{name}' ({checked_floor}) must be <= threshold ({threshold_val})"
                )


@dataclass(frozen=True, slots=True)
class EvalRun:
    """Immutable snapshot of an evaluation run."""

    run_id: str
    provider: str
    dataset_sha256: str
    manifest_sha256: str
    created_at: datetime
    repeats: int
    seed: int
    tasks: tuple[TaskExecution, ...]
    metrics: tuple[MetricResult, ...] = ()

    def __post_init__(self) -> None:
        _require_non_blank(self.run_id, "run_id")
        _require_non_blank(self.provider, "provider")
        _require_sha256(self.dataset_sha256, "dataset_sha256")
        _require_sha256(self.manifest_sha256, "manifest_sha256")
        object.__setattr__(self, "created_at", ensure_utc(self.created_at))
        if isinstance(self.repeats, bool) or not isinstance(self.repeats, int) or self.repeats < 1:
            raise DomainValidationError("repeats must be an integer >= 1")
        if isinstance(self.seed, bool) or not isinstance(self.seed, int):
            raise DomainValidationError("seed must be an int (not bool)")
        if not self.tasks:
            raise DomainValidationError("tasks must not be empty")
