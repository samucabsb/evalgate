"""Unit tests for deterministic offline StubProvider."""

import json
from decimal import Decimal
from typing import Any

import pytest

from evalgate.application.ports import ProviderPort, ProviderResponse
from evalgate.domain.metrics import evaluate_deterministic_checks
from evalgate.domain.models import DomainValidationError, EvalCase
from evalgate.infrastructure.stub_provider import StubProvider


def _sample_case(expected_schema: tuple[tuple[str, str], ...] = ()) -> EvalCase:
    return EvalCase(
        case_id="rag-01",
        query="Is a guarantor required?",
        relevant_doc_ids=("doc-1", "doc-2"),
        evidence_ids=("art-4",),
        expected_schema=expected_schema,
    )


def test_stub_provider_is_deterministic_and_satisfies_port() -> None:
    provider: ProviderPort = StubProvider()
    case = _sample_case()
    first = provider.evaluate(case, seed=42, repeat_index=0)
    second = provider.evaluate(case, seed=42, repeat_index=0)
    assert isinstance(first, ProviderResponse)
    assert first == second
    assert first.ttft_ms <= first.latency_ms
    assert first.usage.cached_tokens <= first.usage.tokens_in
    assert first.succeeded is True

    other_seed = provider.evaluate(case, seed=99, repeat_index=0)
    other_repeat = provider.evaluate(case, seed=42, repeat_index=1)
    assert (other_seed.latency_ms, other_seed.usage) != (first.latency_ms, first.usage)
    assert (other_repeat.latency_ms, other_repeat.usage) != (first.latency_ms, first.usage)


def test_stub_provider_failure_rate_bounds_and_validation() -> None:
    case = _sample_case()
    always_ok = StubProvider(failure_rate=Decimal("0"))
    always_fail = StubProvider(failure_rate=Decimal("1"))

    assert all(always_ok.evaluate(case, seed=i, repeat_index=0).succeeded for i in range(5))
    assert all(not always_fail.evaluate(case, seed=i, repeat_index=0).succeeded for i in range(5))

    for bad_rate in (Decimal("-0.1"), Decimal("1.1"), Decimal("NaN"), 0.5):
        bad_arg: Any = bad_rate
        with pytest.raises(DomainValidationError):
            StubProvider(failure_rate=bad_arg)


def test_stub_provider_generates_schema_compliant_json_when_requested() -> None:
    case = _sample_case(
        expected_schema=(
            ("title", "str"),
            ("count", "int"),
            ("active", "bool"),
            ("score", "number"),
            ("tags", "list"),
            ("meta", "dict"),
            ("note", "null"),
        )
    )
    provider = StubProvider()
    response = provider.evaluate(case, seed=7, repeat_index=0)
    parsed = json.loads(response.output_text)
    assert isinstance(parsed, dict)
    report = evaluate_deterministic_checks(case, response.output_text, citations=response.citations)
    assert report.schema_valid is True
    assert report.citations_valid is True
    assert report.passed is True
