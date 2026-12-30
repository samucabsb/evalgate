"""Deterministic zero-cost offline stub provider for CI and testing."""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from typing import Any

from evalgate.application.ports import ProviderResponse
from evalgate.domain.models import (
    DomainValidationError,
    EvalCase,
    TokenUsage,
    quantize_decimal,
    require_finite_decimal,
)

_ONE = Decimal("1")
_ZERO = Decimal("0")


def _schema_placeholder(type_name: str, case_id: str) -> Any:
    if type_name == "str":
        return f"stub:{case_id}"
    if type_name == "int":
        return 1
    if type_name == "bool":
        return True
    if type_name == "number":
        return 1.0
    if type_name == "list":
        return ["stub"]
    if type_name == "dict":
        return {"source": "stub"}
    return None


class StubProvider:
    """SHA-256 seeded stub implementing ProviderPort with zero network I/O."""

    def __init__(self, *, failure_rate: Decimal = _ZERO) -> None:
        checked = require_finite_decimal(failure_rate, "failure_rate")
        if checked > _ONE:
            raise DomainValidationError("failure_rate must be between 0 and 1")
        self._failure_rate = checked

    def evaluate(self, case: EvalCase, *, seed: int, repeat_index: int) -> ProviderResponse:
        """Produce a repeatable response derived solely from (seed, repeat_index, case_id)."""
        digest = hashlib.sha256(f"{seed}:{repeat_index}:{case.case_id}".encode()).digest()
        roll = Decimal(int.from_bytes(digest[0:4], "big")) / Decimal(2**32)
        succeeded = self._failure_rate == _ZERO or (
            self._failure_rate < _ONE and roll >= self._failure_rate
        )

        tokens_in = 120 + (digest[4] % 80)
        cached_tokens = min(tokens_in, (digest[5] % 50))
        tokens_out = 40 + (digest[6] % 40)
        latency_ms = quantize_decimal(Decimal(80 + (digest[7] % 120)))
        ttft_ms = quantize_decimal(min(latency_ms, Decimal(20 + (digest[8] % 40))))

        if case.expected_schema:
            payload = {
                key: _schema_placeholder(type_name, case.case_id)
                for key, type_name in case.expected_schema
            }
            output_text = json.dumps(payload, separators=(",", ":"))
        else:
            output_text = f"stub-response:{case.case_id}:r{repeat_index}"

        retrieved = case.relevant_doc_ids if succeeded else ()
        citations = case.evidence_ids if succeeded else ()

        return ProviderResponse(
            output_text=output_text,
            retrieved_doc_ids=retrieved,
            citations=citations,
            usage=TokenUsage(
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cached_tokens=cached_tokens,
            ),
            latency_ms=latency_ms,
            ttft_ms=ttft_ms,
            succeeded=succeeded,
        )
