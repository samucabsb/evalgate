"""Offline unit tests for API hardening, middleware, error handlers, and OpenAPI contract."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from evalgate.api import ApiSettings, create_app
from evalgate.api.auth import generate_api_key, get_dummy_password_hash, verify_password
from evalgate.api.deps import ApiProblem, _extract_api_key_prefix, get_db_session
from evalgate.api.routes_evals import (
    CreateRunRequest,
    EvalCasePayload,
    _row_to_artifact,
    _serialize_comparison,
    _serialize_run,
    _snapshot_dicts,
    _to_domain_cases,
    canonical_dataset_payload,
    parse_policy_decimals,
)
from evalgate.application.use_cases import compare_run_artifacts, execute_eval_run
from evalgate.domain.models import DomainValidationError, RatchetPolicy
from evalgate.infrastructure.db.models import EvalRunRow, MetricSnapshotRow
from evalgate.infrastructure.db.repositories import CursorError, decode_cursor, encode_cursor
from evalgate.infrastructure.stub_provider import StubProvider


def _dummy_session_factory() -> async_sessionmaker[AsyncSession]:
    async def _never() -> None:
        raise RuntimeError("database should not be touched in offline unit test")

    return cast(async_sessionmaker[AsyncSession], _never)


def _build_client(
    *,
    settings: ApiSettings | None = None,
    readiness_ok: bool = True,
) -> tuple[FastAPI, AsyncClient]:
    async def _ready() -> bool:
        return readiness_ok

    app = create_app(
        session_factory=_dummy_session_factory(),
        settings=settings or ApiSettings(app_env="production", commit_sha="abc1234"),
        readiness_check=_ready,
    )
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    client = AsyncClient(transport=transport, base_url="https://testserver")
    return app, client


async def test_health_status_and_docs_disabled_outside_local() -> None:
    _, client = _build_client(readiness_ok=True)
    async with client:
        live = await client.get("/health/live")
        assert live.status_code == 200
        assert live.json() == {"status": "ok"}

        ready = await client.get("/health/ready")
        assert ready.status_code == 200
        assert ready.json() == {"status": "ready"}

        status = await client.get("/status")
        assert status.status_code == 200
        assert status.json() == {
            "status": "ok",
            "env": "production",
            "commit_sha": "abc1234",
        }

        for doc_path in ("/docs", "/redoc", "/openapi.json"):
            resp = await client.get(doc_path)
            assert resp.status_code == 404
            assert resp.headers["content-type"].startswith("application/problem+json")


async def test_health_ready_returns_503_problem_when_db_unavailable() -> None:
    _, client = _build_client(readiness_ok=False)
    async with client:
        resp = await client.get("/health/ready")
        assert resp.status_code == 503
        assert resp.headers["content-type"].startswith("application/problem+json")
        body = resp.json()
        assert body["status"] == 503
        assert body["instance"] == "/health/ready"


async def test_global_exception_handler_returns_rfc9457_without_stack_trace() -> None:
    app, client = _build_client()

    @app.get("/_test/boom")
    async def _boom() -> dict[str, str]:
        raise RuntimeError("sensitive internal database detail")

    async with client:
        resp = await client.get("/_test/boom")
        assert resp.status_code == 500
        assert resp.headers["content-type"].startswith("application/problem+json")
        body = resp.json()
        assert body["status"] == 500
        assert body["title"] == "Internal Server Error"
        assert "sensitive internal" not in resp.text
        assert "Traceback" not in resp.text


async def test_security_headers_and_explicit_cors() -> None:
    _, client = _build_client(
        settings=ApiSettings(
            app_env="production",
            commit_sha="deadbeef",
            cors_origins=("https://app.evalgate.dev",),
        )
    )
    async with client:
        allowed = await client.options(
            "/health/live",
            headers={
                "Origin": "https://app.evalgate.dev",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert allowed.headers.get("access-control-allow-origin") == "https://app.evalgate.dev"

        denied = await client.get("/health/live", headers={"Origin": "https://evil.example"})
        assert "access-control-allow-origin" not in denied.headers
        assert denied.headers["x-content-type-options"] == "nosniff"
        assert denied.headers["x-frame-options"] == "DENY"
        assert denied.headers["referrer-policy"] == "no-referrer"
        assert "strict-transport-security" in denied.headers


async def test_pre_body_guard_rejects_oversized_content_length_and_saturation() -> None:
    app, client = _build_client(
        settings=ApiSettings(
            app_env="production",
            max_body_bytes=128,
            max_concurrent_writes=1,
        )
    )
    async with client:
        oversized = await client.post(
            "/v1/runs",
            content=b"{" + b"a" * 200 + b"}",
            headers={"content-type": "application/json"},
        )
        assert oversized.status_code == 413
        assert oversized.headers["content-type"].startswith("application/problem+json")

        sem: asyncio.BoundedSemaphore = app.state.write_semaphore
        await sem.acquire()
        try:
            saturated = await client.post(
                "/v1/runs",
                content=b"{}",
                headers={"content-type": "application/json"},
            )
        finally:
            sem.release()
        assert saturated.status_code == 503
        assert saturated.headers["retry-after"] == "5"
        assert saturated.headers["content-type"].startswith("application/problem+json")


async def test_unknown_authorization_scheme_returns_401_even_with_cookie() -> None:
    app, client = _build_client()

    async def _fake_session() -> Any:
        yield object()

    app.dependency_overrides[get_db_session] = _fake_session

    async with client:
        client.cookies.set("eg_session", "should-not-be-used")
        resp = await client.get(
            "/v1/me",
            headers={"Authorization": "Basic dXNlcjpwYXNz"},
        )
        assert resp.status_code == 401
        assert resp.headers["content-type"].startswith("application/problem+json")


async def test_api_key_prefix_uses_12_hex_chars_and_dummy_hash_verifies() -> None:
    plaintext, prefix, _ = generate_api_key(live=True)
    assert re.fullmatch(r"eg_live_[0-9a-f]{12}", prefix), prefix
    assert plaintext.startswith(f"{prefix}_")

    dummy_hash = await get_dummy_password_hash()
    cached_hash = await get_dummy_password_hash()
    assert dummy_hash == cached_hash
    assert dummy_hash.startswith("$argon2id$")
    assert await verify_password(dummy_hash, "wrong-password-attempt") is False


def test_api_settings_rejects_wildcard_or_blank_cors_origin() -> None:
    with pytest.raises(ValueError, match="wildcard"):
        ApiSettings(cors_origins=("*",))
    with pytest.raises(ValueError, match="wildcard"):
        ApiSettings(cors_origins=("https://app.evalgate.dev", " * "))
    with pytest.raises(ValueError, match="blank"):
        ApiSettings(cors_origins=("   ",))


async def test_pre_body_guard_caps_chunked_streaming_body_on_all_write_methods() -> None:
    app, client = _build_client(
        settings=ApiSettings(
            app_env="production",
            max_body_bytes=128,
        )
    )

    async def _fake_session() -> Any:
        yield object()

    app.dependency_overrides[get_db_session] = _fake_session

    async def _chunked_body() -> Any:
        yield b'{"email":"'
        yield b"a" * 200
        yield b'"}'

    async with client:
        resp = await client.post(
            "/v1/auth/register",
            content=_chunked_body(),
            headers={"content-type": "application/json"},
        )
        assert "content-length" not in resp.request.headers
        assert resp.status_code == 413
        assert resp.headers["content-type"].startswith("application/problem+json")


def test_canonical_dataset_payload_and_policy_decimal_parser() -> None:
    cases = [
        EvalCasePayload(case_id="c1", query="hello", relevant_doc_ids=("d1",)),
    ]
    raw_cases, digest = canonical_dataset_payload(cases)
    assert len(raw_cases) == 1
    assert re.fullmatch(r"[0-9a-f]{64}", digest)

    with pytest.raises(DomainValidationError):
        canonical_dataset_payload([cases[0], cases[0]])

    with pytest.raises(ValidationError):
        EvalCasePayload.model_validate(
            {"case_id": "c2", "query": "hi", "required_patterns": ["(a+)+$"]}
        )

    parsed = parse_policy_decimals({"generation_pass_rate": "0.85"})
    assert str(parsed[0][1]) == "0.85"
    with pytest.raises(DomainValidationError):
        parse_policy_decimals({"generation_pass_rate": "not-a-number"})

    with pytest.raises(ValidationError):
        CreateRunRequest(
            dataset_id=uuid4(),
            run_id="../escape",
            manifest_sha256="a" * 64,
        )
    with pytest.raises(ValidationError):
        CreateRunRequest(
            dataset_id=uuid4(),
            run_id="valid-run",
            manifest_sha256="a" * 64 + "\n",
        )


async def test_pre_body_invalid_content_length_and_validation_handler() -> None:
    app, client = _build_client()

    async def _fake_session() -> Any:
        yield object()

    app.dependency_overrides[get_db_session] = _fake_session
    async with client:
        bad_len = await client.post(
            "/v1/runs",
            content=b"{}",
            headers={"content-type": "application/json", "content-length": "abc"},
        )
        assert bad_len.status_code == 400
        assert bad_len.headers["content-type"].startswith("application/problem+json")

        # Valid write path passes through PreBodyGuardMiddleware semaphore and hits auth (401)
        bad_run = await client.post("/v1/runs", json={})
        assert bad_run.status_code == 401

        bad_payload = await client.post("/v1/auth/register", json={})
        assert bad_payload.status_code == 422
        assert bad_payload.headers["content-type"].startswith("application/problem+json")


def test_eval_run_serialization_and_comparison_helpers_offline() -> None:
    raw_cases, ds_sha = canonical_dataset_payload(
        [EvalCasePayload(case_id="c1", query="hello", relevant_doc_ids=("d1",))]
    )
    domain_cases = _to_domain_cases(raw_cases)
    artifact = execute_eval_run(
        run_id="r1",
        provider_name="stub",
        provider=StubProvider(),
        cases=domain_cases,
        dataset_sha256=ds_sha,
        manifest_sha256="b" * 64,
        repeats=2,
        seed=42,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    snap_dicts = _snapshot_dicts(artifact)
    row_id = uuid4()
    row = EvalRunRow(
        id=row_id,
        org_id=uuid4(),
        project_id=uuid4(),
        dataset_id=uuid4(),
        run_id=artifact.run_id,
        provider=artifact.provider,
        manifest_sha256=artifact.manifest_sha256,
        repeats=artifact.repeats,
        seed=artifact.seed,
        case_count=artifact.case_count,
        tokens_in=artifact.cost_report.tokens_in,
        tokens_out=artifact.cost_report.tokens_out,
        cached_tokens=artifact.cost_report.cached_tokens,
        cache_hit_ratio=artifact.cost_report.cache_hit_ratio,
        latency_p50_ms=artifact.latency_p50_ms,
        latency_p95_ms=artifact.latency_p95_ms,
        total_usd=artifact.cost_report.total_usd,
        usd_per_task=artifact.cost_report.usd_per_task,
        cost_per_success_usd=artifact.cost_report.cost_per_successful_task,
        case_outcomes=[{"case_id": o.case_id, "passed": o.passed} for o in artifact.case_outcomes],
        created_at=artifact.created_at,
    )
    snaps = [
        MetricSnapshotRow(
            id=uuid4(),
            eval_run_id=row_id,
            metric_name=s["metric_name"],
            samples_decimal_str=s["samples_decimal_str"],
            mean_value=s["mean_value"],
            noise_floor=s["noise_floor"],
        )
        for s in snap_dicts
    ]
    serialized = _serialize_run(row, snaps)
    assert serialized["run_id"] == "r1"
    assert len(serialized["metrics"]) == len(snaps)

    rebuilt = _row_to_artifact(row, ds_sha, snaps)
    report = compare_run_artifacts(
        rebuilt,
        rebuilt,
        RatchetPolicy(
            thresholds=(("generation_pass_rate", Decimal("0.9")),),
            lower_is_better=("latency_p95_ms",),
        ),
    )
    cmp_json = _serialize_comparison(report)
    assert cmp_json["status"] == "PASS"
    assert cmp_json["exit_code"] == 0


def test_cursor_and_api_key_prefix_helpers() -> None:
    ts = datetime(2026, 2, 1, 12, 0, tzinfo=UTC)
    row_id = uuid4()
    token = encode_cursor(ts, row_id)
    assert decode_cursor(token) == (ts, row_id)

    for bad in ("", "x" * 129, "not-valid-base64!!!"):
        with pytest.raises(CursorError):
            decode_cursor(bad)

    assert _extract_api_key_prefix("eg_live_0123456789ab_secret") == "eg_live_0123456789ab"
    assert _extract_api_key_prefix("eg_bad_0123456789ab_secret") is None
    assert _extract_api_key_prefix("malformed") is None
    assert ApiProblem(status=400, title="Bad", detail="oops").status == 400


def test_committed_openapi_contract_matches_app() -> None:
    contract_path = Path("contracts/openapi.json")
    assert contract_path.is_file(), "contracts/openapi.json is missing"
    app = create_app(
        session_factory=_dummy_session_factory(),
        settings=ApiSettings(app_env="local", commit_sha="dev"),
    )
    expected = json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n"
    actual = contract_path.read_text(encoding="utf-8")
    assert actual == expected
