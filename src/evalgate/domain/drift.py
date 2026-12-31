"""Deterministic pure-stdlib PSI drift detection using Decimal.ln() (zero float/math)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from evalgate.domain.models import (
    DomainValidationError,
    quantize_decimal,
    require_finite_decimal,
)

DEFAULT_PSI_EPSILON = Decimal("0.0001")
DEFAULT_MIN_SAMPLE_SIZE = 30
DEFAULT_WARN_THRESHOLD = Decimal("0.10")
DEFAULT_DRIFT_THRESHOLD = Decimal("0.25")
_ZERO = Decimal("0")


class DriftStatus(StrEnum):
    """Classification of Population Stability Index (PSI) drift."""

    OK = "OK"
    WARN = "WARN"
    DRIFT = "DRIFT"
    INSUFFICIENT_SAMPLE = "INSUFFICIENT_SAMPLE"


@dataclass(frozen=True, slots=True)
class DriftReport:
    """Immutable PSI drift computation result."""

    psi: Decimal | None
    status: DriftStatus
    expected_total: int
    actual_total: int
    min_sample_size: int
    bin_count: int


def _validate_counts(counts: Sequence[int], field_name: str) -> list[int]:
    checked: list[int] = []
    for idx, value in enumerate(counts):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise DomainValidationError(f"{field_name}[{idx}] must be a non-negative int")
        checked.append(value)
    return checked


def compute_psi(
    expected_counts: Sequence[int],
    actual_counts: Sequence[int],
    *,
    min_sample_size: int = DEFAULT_MIN_SAMPLE_SIZE,
    epsilon: Decimal = DEFAULT_PSI_EPSILON,
    warn_threshold: Decimal = DEFAULT_WARN_THRESHOLD,
    drift_threshold: Decimal = DEFAULT_DRIFT_THRESHOLD,
) -> DriftReport:
    """Compute Population Stability Index strictly with Decimal arithmetic and Decimal.ln()."""
    if len(expected_counts) != len(actual_counts):
        raise DomainValidationError("expected_counts and actual_counts must have equal length")
    if len(expected_counts) < 2:
        raise DomainValidationError("at least 2 histogram bins are required for PSI")
    if isinstance(min_sample_size, bool) or not isinstance(min_sample_size, int):
        raise DomainValidationError("min_sample_size must be an integer")
    if min_sample_size < 1:
        raise DomainValidationError("min_sample_size must be >= 1")

    eps = require_finite_decimal(epsilon, "epsilon")
    if eps <= _ZERO:
        raise DomainValidationError("epsilon must be strictly positive")
    warn_th = require_finite_decimal(warn_threshold, "warn_threshold")
    drift_th = require_finite_decimal(drift_threshold, "drift_threshold")
    if warn_th >= drift_th:
        raise DomainValidationError("warn_threshold must be strictly less than drift_threshold")

    exp_vals = _validate_counts(expected_counts, "expected_counts")
    act_vals = _validate_counts(actual_counts, "actual_counts")
    exp_total = sum(exp_vals)
    act_total = sum(act_vals)

    if exp_total < min_sample_size or act_total < min_sample_size:
        return DriftReport(
            psi=None,
            status=DriftStatus.INSUFFICIENT_SAMPLE,
            expected_total=exp_total,
            actual_total=act_total,
            min_sample_size=min_sample_size,
            bin_count=len(exp_vals),
        )

    exp_denom = Decimal(exp_total)
    act_denom = Decimal(act_total)
    total_psi = _ZERO
    for exp_count, act_count in zip(exp_vals, act_vals, strict=True):
        exp_prop = (Decimal(exp_count) / exp_denom) if exp_count > 0 else eps
        act_prop = (Decimal(act_count) / act_denom) if act_count > 0 else eps
        if exp_prop <= _ZERO:
            exp_prop = eps
        if act_prop <= _ZERO:
            act_prop = eps
        ratio = act_prop / exp_prop
        total_psi += (act_prop - exp_prop) * ratio.ln()

    quantized = quantize_decimal(total_psi)
    if quantized >= drift_th:
        status = DriftStatus.DRIFT
    elif quantized >= warn_th:
        status = DriftStatus.WARN
    else:
        status = DriftStatus.OK

    return DriftReport(
        psi=quantized,
        status=status,
        expected_total=exp_total,
        actual_total=act_total,
        min_sample_size=min_sample_size,
        bin_count=len(exp_vals),
    )
