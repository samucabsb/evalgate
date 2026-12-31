"""Offline unit tests for trace redaction, Redis rate limiter Q3-1, circuit breaker, and backoff."""

from __future__ import annotations

from typing import Any

import pytest
from redis.exceptions import RedisError

from evalgate.infrastructure.outbox import compute_backoff_seconds
from evalgate.infrastructure.redaction import canonical_json_sha256, redact_otel_spans
from evalgate.infrastructure.redis_limiter import (
    DistributedRateLimiter,
    RateLimiterUnavailableError,
)
from evalgate.worker.circuit_breaker import CircuitBreaker, CircuitState


class _FailingRedis:
    async def eval(self, *_args: Any, **_kwargs: Any) -> Any:
        raise RedisError("connection refused")


class _StubRedis:
    def __init__(self, count: int, ttl: int = 45) -> None:
        self._count = count
        self._ttl = ttl

    async def eval(self, *_args: Any, **_kwargs: Any) -> list[int]:
        return [self._count, self._ttl]


def test_redact_otel_spans_allowlists_keys_and_scrubs_pii_and_secrets() -> None:
    spans = [
        {
            "trace_id": "tr-1",
            "span_id": "sp-1",
            "name": "llm.call user=alice@example.com Authorization: Bearer secret123",
            "model": "stub-v1",
            "tokens_in": 120,
            "prompt": "TOP SECRET USER PROMPT",
            "completion": "PRIVATE RESPONSE",
            "attributes": {
                "gen_ai.system": "stub",
                "gen_ai.request.model": "stub-v1",
                "evalgate.component": "eg_live_0123456789ab_supersecret",
                "prompt.text": "must be dropped",
                "user.email": "alice@example.com",
            },
        }
    ]
    redacted = redact_otel_spans(spans)
    assert len(redacted) == 1
    item = redacted[0]
    assert "prompt" not in item
    assert "completion" not in item
    assert "alice@example.com" not in item["name"]
    assert "secret123" not in item["name"]
    assert "[REDACTED]" in item["name"]
    attrs = item["attributes"]
    assert "prompt.text" not in attrs
    assert "user.email" not in attrs
    assert attrs["gen_ai.system"] == "stub"
    assert "supersecret" not in attrs["evalgate.component"]
    assert "[REDACTED]" in attrs["evalgate.component"]


def test_canonical_json_sha256_is_order_independent() -> None:
    assert canonical_json_sha256({"b": 1, "a": 2}) == canonical_json_sha256({"a": 2, "b": 1})
    assert canonical_json_sha256({"a": 1}) != canonical_json_sha256({"a": 2})
    with pytest.raises(ValueError):
        canonical_json_sha256({"x": float("nan")})


async def test_distributed_rate_limiter_q3_1_fail_closed_auth_and_fallback_other() -> None:
    limiter = DistributedRateLimiter(
        redis_client=_FailingRedis(),
        limit=1,
        window_seconds=60,
    )
    with pytest.raises(RateLimiterUnavailableError):
        await limiter.check("login", "127.0.0.1")
    with pytest.raises(RateLimiterUnavailableError):
        await limiter.check("register", "127.0.0.1")

    # Non-auth route degrades to local LRU limiter instead of failing closed
    assert await limiter.check("traces", "127.0.0.1") is None
    retry = await limiter.check("traces", "127.0.0.1")
    assert retry is not None and retry >= 1


async def test_distributed_rate_limiter_allows_and_throttles_via_redis() -> None:
    ok_limiter = DistributedRateLimiter(redis_client=_StubRedis(count=2, ttl=30), limit=3)
    assert await ok_limiter.check("login", "10.0.0.1") is None

    blocked_limiter = DistributedRateLimiter(redis_client=_StubRedis(count=4, ttl=17), limit=3)
    assert await blocked_limiter.check("login", "10.0.0.1") == 17


def test_circuit_breaker_transitions_and_exponential_backoff() -> None:
    now = 100.0

    def _clock() -> float:
        return now

    cb = CircuitBreaker(failure_threshold=2, recovery_timeout_seconds=10.0, clock=_clock)

    def _state() -> CircuitState:
        return cb.state

    assert _state() is CircuitState.CLOSED
    assert cb.allow_request() is True
    cb.record_failure()
    assert _state() is CircuitState.CLOSED
    cb.record_failure()
    assert _state() is CircuitState.OPEN
    assert cb.allow_request() is False

    now += 11.0
    assert cb.allow_request() is True
    assert _state() is CircuitState.HALF_OPEN
    cb.record_success()
    assert _state() is CircuitState.CLOSED

    assert compute_backoff_seconds(1, base_seconds=2.0, max_seconds=30.0) == 2.0
    assert compute_backoff_seconds(2, base_seconds=2.0, max_seconds=30.0) == 4.0
    assert compute_backoff_seconds(10, base_seconds=2.0, max_seconds=30.0) == 30.0
