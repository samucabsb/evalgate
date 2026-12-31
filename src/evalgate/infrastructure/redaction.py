"""Strict allowlist and PII/secret redaction for OTel-compatible LLM trace spans."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

_ALLOWED_SPAN_KEYS = frozenset(
    {
        "trace_id",
        "span_id",
        "parent_span_id",
        "name",
        "start_time_unix_nano",
        "end_time_unix_nano",
        "status_code",
        "model",
        "provider",
        "tokens_in",
        "tokens_out",
        "cached_tokens",
        "latency_ms",
        "attributes",
    }
)
_ALLOWED_ATTRIBUTE_KEYS = frozenset(
    {
        "gen_ai.system",
        "gen_ai.request.model",
        "gen_ai.usage.input_tokens",
        "gen_ai.usage.output_tokens",
        "evalgate.project",
        "evalgate.env",
        "evalgate.component",
    }
)

_SCRUB_PATTERNS = (
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]{4,}"),
    re.compile(r"\beg_(?:live|test)_[0-9a-f]{8,}_[A-Za-z0-9_-]{4,}\b"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs)_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,128}\.[A-Za-z]{2,12}\b"),
)
_MAX_STRING_LEN = 512


def scrub_text(value: str) -> str:
    """Mask PII emails, bearer headers, and API key patterns in a bounded string."""
    clipped = value[:_MAX_STRING_LEN]
    for pattern in _SCRUB_PATTERNS:
        clipped = pattern.sub("[REDACTED]", clipped)
    return clipped


def _sanitize_scalar(value: Any) -> Any:
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    return scrub_text(str(value))


def redact_otel_spans(spans: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Keep only allowlisted operational fields and scrub PII/secrets from values."""
    redacted: list[dict[str, Any]] = []
    for span in spans:
        clean: dict[str, Any] = {}
        for key, value in span.items():
            if key not in _ALLOWED_SPAN_KEYS:
                continue
            if key == "attributes" and isinstance(value, Mapping):
                clean["attributes"] = {
                    str(ak): _sanitize_scalar(av)
                    for ak, av in value.items()
                    if str(ak) in _ALLOWED_ATTRIBUTE_KEYS
                }
            else:
                clean[key] = _sanitize_scalar(value)
        redacted.append(clean)
    return redacted


def canonical_json_sha256(payload: Any) -> str:
    """Compute SHA-256 hex digest over sorted-key compact UTF-8 JSON."""
    serialized = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
