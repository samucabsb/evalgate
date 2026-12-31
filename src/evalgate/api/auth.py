"""Argon2id hashing (off event loop), opaque tokens, API keys, and LRU+TTL rate limiter."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import math
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_HASHER = PasswordHasher()
_DUMMY_HASH: str | None = None


async def get_dummy_password_hash() -> str:
    """Return a lazily computed Argon2id hash off the event loop for login timing parity."""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = await asyncio.to_thread(_hash_sync, "evalgate-dummy-timing-guard")
    return _DUMMY_HASH


@dataclass(frozen=True, slots=True)
class AuthContext:
    """Verified tenant/role context derived solely from session or API key."""

    org_id: UUID
    role: str
    user_id: UUID | None
    session_id: UUID | None
    api_key_id: UUID | None


def sha256_hex(secret: str) -> str:
    """Return lowercase hex SHA-256 digest for a secret string."""
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def verify_hash(secret: str, expected_sha256: str) -> bool:
    """Constant-time SHA-256 comparison using hmac.compare_digest."""
    return hmac.compare_digest(sha256_hex(secret), expected_sha256)


def _hash_sync(password: str) -> str:
    return _HASHER.hash(password)


def _verify_sync(password_hash: str, password: str) -> bool:
    try:
        return _HASHER.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


async def hash_password(password: str) -> str:
    """Hash a password with Argon2id off the async event loop."""
    return await asyncio.to_thread(_hash_sync, password)


async def verify_password(password_hash: str, password: str) -> bool:
    """Verify a password against an Argon2id hash off the async event loop."""
    return await asyncio.to_thread(_verify_sync, password_hash, password)


def needs_rehash(password_hash: str) -> bool:
    """Return True if an Argon2id hash should be upgraded on login."""
    return _HASHER.check_needs_rehash(password_hash)


def generate_session_token() -> tuple[str, str]:
    """Generate an opaque URL-safe session token and its SHA-256 hex digest."""
    token = secrets.token_urlsafe(32)
    return token, sha256_hex(token)


def generate_api_key(*, live: bool = False) -> tuple[str, str, str]:
    """Generate an identifiable API key (plaintext, lookup prefix, SHA-256 hex)."""
    env_tag = "eg_live_" if live else "eg_test_"
    short_id = secrets.token_hex(6)
    prefix = f"{env_tag}{short_id}"
    plaintext = f"{prefix}_{secrets.token_urlsafe(24)}"
    return plaintext, prefix, sha256_hex(plaintext)


class InMemoryRateLimiter:
    """Bounded single-replica LRU + fixed-window TTL rate limiter (Phase 2 only)."""

    def __init__(self, *, limit: int = 20, window_seconds: float = 60.0, max_keys: int = 10_000):
        self._limit = limit
        self._window = window_seconds
        self._max_keys = max_keys
        self._buckets: OrderedDict[str, tuple[float, int]] = OrderedDict()

    def check(self, key: str) -> int | None:
        """Return None if allowed, or Retry-After seconds when rate-limited."""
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
