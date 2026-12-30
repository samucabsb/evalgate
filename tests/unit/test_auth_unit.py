"""Offline unit tests for password hashing, tokens, API keys, rate limiter, and cookie policy."""

from __future__ import annotations

import time

import pytest

from evalgate.api.auth import (
    InMemoryRateLimiter,
    generate_api_key,
    generate_session_token,
    hash_password,
    sha256_hex,
    verify_hash,
    verify_password,
)
from evalgate.api.deps import ApiSettings


async def test_argon2id_hash_and_verify_off_event_loop() -> None:
    hashed = await hash_password("test-password-1234")
    assert hashed.startswith("$argon2id$")
    assert await verify_password(hashed, "test-password-1234") is True
    assert await verify_password(hashed, "wrong-password-1234") is False


def test_session_token_and_api_key_prefixes_and_constant_time_hash() -> None:
    token, token_hash = generate_session_token()
    assert len(token) >= 32
    assert token_hash == sha256_hex(token)
    assert verify_hash(token, token_hash) is True
    assert verify_hash(token + "x", token_hash) is False

    live_key, live_prefix, live_hash = generate_api_key(live=True)
    assert live_key.startswith("eg_live_")
    assert live_key.startswith(live_prefix)
    assert verify_hash(live_key, live_hash) is True

    test_key, test_prefix, test_hash = generate_api_key(live=False)
    assert test_key.startswith("eg_test_")
    assert test_key.startswith(test_prefix)
    assert verify_hash(test_key, test_hash) is True


def test_in_memory_rate_limiter_lru_and_ttl() -> None:
    limiter = InMemoryRateLimiter(limit=2, window_seconds=0.2, max_keys=2)
    assert limiter.check("k1") is None
    assert limiter.check("k1") is None
    retry = limiter.check("k1")
    assert retry is not None and retry > 0

    # Adding k2 and k3 evicts oldest LRU key (k1)
    assert limiter.check("k2") is None
    assert limiter.check("k3") is None
    assert limiter.check("k1") is None

    # After window expires, k2 resets cleanly
    time.sleep(0.25)
    assert limiter.check("k2") is None
    assert limiter.check("k2") is None


@pytest.mark.parametrize(
    ("app_env", "expected_secure"),
    [
        ("local", False),
        ("production", True),
        ("staging", True),
        ("dev", True),
        ("", True),
    ],
)
def test_api_settings_cookie_secure_fail_closed_outside_local(
    app_env: str,
    expected_secure: bool,
) -> None:
    assert ApiSettings(app_env=app_env).cookie_secure is expected_secure
