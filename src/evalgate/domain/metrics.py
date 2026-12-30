"""Deterministic retrieval metrics and generation checks (pure stdlib)."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from evalgate.domain.models import DomainValidationError, EvalCase, quantize_decimal

MAX_REGEX_INPUT_BYTES = 102_400
_ZERO = Decimal("0")
_ONE = Decimal("1")
_SUPPORTED_SCHEMA_TYPES = frozenset({"str", "int", "bool", "number", "list", "dict", "null"})


@dataclass(frozen=True, slots=True)
class RetrievalMetrics:
    """Retrieval quality metrics kept strictly separate from generation checks."""

    recall_at_k: Decimal | None
    mrr: Decimal | None
    context_precision: Decimal | None
    k: int
    duplicate_count: int


@dataclass(frozen=True, slots=True)
class CheckOutcome:
    """Single deterministic generation check result."""

    name: str
    passed: bool
    detail: str = ""


@dataclass(frozen=True, slots=True)
class GenerationChecksReport:
    """Aggregated deterministic generation check outcomes."""

    schema_valid: bool | None
    regex_valid: bool | None
    citations_valid: bool | None
    invalid_citations: tuple[str, ...]
    checks: tuple[CheckOutcome, ...]
    passed: bool


def _dedupe_preserving_order(items: Sequence[str]) -> tuple[tuple[str, ...], int]:
    seen: set[str] = set()
    unique: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    return tuple(unique), len(items) - len(unique)


def compute_retrieval_metrics(
    case: EvalCase,
    retrieved_doc_ids: Sequence[str],
    *,
    k: int = 5,
) -> RetrievalMetrics:
    """Compute Recall@k, MRR, and Context Precision (Precision@k) after deduplication."""
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise DomainValidationError("k must be an integer >= 1")

    deduped, duplicate_count = _dedupe_preserving_order(retrieved_doc_ids)
    relevant = frozenset(case.relevant_doc_ids)
    if not relevant:
        return RetrievalMetrics(
            recall_at_k=None,
            mrr=None,
            context_precision=None,
            k=k,
            duplicate_count=duplicate_count,
        )

    top_k = deduped[:k]
    if not top_k:
        zero = quantize_decimal(_ZERO)
        return RetrievalMetrics(
            recall_at_k=zero,
            mrr=zero,
            context_precision=zero,
            k=k,
            duplicate_count=duplicate_count,
        )

    hits = sum(1 for doc_id in top_k if doc_id in relevant)
    recall = quantize_decimal(Decimal(hits) / Decimal(len(relevant)))
    precision = quantize_decimal(Decimal(hits) / Decimal(len(top_k)))

    first_rank = next((idx for idx, doc_id in enumerate(top_k, start=1) if doc_id in relevant), 0)
    mrr = (
        quantize_decimal(_ZERO) if first_rank == 0 else quantize_decimal(_ONE / Decimal(first_rank))
    )

    return RetrievalMetrics(
        recall_at_k=recall,
        mrr=mrr,
        context_precision=precision,
        k=k,
        duplicate_count=duplicate_count,
    )


def _matches_schema_type(value: Any, expected_type: str) -> bool:
    if expected_type == "str":
        return isinstance(value, str)
    if expected_type == "int":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected_type == "bool":
        return isinstance(value, bool)
    if expected_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected_type == "list":
        return isinstance(value, list)
    if expected_type == "dict":
        return isinstance(value, dict)
    return value is None


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"non-RFC 8259 JSON constant: {token}")


def _check_schema(
    expected_schema: tuple[tuple[str, str], ...],
    output_text: str,
) -> tuple[bool | None, list[CheckOutcome]]:
    if not expected_schema:
        return None, []

    for key, type_name in expected_schema:
        if type_name not in _SUPPORTED_SCHEMA_TYPES:
            raise DomainValidationError(f"unsupported schema type for '{key}': {type_name}")

    try:
        parsed = json.loads(output_text, parse_constant=_reject_json_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        return False, [CheckOutcome(name="schema", passed=False, detail=f"invalid JSON: {exc}")]

    if not isinstance(parsed, dict):
        return False, [CheckOutcome(name="schema", passed=False, detail="JSON root must be object")]

    outcomes: list[CheckOutcome] = []
    all_ok = True
    for key, type_name in expected_schema:
        if key not in parsed:
            all_ok = False
            outcomes.append(
                CheckOutcome(name=f"schema:{key}", passed=False, detail=f"missing key '{key}'")
            )
            continue
        ok = _matches_schema_type(parsed[key], type_name)
        if not ok:
            all_ok = False
        outcomes.append(
            CheckOutcome(
                name=f"schema:{key}",
                passed=ok,
                detail="" if ok else f"expected type '{type_name}'",
            )
        )
    return all_ok, outcomes


def _compile_pattern(pattern: str) -> re.Pattern[str]:
    try:
        return re.compile(pattern)
    except re.error as exc:
        raise DomainValidationError(f"invalid regex pattern: {exc}") from exc


def _check_patterns(case: EvalCase, output_text: str) -> tuple[bool | None, list[CheckOutcome]]:
    if not case.required_patterns and not case.forbidden_patterns:
        return None, []

    input_bytes = len(output_text.encode("utf-8"))
    if input_bytes > MAX_REGEX_INPUT_BYTES:
        raise DomainValidationError(
            f"output_text exceeds {MAX_REGEX_INPUT_BYTES} UTF-8 bytes ({input_bytes})"
        )

    outcomes: list[CheckOutcome] = []
    all_ok = True
    for idx, pattern in enumerate(case.required_patterns):
        compiled = _compile_pattern(pattern)
        matched = compiled.search(output_text) is not None
        if not matched:
            all_ok = False
        outcomes.append(
            CheckOutcome(
                name=f"required_pattern:{idx}",
                passed=matched,
                detail="" if matched else "required pattern did not match",
            )
        )
    for idx, pattern in enumerate(case.forbidden_patterns):
        compiled = _compile_pattern(pattern)
        violated = compiled.search(output_text) is not None
        if violated:
            all_ok = False
        outcomes.append(
            CheckOutcome(
                name=f"forbidden_pattern:{idx}",
                passed=not violated,
                detail="forbidden pattern matched" if violated else "",
            )
        )
    return all_ok, outcomes


def _check_citations(
    evidence_ids: tuple[str, ...],
    citations: Sequence[str],
) -> tuple[bool | None, tuple[str, ...], list[CheckOutcome]]:
    if not evidence_ids and not citations:
        return None, (), []

    allowlist = frozenset(evidence_ids)
    invalid = tuple(cid for cid in citations if cid not in allowlist)
    ok = len(invalid) == 0
    detail = "" if ok else f"invalid citations: {', '.join(invalid)}"
    return ok, invalid, [CheckOutcome(name="citations", passed=ok, detail=detail)]


def evaluate_deterministic_checks(
    case: EvalCase,
    output_text: str,
    *,
    citations: Sequence[str] = (),
) -> GenerationChecksReport:
    """Evaluate JSON schema, regex/negation assertions, and literal citation allowlist."""
    schema_valid, schema_outcomes = _check_schema(case.expected_schema, output_text)
    regex_valid, regex_outcomes = _check_patterns(case, output_text)
    citations_valid, invalid_citations, citation_outcomes = _check_citations(
        case.evidence_ids, citations
    )

    checks = tuple(schema_outcomes + regex_outcomes + citation_outcomes)
    passed = all(status is not False for status in (schema_valid, regex_valid, citations_valid))
    return GenerationChecksReport(
        schema_valid=schema_valid,
        regex_valid=regex_valid,
        citations_valid=citations_valid,
        invalid_citations=invalid_citations,
        checks=checks,
        passed=passed,
    )
