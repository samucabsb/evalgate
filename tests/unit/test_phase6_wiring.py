"""Unit tests for Phase 6 observability wiring, /metrics fallback, and supply-chain pins."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from evalgate.api import create_app
from evalgate.api.deps import ApiSettings
from evalgate.infrastructure.observability import configure_telemetry
from evalgate.worker.tasks import _shutdown, _startup


class _ScalarResult:
    def __init__(self, value: int) -> None:
        self._value = value

    def scalar_one(self) -> int:
        return self._value


class _FakeSession:
    def __init__(self, value: int = 0, exc: Exception | None = None, delay: float = 0.0) -> None:
        self._value = value
        self._exc = exc
        self._delay = delay

    async def __aenter__(self) -> _FakeSession:
        return self

    async def __aexit__(self, *_args: Any) -> None:
        return None

    async def execute(self, _stmt: Any) -> _ScalarResult:
        if self._delay > 0:
            await asyncio.sleep(self._delay)
        if self._exc is not None:
            raise self._exc
        return _ScalarResult(self._value)


def _make_factory(value: int = 0, exc: Exception | None = None, delay: float = 0.0) -> MagicMock:
    return MagicMock(side_effect=lambda: _FakeSession(value=value, exc=exc, delay=delay))


def test_metrics_refreshes_outbox_pending_gauge() -> None:
    app = create_app(
        session_factory=_make_factory(value=3),
        settings=ApiSettings(app_env="local"),
    )
    client = TestClient(app)
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "evalgate_outbox_jobs_pending 3.0" in resp.text


def test_metrics_stays_200_when_outbox_query_fails() -> None:
    db_exc = OperationalError("SELECT 1", {}, Exception("db down"))
    app = create_app(
        session_factory=_make_factory(exc=db_exc),
        settings=ApiSettings(app_env="local"),
    )
    client = TestClient(app)
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "evalgate_http_requests_total" in resp.text
    assert "evalgate_outbox_jobs_pending 0.0" in resp.text


def test_metrics_stays_200_when_outbox_query_times_out() -> None:
    app = create_app(
        session_factory=_make_factory(exc=TimeoutError("too slow")),
        settings=ApiSettings(app_env="local"),
    )
    client = TestClient(app)
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "evalgate_http_requests_total" in resp.text
    assert "evalgate_outbox_jobs_pending 0.0" in resp.text


def test_configure_telemetry_noop_never_sets_global_provider() -> None:
    with patch("evalgate.infrastructure.observability.trace.set_tracer_provider") as setter:
        runtime = configure_telemetry(otlp_endpoint="", set_global=True)
        assert runtime.otlp_enabled is False
        setter.assert_not_called()


def test_configure_telemetry_sets_global_provider_when_enabled() -> None:
    with (
        patch("evalgate.infrastructure.observability.OTLPSpanExporter"),
        patch("evalgate.infrastructure.observability.BatchSpanProcessor"),
        patch("evalgate.infrastructure.observability.trace.set_tracer_provider") as setter,
    ):
        runtime = configure_telemetry(
            otlp_endpoint="http://127.0.0.1:4318/v1/traces",
            service_name="evalgate-test",
            set_global=True,
        )
        assert runtime.otlp_enabled is True
        setter.assert_called_once()


@pytest.mark.asyncio
async def test_worker_startup_and_shutdown_wire_telemetry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVALGATE_DATABASE_URL", "postgresql+psycopg://u:p@127.0.0.1:5432/db")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:4318/v1/traces")
    fake_engine = MagicMock()
    fake_engine.dispose = AsyncMock()
    fake_runtime = MagicMock()
    ctx: dict[str, Any] = {}
    with (
        patch("evalgate.worker.tasks.create_async_db_engine", return_value=fake_engine),
        patch("evalgate.worker.tasks.create_session_factory", return_value=MagicMock()),
        patch("evalgate.worker.tasks.configure_telemetry", return_value=fake_runtime) as cfg,
    ):
        await _startup(ctx)
        cfg.assert_called_once_with(
            otlp_endpoint="http://127.0.0.1:4318/v1/traces",
            service_name="evalgate-worker",
            set_global=True,
        )
        await _shutdown(ctx)
        fake_runtime.force_flush.assert_called_once()
        fake_engine.dispose.assert_awaited_once()


def test_compose_mlflow_image_is_digest_pinned() -> None:
    compose_text = Path("compose.yaml").read_text(encoding="utf-8")
    assert "mlflow:latest" not in compose_text
    assert (
        "ghcr.io/mlflow/mlflow:v3.19.0@sha256:"
        "a4d5f76fe30e96644497b5d9ec8956364b73f4a5e6164806df1536926437a056"
    ) in compose_text
