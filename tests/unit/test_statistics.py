"""Unit tests for empirical noise floor estimation and metric comparison."""

from dataclasses import FrozenInstanceError
from decimal import Decimal
from typing import Any

import pytest

from evalgate.domain.models import ComparisonVerdict, DomainValidationError
from evalgate.domain.statistics import (
    MetricComparison,
    NoiseEstimate,
    compare_metric,
    compute_noise_floor,
)


def test_compute_noise_floor_single_run_returns_none() -> None:
    est = compute_noise_floor((Decimal("0.8123456"),))
    assert isinstance(est, NoiseEstimate)
    assert est.sample_count == 1
    assert est.noise_floor is None
    assert est.mean == Decimal("0.812346")
    assert est.minimum == Decimal("0.812346")
    assert est.maximum == Decimal("0.812346")

    with pytest.raises(FrozenInstanceError):
        est.sample_count = 2  # type: ignore[misc]


def test_compute_noise_floor_multi_run_uses_half_range_decimal() -> None:
    est = compute_noise_floor((Decimal("0.80"), Decimal("0.84"), Decimal("0.82")))
    assert est.sample_count == 3
    assert est.minimum == Decimal("0.800000")
    assert est.maximum == Decimal("0.840000")
    assert est.mean == Decimal("0.820000")
    assert est.noise_floor == Decimal("0.020000")

    zero_var = compute_noise_floor((Decimal("0.90"), Decimal("0.90")))
    assert zero_var.noise_floor == Decimal("0.000000")


@pytest.mark.parametrize(
    "bad_samples",
    [
        (),
        (0.8,),
        (Decimal("NaN"),),
        (Decimal("Infinity"), Decimal("0.5")),
    ],
)
def test_compute_noise_floor_rejects_empty_float_and_non_finite(bad_samples: Any) -> None:
    with pytest.raises(DomainValidationError):
        compute_noise_floor(bad_samples)


def test_compare_metric_single_run_never_fakes_zero_noise() -> None:
    cmp_base = compare_metric("recall@5", (Decimal("0.80"),), (Decimal("0.85"), Decimal("0.85")))
    assert isinstance(cmp_base, MetricComparison)
    assert cmp_base.effective_noise_floor is None
    assert cmp_base.verdict is ComparisonVerdict.SINGLE_RUN_NO_NOISE_ESTIMATE
    assert cmp_base.delta == Decimal("0.050000")

    cmp_cand = compare_metric("recall@5", (Decimal("0.80"), Decimal("0.80")), (Decimal("0.85"),))
    assert cmp_cand.effective_noise_floor is None
    assert cmp_cand.verdict is ComparisonVerdict.SINGLE_RUN_NO_NOISE_ESTIMATE

    with pytest.raises(FrozenInstanceError):
        cmp_base.verdict = ComparisonVerdict.IMPROVED  # type: ignore[misc]


def test_compare_metric_unchanged_and_within_noise() -> None:
    unchanged = compare_metric(
        "recall@5",
        (Decimal("0.80"), Decimal("0.80")),
        (Decimal("0.80"), Decimal("0.80")),
    )
    assert unchanged.delta == Decimal("0.000000")
    assert unchanged.verdict is ComparisonVerdict.UNCHANGED

    # Baseline noise floor = 0.02, candidate noise floor = 0.01 -> effective = 0.02
    # Delta = +0.02 <= 0.02 -> INCONCLUSIVE_WITHIN_NOISE (never IMPROVED)
    noisy = compare_metric(
        "recall@5",
        (Decimal("0.78"), Decimal("0.82")),
        (Decimal("0.81"), Decimal("0.83")),
    )
    assert noisy.effective_noise_floor == Decimal("0.020000")
    assert noisy.delta == Decimal("0.020000")
    assert noisy.verdict is ComparisonVerdict.INCONCLUSIVE_WITHIN_NOISE


def test_compare_metric_improved_and_regressed_both_directions() -> None:
    imp_high = compare_metric(
        "recall@5",
        (Decimal("0.79"), Decimal("0.81")),
        (Decimal("0.84"), Decimal("0.86")),
        higher_is_better=True,
    )
    assert imp_high.verdict is ComparisonVerdict.IMPROVED

    reg_high = compare_metric(
        "recall@5",
        (Decimal("0.84"), Decimal("0.86")),
        (Decimal("0.79"), Decimal("0.81")),
        higher_is_better=True,
    )
    assert reg_high.verdict is ComparisonVerdict.REGRESSED

    imp_low = compare_metric(
        "latency_p95_ms",
        (Decimal("248"), Decimal("252")),
        (Decimal("198"), Decimal("202")),
        higher_is_better=False,
    )
    assert imp_low.verdict is ComparisonVerdict.IMPROVED

    reg_low = compare_metric(
        "latency_p95_ms",
        (Decimal("198"), Decimal("202")),
        (Decimal("248"), Decimal("252")),
        higher_is_better=False,
    )
    assert reg_low.verdict is ComparisonVerdict.REGRESSED


def test_compare_metric_rejects_blank_name() -> None:
    with pytest.raises(DomainValidationError, match="name"):
        compare_metric("   ", (Decimal("0.8"),), (Decimal("0.8"),))
