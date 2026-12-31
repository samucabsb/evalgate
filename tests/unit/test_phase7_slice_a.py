"""Offline unit tests for trusted proxy XFF extraction and webhook secret_env_key guards."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import pytest
from fastapi import Request

from evalgate.api.deps import ApiSettings, extract_client_ip
from evalgate.api.routes_webhooks import _SECRET_ENV_KEY_RE


def _fake_request(*, client_host: str = "10.0.0.1", xff: str = "") -> Request:
    headers = {"x-forwarded-for": xff} if xff else {}
    return cast(
        Request,
        SimpleNamespace(client=SimpleNamespace(host=client_host), headers=headers),
    )


def test_extract_client_ip_zero_hops_ignores_xff() -> None:
    req = _fake_request(client_host="10.0.0.9", xff="1.2.3.4, 203.0.113.5")
    assert extract_client_ip(req, trusted_proxy_hops=0) == "10.0.0.9"


def test_extract_client_ip_blocks_left_side_spoofing() -> None:
    req = _fake_request(client_host="10.0.0.9", xff="1.2.3.4, 203.0.113.5")
    assert extract_client_ip(req, trusted_proxy_hops=1) == "203.0.113.5"
    assert extract_client_ip(req, trusted_proxy_hops=2) == "1.2.3.4"


def test_extract_client_ip_falls_back_when_hops_insufficient_or_empty() -> None:
    assert extract_client_ip(_fake_request(client_host="10.0.0.9"), trusted_proxy_hops=1) == (
        "10.0.0.9"
    )
    assert (
        extract_client_ip(
            _fake_request(client_host="10.0.0.9", xff="203.0.113.5"),
            trusted_proxy_hops=2,
        )
        == "10.0.0.9"
    )


def test_api_settings_rejects_negative_trusted_proxy_hops() -> None:
    with pytest.raises(ValueError, match="trusted_proxy_hops"):
        ApiSettings(trusted_proxy_hops=-1)


@pytest.mark.parametrize(
    "valid_key",
    ["EVALGATE_WH_SECRET_A", "EVALGATE_WH_" + "SECRET_ORG_1"],
)
def test_secret_env_key_regex_accepts_prefixed_keys(valid_key: str) -> None:
    assert _SECRET_ENV_KEY_RE.fullmatch(valid_key) is not None


@pytest.mark.parametrize(
    "invalid_key",
    [
        "EVALGATE_DATABASE_URL",
        "EVALGATE_METRICS_TOKEN",
        "GITHUB_WEBHOOK_SECRET",
        "EVALGATE_WH_SECRET_",
        "EVALGATE_WH_SECRET_lower",
        "EVALGATE_WH_SECRET_" + "A" * 41,
        "PREFIX_EVALGATE_WH_SECRET_OK",
    ],
)
def test_secret_env_key_regex_rejects_disallowed_names(invalid_key: str) -> None:
    assert _SECRET_ENV_KEY_RE.fullmatch(invalid_key) is None


def test_webhook_endpoint_model_has_secret_env_key_check() -> None:
    from evalgate.infrastructure.db.models import WebhookEndpointRow

    table: Any = WebhookEndpointRow.__table__
    names = {getattr(c, "name", None) for c in table.constraints}
    assert "ck_webhook_endpoints_secret_env_key" in names
