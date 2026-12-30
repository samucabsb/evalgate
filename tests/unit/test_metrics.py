"""Unit tests for retrieval metrics and deterministic generation checks."""

from dataclasses import FrozenInstanceError
from decimal import Decimal
from typing import Any

import pytest

from evalgate.domain.metrics import (
    MAX_REGEX_INPUT_BYTES,
    CheckOutcome,
    GenerationChecksReport,
    RetrievalMetrics,
    compute_retrieval_metrics,
    evaluate_deterministic_checks,
)
from evalgate.domain.models import DomainValidationError, EvalCase


def test_compute_retrieval_metrics_exact_scores_and_frozen() -> None:
    case = EvalCase(
        case_id="rag-1",
        query="What is the SLA?",
        relevant_doc_ids=("d2", "d4"),
    )
    result = compute_retrieval_metrics(case, ("d1", "d2", "d3", "d4", "d5"), k=5)
    assert isinstance(result, RetrievalMetrics)
    assert result.k == 5
    assert result.duplicate_count == 0
    assert result.recall_at_k == Decimal("1.000000")
    # First relevant doc d2 is at rank 2 -> MRR = 0.500000
    assert result.mrr == Decimal("0.500000")
    # Precision@5 (G-05): 2 hits / min(5, 5) = 0.400000
    assert result.context_precision == Decimal("0.400000")

    with pytest.raises(FrozenInstanceError):
        result.k = 3  # type: ignore[misc]


def test_compute_retrieval_metrics_deduplicates_preserving_first_occurrence() -> None:
    case = EvalCase(
        case_id="rag-dup",
        query="Explain retention policy",
        relevant_doc_ids=("d2", "d3"),
    )
    # Deduped order: ("d1", "d2", "d4", "d3"), duplicate_count = 2 (extra "d1" and extra "d2").
    result = compute_retrieval_metrics(case, ("d1", "d1", "d2", "d4", "d2", "d3"), k=3)
    assert result.duplicate_count == 2
    # Top-3 deduped: ("d1", "d2", "d4") -> 1 hit ("d2") at rank 2
    assert result.recall_at_k == Decimal("0.500000")
    assert result.mrr == Decimal("0.500000")
    assert result.context_precision == Decimal("0.333333")


def test_compute_retrieval_metrics_empty_relevant_returns_none() -> None:
    case = EvalCase(case_id="rag-empty-rel", query="q", relevant_doc_ids=())
    result = compute_retrieval_metrics(case, ("d1", "d1", "d2"), k=5)
    assert result.recall_at_k is None
    assert result.mrr is None
    assert result.context_precision is None
    assert result.duplicate_count == 1


def test_compute_retrieval_metrics_empty_retrieved_returns_zeros() -> None:
    case = EvalCase(case_id="rag-empty-ret", query="q", relevant_doc_ids=("d1",))
    result = compute_retrieval_metrics(case, (), k=5)
    assert result.recall_at_k == Decimal("0.000000")
    assert result.mrr == Decimal("0.000000")
    assert result.context_precision == Decimal("0.000000")
    assert result.duplicate_count == 0


def test_compute_retrieval_metrics_mrr_rank_and_outside_k() -> None:
    case = EvalCase(case_id="rag-mrr", query="q", relevant_doc_ids=("d3",))
    rank1 = compute_retrieval_metrics(case, ("d3", "d1", "d2"), k=3)
    assert rank1.mrr == Decimal("1.000000")

    rank3 = compute_retrieval_metrics(case, ("d1", "d2", "d3"), k=3)
    assert rank3.mrr == Decimal("0.333333")

    outside = compute_retrieval_metrics(case, ("d1", "d2", "d4", "d3"), k=3)
    assert outside.mrr == Decimal("0.000000")
    assert outside.recall_at_k == Decimal("0.000000")
    assert outside.context_precision == Decimal("0.000000")


def test_compute_retrieval_metrics_precision_uses_min_k_and_deduped_len() -> None:
    case = EvalCase(case_id="rag-short", query="q", relevant_doc_ids=("d1", "d2", "d3"))
    result = compute_retrieval_metrics(case, ("d1", "d2"), k=5)
    # 2 hits / min(5, 2) = 1.000000; recall = 2/3 = 0.666667
    assert result.context_precision == Decimal("1.000000")
    assert result.recall_at_k == Decimal("0.666667")


@pytest.mark.parametrize("bad_k", [0, -1, True, "5"])
def test_compute_retrieval_metrics_rejects_invalid_k(bad_k: Any) -> None:
    case = EvalCase(case_id="rag-bad-k", query="q", relevant_doc_ids=("d1",))
    with pytest.raises(DomainValidationError, match="k"):
        compute_retrieval_metrics(case, ("d1",), k=bad_k)


