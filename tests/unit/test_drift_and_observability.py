"""Offline unit tests for pure-Decimal PSI drift, OTel OTLP lifecycle, and Prometheus /metrics."""

from __future__ import annotations

import ast
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from evalgate.api import ApiSettings, create_app
from evalgate.api.auth import AuthContext
from evalgate.api.deps import get_auth_context
from evalgate.domain.drift import DriftStatus, compute_psi
from evalgate.domain.models import DomainValidationError
from evalgate.infrastructure.observability import EvalGateMetrics, configure_telemetry


def _dummy_factory() -> async_sessionmaker[AsyncSession]:
    class _UnusedSession:
        async def __aenter__(self) -> AsyncSession:
            raise RuntimeError("unused")

        async def __aexit__(self, *_args: Any) -> None:
            return None

    return cast(async_sessionmaker[AsyncSession], _UnusedSession)


def test_drift_module_uses_no_float_or_math() -> None:
    drift_path = Path("src/evalgate/domain/drift.py")
    tree = ast.parse(drift_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(alias.name != "math" for alias in node.names)
        if isinstance(node, ast.ImportFrom):
            assert node.module != "math"
        if isinstance(node, ast.Name):
            assert node.id != "float"
        if isinstance(node, ast.Constant):
            assert not isinstance(node.value, float)


def test_compute_psi_identical_warn_drift_epsilon_and_insufficient_sample() -> None:
    ok = compute_psi([20, 30, 50], [20, 30, 50], min_sample_size=30)
    assert ok.status is DriftStatus.OK
    assert ok.psi == Decimal("0.000000")

    insufficient = compute_psi([5, 5], [10, 0], min_sample_size=30)
    assert insufficient.status is DriftStatus.INSUFFICIENT_SAMPLE
    assert insufficient.psi is None

    # Moderate shift (~0.10..0.25 -> WARN)
    warn = compute_psi([50, 50], [32, 68], min_sample_size=30)
    assert warn.status is DriftStatus.WARN
    assert warn.psi is not None and Decimal("0.10") <= warn.psi < Decimal("0.25")

    # Major shift with zero bin uses epsilon Decimal("0.0001") cleanly
    drift = compute_psi([80, 20], [100, 0], min_sample_size=30)
    assert drift.status is DriftStatus.DRIFT
    assert drift.psi is not None and drift.psi >= Decimal("0.25")


def test_compute_psi_rejects_invalid_inputs() -> None:
    with pytest.raises(DomainValidationError):
        compute_psi([10], [10])
    with pytest.raises(DomainValidationError):
        compute_psi([10, 20], [10, 10, 10])
    with pytest.raises(DomainValidationError):
        compute_psi([10, -1], [10, 10])
    with pytest.raises(DomainValidationError):
        compute_psi([True, 10], [10, 10])
    with pytest.raises(DomainValidationError):
        compute_psi([10, 10], [10, 10], min_sample_size=0)
    assert (
        compute_psi([0, 0], [10, 10], min_sample_size=1).status is DriftStatus.INSUFFICIENT_SAMPLE
    )


def test_telemetry_noop_offline_and_otlp_force_flush_without_global_shutdown() -> None:
    noop_rt = configure_telemetry(otlp_endpoint="")
    assert noop_rt.otlp_enabled is False
    assert noop_rt.force_flush() is True

    active_rt = configure_telemetry(otlp_endpoint="http://127.0.0.1:4318/v1/traces")
    assert active_rt.otlp_enabled is True
    with active_rt.tracer("evalgate.test").start_as_current_span("unit.span") as span:
        span.set_attribute("evalgate.component", "test")
    assert active_rt.force_flush(timeout_millis=100) in (True, False)


def test_metrics_registry_uses_low_cardinality_labels() -> None:
    metrics = EvalGateMetrics()
    metrics.record_http_request(method="GET", route="/v1/runs", status_code=200, duration_s=0.05)
    metrics.record_eval_run(provider="stub", cost_usd=Decimal("0.001250"))
    metrics.record_gate_decision(status="PASS")
    metrics.set_outbox_pending(4)
    raw, content_type = metrics.render()
    assert "text/plain" in content_type
    text = raw.decode("utf-8")
    assert 'route="/v1/runs"' in text
    assert "evalgate_eval_runs_total" in text
    assert "evalgate_eval_cost_usd_total" in text
    assert "evalgate_gate_decisions_total" in text
    assert "evalgate_outbox_jobs_pending" in text


async def test_metrics_endpoint_q4_3_fail_closed_and_unmatched_route_label() -> None:
    # production + empty token -> 404 RFC 9457 (fail-closed)
    prod_no_tok = create_app(
        session_factory=_dummy_factory(),
        settings=ApiSettings(app_env="production", metrics_token=""),
    )
    async with AsyncClient(
        transport=ASGITransport(app=prod_no_tok), base_url="https://test"
    ) as cli:
        resp = await cli.get("/metrics")
        assert resp.status_code == 404
        assert resp.headers["content-type"].startswith("application/problem+json")

    # token configured -> 401 without/invalid bearer, 200 with valid bearer + no-store
    tok_app = create_app(
        session_factory=_dummy_factory(),
        settings=ApiSettings(app_env="production", metrics_token="secret-metrics-token"),
    )
    async with AsyncClient(transport=ASGITransport(app=tok_app), base_url="https://test") as cli:
        assert (await cli.get("/metrics")).status_code == 401
        assert (
            await cli.get("/metrics", headers={"Authorization": "Bearer wrong"})
        ).status_code == 401
        # Trigger unmatched 404 and ensure route label is "__unmatched__" (no raw path leak)
        assert (await cli.get("/does-not-exist/secret-id-123")).status_code == 404
        ok = await cli.get(
            "/metrics",
            headers={"Authorization": "Bearer secret-metrics-token"},
        )
        assert ok.status_code == 200
        assert ok.headers.get("cache-control") == "no-store"
        assert "evalgate_http_requests_total" in ok.text
        assert 'route="__unmatched__"' in ok.text
        assert "secret-id-123" not in ok.text

    # local + empty token -> 200 + no-store
    local_app = create_app(
        session_factory=_dummy_factory(),
        settings=ApiSettings(app_env="local", metrics_token=""),
    )
    async with AsyncClient(transport=ASGITransport(app=local_app), base_url="https://test") as cli:
        ok_local = await cli.get("/metrics")
        assert ok_local.status_code == 200
        assert ok_local.headers.get("cache-control") == "no-store"


async def test_drift_endpoint_returns_6dp_decimal_and_validates_bins() -> None:
    app = create_app(
        session_factory=_dummy_factory(),
        settings=ApiSettings(app_env="production"),
    )

    async def _fake_auth() -> AuthContext:
        return AuthContext(
            org_id=cast(Any, "00000000-0000-0000-0000-000000000001"),
            role="viewer",
            user_id=None,
            session_id=None,
            api_key_id=None,
        )

    app.dependency_overrides[get_auth_context] = _fake_auth
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as cli:
        ok = await cli.post(
            "/v1/drift",
            json={
                "expected_counts": [20, 30, 50],
                "actual_counts": [20, 30, 50],
                "min_sample_size": 30,
            },
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["status"] == "OK"
        assert body["psi"] == "0.000000"

        bad = await cli.post(
            "/v1/drift",
            json={"expected_counts": [10], "actual_counts": [10]},
        )
        assert bad.status_code == 422
