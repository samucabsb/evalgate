"""Offline unit tests for OpenAICompatibleProvider, HTTPS/ZDR guards, CLI, and rag_dogfood."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from evalgate.cli import main as cli_main
from evalgate.domain.models import EvalCase
from evalgate.infrastructure.http_provider import (
    OpenAICompatibleProvider,
    validate_provider_base_url,
)
from evalgate.infrastructure.judge import ExternalProviderBlockedError, ExternalProviderPolicy

_CASE = EvalCase(
    case_id="c1",
    query="Why use Decimal? Cite [doc-decimal].",
    relevant_doc_ids=("doc-decimal",),
    evidence_ids=("doc-decimal",),
)


def _mock_transport(
    status_code: int = 200,
    body: object | None = None,
    *,
    raise_timeout: bool = False,
) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if raise_timeout:
            raise httpx.ReadTimeout("timed out")
        payload = (
            body
            if body is not None
            else {
                "choices": [{"message": {"content": "Use Decimal for exact math [doc-decimal]."}}],
                "usage": {
                    "prompt_tokens": 20,
                    "completion_tokens": 12,
                    "prompt_tokens_details": {"cached_tokens": 4},
                },
            }
        )
        return httpx.Response(status_code=status_code, json=payload)

    return httpx.MockTransport(handler), captured


@pytest.mark.parametrize(
    ("url", "expected_loopback"),
    [
        ("http://127.0.0.1:11434/v1/", True),
        ("http://localhost:11434/v1", True),
        ("http://[::1]:11434/v1", True),
        ("https://api.openai.com/v1/", False),
    ],
)
def test_validate_provider_base_url_accepts_safe_urls(url: str, expected_loopback: bool) -> None:
    normalized, is_loopback = validate_provider_base_url(url)
    assert not normalized.endswith("/")
    assert is_loopback is expected_loopback


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://api.openai.com/v1",
        "http://example.com:8000/v1",
        "ftp://127.0.0.1/v1",
        "not-a-url",
    ],
)
def test_validate_provider_base_url_rejects_unsafe_or_invalid_urls(bad_url: str) -> None:
    with pytest.raises(ValueError, match="https://|valid http"):
        validate_provider_base_url(bad_url)


def test_loopback_ollama_happy_path_without_zdr() -> None:
    transport, captured = _mock_transport()
    provider = OpenAICompatibleProvider(
        base_url="http://127.0.0.1:11434/v1",
        model="llama3.2:3b",
        system_prompt="Be concise.",
        policy=ExternalProviderPolicy(app_env="production", allow_external_provider=False),
        transport=transport,
    )
    resp = provider.evaluate(_CASE, seed=42, repeat_index=1)
    assert resp.succeeded is True
    assert resp.citations == ("doc-decimal",)
    assert resp.usage.tokens_in == 20
    assert resp.usage.tokens_out == 12
    assert resp.usage.cached_tokens == 4
    assert isinstance(resp.latency_ms, Decimal)
    sent = json.loads(captured[0].content.decode("utf-8"))
    assert sent["model"] == "llama3.2:3b"
    assert sent["temperature"] == 0
    assert sent["seed"] == 43
    assert "authorization" not in {k.lower() for k in captured[0].headers}


def test_external_https_blocked_without_zdr_and_allowed_with_consent() -> None:
    transport, captured = _mock_transport()
    blocked_provider = OpenAICompatibleProvider(
        base_url="https://api.example.com/v1",
        model="gpt-test",
        api_key="sk-test-token",
        policy=ExternalProviderPolicy(
            app_env="production",
            allow_external_provider=False,
            zdr_confirmed=False,
        ),
        transport=transport,
    )
    with pytest.raises(ExternalProviderBlockedError):
        blocked_provider.evaluate(_CASE, seed=1, repeat_index=0)
    assert captured == []

    allowed_provider = OpenAICompatibleProvider(
        base_url="https://api.example.com/v1",
        model="gpt-test",
        api_key="sk-test-token",
        policy=ExternalProviderPolicy(
            app_env="production",
            allow_external_provider=True,
            zdr_confirmed=True,
        ),
        transport=transport,
    )
    resp = allowed_provider.evaluate(_CASE, seed=1, repeat_index=0)
    assert resp.succeeded is True
    assert captured[0].headers["authorization"] == "Bearer sk-test-token"


def test_http_500_timeout_and_malformed_json_return_failed_response() -> None:
    t500, _ = _mock_transport(status_code=500, body={"error": "boom"})
    p500 = OpenAICompatibleProvider(base_url="http://127.0.0.1:11434/v1", model="m", transport=t500)
    assert p500.evaluate(_CASE, seed=1, repeat_index=0).succeeded is False

    tto, _ = _mock_transport(raise_timeout=True)
    pto = OpenAICompatibleProvider(base_url="http://127.0.0.1:11434/v1", model="m", transport=tto)
    assert pto.evaluate(_CASE, seed=1, repeat_index=0).succeeded is False

    tbad, _ = _mock_transport(status_code=200, body={"choices": []})
    pbad = OpenAICompatibleProvider(base_url="http://127.0.0.1:11434/v1", model="m", transport=tbad)
    assert pbad.evaluate(_CASE, seed=1, repeat_index=0).succeeded is False


def test_rag_dogfood_example_verifies_and_runs_offline_with_stub(tmp_path: Path) -> None:
    root = Path("examples/rag_dogfood")
    assert (
        cli_main(
            [
                "verify-dataset",
                "--root",
                str(root),
                "--dataset",
                "golden.jsonl",
                "--manifest",
                "manifest_v1.json",
            ]
        )
        == 0
    )
    assert (
        cli_main(
            [
                "run",
                "--provider",
                "stub",
                "--root",
                str(root),
                "--dataset",
                "golden.jsonl",
                "--manifest",
                "manifest_v1.json",
                "--out",
                str(tmp_path),
                "--run-id",
                "dogfood-base",
                "--repeats",
                "2",
                "--seed",
                "42",
                "--pricing",
                str(root / "pricing.json"),
            ]
        )
        == 0
    )
    assert (
        cli_main(
            [
                "compare",
                "--baseline",
                str(tmp_path / "dogfood-base.json"),
                "--candidate",
                str(tmp_path / "dogfood-base.json"),
                "--policy",
                str(root / "policy.json"),
                "--format",
                "json",
            ]
        )
        == 0
    )


def test_cli_openai_compat_rejects_external_http_url(tmp_path: Path) -> None:
    root = Path("examples/rag_dogfood")
    code = cli_main(
        [
            "run",
            "--provider",
            "openai-compat",
            "--base-url",
            "http://api.openai.com/v1",
            "--root",
            str(root),
            "--dataset",
            "golden.jsonl",
            "--manifest",
            "manifest_v1.json",
            "--out",
            str(tmp_path),
            "--run-id",
            "blocked-http",
        ]
    )
    assert code == 1