def test_generation_checks_redos_input_byte_cap() -> None:
    case = EvalCase(case_id="gen-cap", query="q", required_patterns=(r"a",))
    exact_limit = "a" * MAX_REGEX_INPUT_BYTES
    ok = evaluate_deterministic_checks(case, exact_limit)
    assert ok.regex_valid is True
    assert ok.passed is True

    over_limit_ascii = "a" * (MAX_REGEX_INPUT_BYTES + 1)
    with pytest.raises(DomainValidationError, match="102400"):
        evaluate_deterministic_checks(case, over_limit_ascii)

    # Multi-byte UTF-8: fewer chars than 102_400, but exceeds 102_400 UTF-8 bytes
    over_limit_utf8 = "é" * (MAX_REGEX_INPUT_BYTES // 2 + 1)
    with pytest.raises(DomainValidationError, match="102400"):
        evaluate_deterministic_checks(case, over_limit_utf8)


def test_generation_checks_regex_negation_and_invalid_pattern() -> None:
    case = EvalCase(
        case_id="gen-neg",
        query="Is a guarantor required?",
        required_patterns=(r"(?i)no guarantor is required",),
        forbidden_patterns=(r"(?i)guarantor is always required",),
    )
    passed = evaluate_deterministic_checks(case, "No guarantor is required under this plan.")
    assert passed.regex_valid is True
    assert passed.schema_valid is None
    assert passed.citations_valid is None
    assert passed.passed is True

    missing_req = evaluate_deterministic_checks(case, "Standard deposit rules apply.")
    assert missing_req.regex_valid is False
    assert missing_req.passed is False

    hit_forbidden = evaluate_deterministic_checks(
        case, "No guarantor is required, except a guarantor is always required."
    )
    assert hit_forbidden.regex_valid is False
    assert hit_forbidden.passed is False

    bad_regex_case = EvalCase(case_id="gen-bad-re", query="q", required_patterns=(r"[unclosed",))
    with pytest.raises(DomainValidationError, match="regex"):
        evaluate_deterministic_checks(bad_regex_case, "anything")


def test_generation_checks_json_schema_all_types_and_failures() -> None:
    case = EvalCase(
        case_id="gen-schema",
        query="Return structured summary",
        expected_schema=(
            ("title", "str"),
            ("count", "int"),
            ("active", "bool"),
            ("score", "number"),
            ("tags", "list"),
            ("meta", "dict"),
            ("note", "null"),
        ),
    )
    valid_json = (
        '{"title":"ok","count":2,"active":true,"score":1.5,"tags":["a"],"meta":{},"note":null}'
    )
    report = evaluate_deterministic_checks(case, valid_json)
    assert isinstance(report, GenerationChecksReport)
    assert report.schema_valid is True
    assert report.passed is True
    assert all(isinstance(c, CheckOutcome) for c in report.checks)

    with pytest.raises(FrozenInstanceError):
        report.passed = False  # type: ignore[misc]

    # bool must NOT satisfy int or number
    bool_as_int = (
        '{"title":"ok","count":true,"active":true,"score":1.5,"tags":[],"meta":{},"note":null}'
    )
    assert evaluate_deterministic_checks(case, bool_as_int).schema_valid is False

    bool_as_number = (
        '{"title":"ok","count":1,"active":true,"score":false,"tags":[],"meta":{},"note":null}'
    )
    assert evaluate_deterministic_checks(case, bool_as_number).schema_valid is False

    assert evaluate_deterministic_checks(case, "not json").schema_valid is False
    assert evaluate_deterministic_checks(case, "[1, 2, 3]").schema_valid is False
    assert evaluate_deterministic_checks(case, '{"title":"only"}').schema_valid is False

    bad_schema_case = EvalCase(
        case_id="gen-bad-type",
        query="q",
        expected_schema=(("x", "unknown"),),
    )
    with pytest.raises(DomainValidationError, match="schema type"):
        evaluate_deterministic_checks(bad_schema_case, '{"x": 1}')


@pytest.mark.parametrize(
    "payload",
    [
        '{"score": NaN}',
        '{"score": Infinity}',
        '{"score": -Infinity}',
    ],
)
def test_generation_checks_rejects_non_rfc8259_json_constants(payload: str) -> None:
    case = EvalCase(case_id="gen-rfc8259", query="q", expected_schema=(("score", "number"),))
    report = evaluate_deterministic_checks(case, payload)
    assert report.schema_valid is False
    assert report.passed is False


def test_generation_checks_literal_citation_allowlist() -> None:
    case = EvalCase(
        case_id="gen-cite",
        query="Cite policy",
        evidence_ids=("art-4", "art-17"),
    )
    valid = evaluate_deterministic_checks(case, "answer", citations=("art-4", "art-17"))
    assert valid.citations_valid is True
    assert valid.invalid_citations == ()
    assert valid.passed is True

    empty_citations = evaluate_deterministic_checks(case, "answer", citations=())
    assert empty_citations.citations_valid is True
    assert empty_citations.invalid_citations == ()

    fabricated = evaluate_deterministic_checks(case, "answer", citations=("art-4", "art-999"))
    assert fabricated.citations_valid is False
    assert fabricated.invalid_citations == ("art-999",)
    assert fabricated.passed is False

    no_evidence_case = EvalCase(case_id="gen-no-ev", query="q", evidence_ids=())
    assert evaluate_deterministic_checks(no_evidence_case, "answer").citations_valid is None

    unexpected_cite = evaluate_deterministic_checks(
        no_evidence_case, "answer", citations=("art-1",)
    )
    assert unexpected_cite.citations_valid is False
    assert unexpected_cite.invalid_citations == ("art-1",)
    assert unexpected_cite.passed is False
