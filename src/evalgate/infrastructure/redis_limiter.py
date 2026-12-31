"""Redis-backed distributed fixed-window rate limiter with Q3-1 outage policy."""

from __future__ import annotations

import logging
import math
import time
from collections import OrderedDict
from typing import Any, Protocol

from redis.exceptions import RedisError

logger = logging.getLogger("evalgate.ratelimit")

_FAIL_CLOSED_SCOPES = frozenset({"login", "register"})
_LUA_INCR_WINDOW = """
local current = redis.call("INCR", KEYS[1])
if current == 1 then
    redis.call("EXPIRE", KEYS[1], ARGV[1])
end
local ttl = redis.call("TTL", KEYS[1])
return {current, ttl}
"""


class RateLimiterUnavailableError(RuntimeError):
    """Raised when Redis fails on a fail-closed auth scope (Q3-1)."""


class RedisEvalClient(Protocol):
    async def eval(self, script: str, numkeys: int, *keys_and_args: Any) -> Any: ...


class LocalLruLimiter:
    """Bounded single-replica LRU + fixed-window TTL fallback limiter."""

    def __init__(self, *, limit: int = 20, window_seconds: float = 60.0, max_keys: int = 10_000):
        self._limit = limit
        self._window = window_seconds
        self._max_keys = max_keys
        self._buckets: OrderedDict[str, tuple[float, int]] = OrderedDict()

    def check(self, key: str) -> int | None:
        now = time.monotonic()
        entry = self._buckets.get(key)
        if entry is None or (now - entry[0]) >= self._window:
            self._buckets[key] = (now, 1)
            self._buckets.move_to_end(key)
            while len(self._buckets) > self._max_keys:
                self._buckets.popitem(last=False)
            return None
        start, count = entry
        if count >= self._limit:
            self._buckets.move_to_end(key)
            return max(1, math.ceil(self._window - (now - start)))
        self._buckets[key] = (start, count + 1)
        self._buckets.move_to_end(key)
        return None


class DistributedRateLimiter:
    """Atomic Redis rate limiter with fail-closed auth scopes and local LRU fallback."""

    def __init__(
        self,
        *,
        redis_client: RedisEvalClient | None = None,
        local_fallback: LocalLruLimiter | None = None,
        limit: int = 20,
        window_seconds: int = 60,
        key_prefix: str = "evalgate:rl",
    ) -> None:
        self._redis = redis_client
        self._limit = limit
        self._window_seconds = window_seconds
        self._key_prefix = key_prefix
        self._local = local_fallback or LocalLruLimiter(
            limit=limit,
            window_seconds=float(window_seconds),
        )

    async def check(self, scope: str, identifier: str) -> int | None:
        """Return None when allowed, or Retry-After seconds when throttled."""
        bucket_key = f"{self._key_prefix}:{scope}:{identifier}"
        if self._redis is None:
            return self._local.check(bucket_key)
        try:
            result = await self._redis.eval(
                _LUA_INCR_WINDOW,
                1,
                bucket_key,
                self._window_seconds,
            )
            count = int(result[0])
            ttl = max(1, int(result[1]))
        except (RedisError, OSError, TimeoutError, TypeError, ValueError, IndexError) as exc:
            if scope in _FAIL_CLOSED_SCOPES:
                logger.error(
                    "redis_rate_limiter_fail_closed scope=%s error=%s",
                    scope,
                    type(exc).__name__,
                )
                raise RateLimiterUnavailableError("Rate limiter backend unavailable.") from exc
            logger.warning(
                "redis_rate_limiter_fallback scope=%s error=%s",
                scope,
                type(exc).__name__,
            )
            return self._local.check(bucket_key)

        if count > self._limit:
            return ttl
        return None
