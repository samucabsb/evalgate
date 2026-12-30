"""Empirical noise floor estimation and Decimal metric comparison (pure stdlib)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from evalgate.domain.models import (
    ComparisonVerdict,
    DomainValidationError,
    quantize_decimal,
    require_finite_decimal,
)

_ZERO = Decimal("0")
_TWO = Decimal("2")


@dataclass(frozen=True, slots=True)
class NoiseEstimate:
    """Summary statistics and half-range noise floor across repeated runs (G-01)."""

    sample_count: int
    mean: Decimal
    minimum: Decimal
    maximum: Decimal
    noise_floor: Decimal | None


@dataclass(frozen=True, slots=True)
class MetricComparison:
    """Noise-aware comparison between baseline and candidate repeated runs."""

    name: str
    baseline: NoiseEstimate
    candidate: NoiseEstimate
    delta: Decimal
    effective_noise_floor: Decimal | None
    higher_is_better: bool
    verdict: ComparisonVerdict


def compute_noise_floor(samples: Sequence[Decimal]) -> NoiseEstimate:
    """Compute mean, bounds, and half-range noise floor (None when N == 1)."""
    if not samples:
        raise DomainValidationError("samples must not be empty")

    checked = [require_finite_decimal(sample, "sample", allow_negative=True) for sample in samples]
    count = len(checked)
    minimum = min(checked)
    maximum = max(checked)
    mean = sum(checked, _ZERO) / Decimal(count)
    noise_floor = None if count == 1 else quantize_decimal((maximum - minimum) / _TWO)

    return NoiseEstimate(
        sample_count=count,
        mean=quantize_decimal(mean),
        minimum=quantize_decimal(minimum),
        maximum=quantize_decimal(maximum),
        noise_floor=noise_floor,
    )


def compare_metric(
    name: str,
    baseline_samples: Sequence[Decimal],
    candidate_samples: Sequence[Decimal],
    *,
    higher_is_better: bool = True,
) -> MetricComparison:
    """Compare baseline vs candidate samples without turning noise into improvement."""
    if not name or not name.strip():
        raise DomainValidationError("name must not be blank")

    baseline = compute_noise_floor(baseline_samples)
    candidate = compute_noise_floor(candidate_samples)
    delta = quantize_decimal(candidate.mean - baseline.mean)

    if baseline.noise_floor is None or candidate.noise_floor is None:
        return MetricComparison(
            name=name,
            baseline=baseline,
            candidate=candidate,
            delta=delta,
            effective_noise_floor=None,
            higher_is_better=higher_is_better,
            verdict=ComparisonVerdict.SINGLE_RUN_NO_NOISE_ESTIMATE,
        )

    effective_noise = max(baseline.noise_floor, candidate.noise_floor)
    if delta == _ZERO:
        verdict = ComparisonVerdict.UNCHANGED
    elif abs(delta) <= effective_noise:
        verdict = ComparisonVerdict.INCONCLUSIVE_WITHIN_NOISE
    elif (higher_is_better and delta > _ZERO) or (not higher_is_better and delta < _ZERO):
        verdict = ComparisonVerdict.IMPROVED
    else:
        verdict = ComparisonVerdict.REGRESSED

    return MetricComparison(
        name=name,
        baseline=baseline,
        candidate=candidate,
        delta=delta,
        effective_noise_floor=effective_noise,
        higher_is_better=higher_is_better,
        verdict=verdict,
    )
