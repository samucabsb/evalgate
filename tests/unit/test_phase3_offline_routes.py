"""Offline unit tests for Phase 3 HTTP routes, worker orchestration, and rate-limit errors."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from fastapi import Request
from httpx import ASGITransport, AsyncClient
from redis.exceptions import RedisError

from evalgate.api import ApiSettings, create_app
from evalgate.api.auth import AuthContext
from evalgate.api.deps import ApiProblem, enforce_rate_limit, get_auth_context, get_db_session
from evalgate.infrastructure.db.models import (
    EvalTraceRow,
    OutboxJobRow,
    WebhookDeliveryRow,
    WebhookEndpointRow,
)
from evalgate.infrastructure.redis_limiter import DistributedRateLimiter
from evalgate.worker import tasks as worker_tasks
from evalgate.worker.circuit_breaker import CircuitBreaker

_SECRET = "unit-webhook-secret"


def _sign(body: bytes) -> str:
    return "sha256=" + hmac.new(_SECRET.encode("utf-8"), body, hashlib.sha256).hexdigest()


class _FakeScalarResult:
    def __init__(self, value: Any) -> None:
        self._value = value

    def scalar_one_or_none(self) -> Any:
        return self._value

    def scalar_one(self) -> Any:
        if self._value is None:
            raise AssertionError("expected scalar_one result")
        return self._value

    def scalars(self) -> _FakeScalarResult:
        return self

    def all(self) -> list[Any]:
        if self._value is None:
            return []
        return self._value if isinstance(self._value, list) else [self._value]


class _FakeAsyncSession:
    def __init__(self, results: list[Any] | None = None) -> None:
        self._results = list(results or [])
        self.added: list[Any] = []
        self.committed = False
        self.rolled_back = False

    def add(self, obj: Any) -> None:
        if getattr(obj, "id", None) is None:
            obj.id = uuid4()
        self.added.append(obj)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        self.rolled_back = True

    async def execute(self, *_args: Any, **_kwargs: Any) -> _FakeScalarResult:
        val = self._results.pop(0) if self._results else None
        return _FakeScalarResult(val)


class _FakeSessionCtx:
    def __init__(self, session: _FakeAsyncSession) -> None:
        self._session = session

    async def __aenter__(self) -> _FakeAsyncSession:
        return self._session

    async def __aexit__(self, *_args: Any) -> None:
        return None


class _AlwaysFailRedis:
    async def eval(self, *_args: Any, **_kwargs: Any) -> Any:
        raise RedisError("redis down")


async def test_enforce_rate_limit_maps_503_and_429() -> None:
    app = create_app(
        session_factory=lambda: _FakeSessionCtx(_FakeAsyncSession()),  # type: ignore[arg-type]
        settings=ApiSettings(app_env="production"),
        redis_client=_AlwaysFailRedis(),
    )
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/v1/auth/login",
        "headers": [],
        "client": ("127.0.0.1", 1234),
        "app": app,
    }
    req = Request(scope)
    with pytest.raises(ApiProblem) as exc_503:
        await enforce_rate_limit(req, "login")
    assert exc_503.value.status == 503

    app.state.rate_limiter = DistributedRateLimiter(limit=1, window_seconds=60)
    await enforce_rate_limit(req, "traces")
    with pytest.raises(ApiProblem) as exc_429:
        await enforce_rate_limit(req, "traces")
    assert exc_429.value.status == 429


async def test_traces_route_validation_insert_replay_and_conflict_offline() -> None:
    org_id = uuid4()
    proj_id = uuid4()
    auth = AuthContext(org_id=org_id, role="editor", user_id=None, session_id=None, api_key_id=None)

    def _make_app(session: _FakeAsyncSession) -> Any:
        app = create_app(
            session_factory=lambda: _FakeSessionCtx(session),  # type: ignore[arg-type]
            settings=ApiSettings(app_env="production"),
        )

        async def _fake_sess() -> Any:
            yield session

        async def _fake_auth() -> AuthContext:
            return auth

        app.dependency_overrides[get_db_session] = _fake_sess
        app.dependency_overrides[get_auth_context] = _fake_auth
        return app

    payload = {
        "project_id": str(proj_id),
        "spans": [{"trace_id": "t1", "span_id": "s1", "name": "ok"}],
    }

    # Missing Idempotency-Key -> 400
    s1 = _FakeAsyncSession([])
    async with AsyncClient(
        transport=ASGITransport(app=_make_app(s1)), base_url="https://test"
    ) as cli:
        r = await cli.post("/v1/traces", json=payload)
        assert r.status_code == 400

    # Project missing -> 404
    s2 = _FakeAsyncSession([None])
    async with AsyncClient(
        transport=ASGITransport(app=_make_app(s2)), base_url="https://test"
    ) as cli:
        r = await cli.post("/v1/traces", headers={"Idempotency-Key": "k1"}, json=payload)
        assert r.status_code == 404

    # First insert -> 201
    s3 = _FakeAsyncSession([proj_id, None])
    async with AsyncClient(
        transport=ASGITransport(app=_make_app(s3)), base_url="https://test"
    ) as cli:
        r = await cli.post("/v1/traces", headers={"Idempotency-Key": "k1"}, json=payload)
        assert r.status_code == 201
        created_sha = r.json()["payload_sha256"]

    # Replay -> 200
    existing = EvalTraceRow(
        id=uuid4(),
        org_id=org_id,
        project_id=proj_id,
        idempotency_key="k1",
        payload_sha256=created_sha,
        redacted_spans_json=[],
        span_count=1,
        created_at=datetime.now(UTC),
    )
    s4 = _FakeAsyncSession([proj_id, existing])
    async with AsyncClient(
        transport=ASGITransport(app=_make_app(s4)), base_url="https://test"
    ) as cli:
        r = await cli.post("/v1/traces", headers={"Idempotency-Key": "k1"}, json=payload)
        assert r.status_code == 200
        assert r.json()["replayed"] is True

    # Conflict -> 409
    diverged = EvalTraceRow(
        id=uuid4(),
        org_id=org_id,
        project_id=proj_id,
        idempotency_key="k1",
        payload_sha256="f" * 64,
        redacted_spans_json=[],
        span_count=1,
        created_at=datetime.now(UTC),
    )
    s5 = _FakeAsyncSession([proj_id, diverged])
    async with AsyncClient(
        transport=ASGITransport(app=_make_app(s5)), base_url="https://test"
    ) as cli:
        r = await cli.post("/v1/traces", headers={"Idempotency-Key": "k1"}, json=payload)
        assert r.status_code == 409


async def test_webhooks_routes_validation_fork_and_accept_offline() -> None:
    org_id = uuid4()
    proj_id = uuid4()
    auth = AuthContext(
        org_id=org_id, role="owner", user_id=uuid4(), session_id=uuid4(), api_key_id=None
    )

    def _make_app(session: _FakeAsyncSession) -> Any:
        app = create_app(
            session_factory=lambda: _FakeSessionCtx(session),  # type: ignore[arg-type]
            settings=ApiSettings(app_env="production", github_webhook_secret=_SECRET),
        )

        async def _fake_sess() -> Any:
            yield session

        async def _fake_auth() -> AuthContext:
            return auth

        app.dependency_overrides[get_db_session] = _fake_sess
        app.dependency_overrides[get_auth_context] = _fake_auth
        return app

    # Endpoint invalid repo -> 422, missing project -> 404, valid -> 201
    async with AsyncClient(
        transport=ASGITransport(app=_make_app(_FakeAsyncSession([]))), base_url="https://test"
    ) as cli:
        assert (
            await cli.post(
                "/v1/webhooks/endpoints",
                json={"project_id": str(proj_id), "repo_full_name": "bad-no-slash"},
            )
        ).status_code == 422
    async with AsyncClient(
        transport=ASGITransport(app=_make_app(_FakeAsyncSession([None]))), base_url="https://test"
    ) as cli:
        assert (
            await cli.post(
                "/v1/webhooks/endpoints",
                json={"project_id": str(proj_id), "repo_full_name": "acme/app"},
            )
        ).status_code == 404
    async with AsyncClient(
        transport=ASGITransport(app=_make_app(_FakeAsyncSession([proj_id]))),
        base_url="https://test",
    ) as cli:
        assert (
            await cli.post(
                "/v1/webhooks/endpoints",
                json={"project_id": str(proj_id), "repo_full_name": "acme/app"},
            )
        ).status_code == 201

    ep = WebhookEndpointRow(
        id=uuid4(),
        org_id=org_id,
        project_id=proj_id,
        repo_full_name="acme/app",
        active=True,
        created_at=datetime.now(UTC),
    )
    pr_body = json.dumps(
        {
            "action": "opened",
            "repository": {"full_name": "acme/app"},
            "pull_request": {
                "number": 12,
                "head": {"repo": {"full_name": "acme/app"}, "sha": "abc123"},
                "base": {"repo": {"full_name": "acme/app"}},
            },
        }
    ).encode("utf-8")

    # Bad signature -> 401
    async with AsyncClient(
        transport=ASGITransport(app=_make_app(_FakeAsyncSession([]))), base_url="https://test"
    ) as cli:
        assert (
            await cli.post(
                "/v1/webhooks/github",
                content=pr_body,
                headers={"X-Hub-Signature-256": "sha256=bad"},
            )
        ).status_code == 401

    # Missing delivery/event headers -> 400
    async with AsyncClient(
        transport=ASGITransport(app=_make_app(_FakeAsyncSession([]))), base_url="https://test"
    ) as cli:
        assert (
            await cli.post(
                "/v1/webhooks/github",
                content=pr_body,
                headers={"X-Hub-Signature-256": _sign(pr_body)},
            )
        ).status_code == 400

    # Invalid JSON / non-object / missing repo -> 400
    for bad_raw in (b"{bad", b"[]", b"{}"):
        async with AsyncClient(
            transport=ASGITransport(app=_make_app(_FakeAsyncSession([]))), base_url="https://test"
        ) as cli:
            assert (
                await cli.post(
                    "/v1/webhooks/github",
                    content=bad_raw,
                    headers={
                        "X-GitHub-Event": "pull_request",
                        "X-GitHub-Delivery": "d-bad",
                        "X-Hub-Signature-256": _sign(bad_raw),
                    },
                )
            ).status_code == 400

    # Unregistered repo -> 404
    async with AsyncClient(
        transport=ASGITransport(app=_make_app(_FakeAsyncSession([None]))), base_url="https://test"
    ) as cli:
        assert (
            await cli.post(
                "/v1/webhooks/github",
                content=pr_body,
                headers={
                    "X-GitHub-Event": "pull_request",
                    "X-GitHub-Delivery": "d-404",
                    "X-Hub-Signature-256": _sign(pr_body),
                },
            )
        ).status_code == 404

    # Duplicate delivery -> 200
    dup = WebhookDeliveryRow(
        id=uuid4(),
        org_id=org_id,
        delivery_id="d-dup",
        event_type="pull_request",
        repo_full_name="acme/app",
        pr_number=12,
        status="accepted",
        is_fork=False,
        created_at=datetime.now(UTC),
    )
    async with AsyncClient(
        transport=ASGITransport(app=_make_app(_FakeAsyncSession([ep, dup]))),
        base_url="https://test",
    ) as cli:
        r = await cli.post(
            "/v1/webhooks/github",
            content=pr_body,
            headers={
                "X-GitHub-Event": "pull_request",
                "X-GitHub-Delivery": "d-dup",
                "X-Hub-Signature-256": _sign(pr_body),
            },
        )
        assert r.status_code == 200 and r.json()["duplicate"] is True

    # Valid PR -> 202 accepted + outbox job added
    sess_ok = _FakeAsyncSession([ep, None])
    async with AsyncClient(
        transport=ASGITransport(app=_make_app(sess_ok)), base_url="https://test"
    ) as cli:
        r = await cli.post(
            "/v1/webhooks/github",
            content=pr_body,
            headers={
                "X-GitHub-Event": "pull_request",
                "X-GitHub-Delivery": "d-ok",
                "X-Hub-Signature-256": _sign(pr_body),
            },
        )
        assert r.status_code == 202
        assert any(isinstance(x, OutboxJobRow) for x in sess_ok.added)

    # Missing head.repo fails closed as ignored_fork (zero outbox job)
    missing_head_body = json.dumps(
        {
            "action": "opened",
            "repository": {"full_name": "acme/app"},
            "pull_request": {
                "number": 13,
                "head": {"repo": None, "sha": "abc123"},
                "base": {"repo": {"full_name": "acme/app"}},
            },
        }
    ).encode("utf-8")
    sess_fork = _FakeAsyncSession([ep, None])
    async with AsyncClient(
        transport=ASGITransport(app=_make_app(sess_fork)), base_url="https://test"
    ) as cli:
        r = await cli.post(
            "/v1/webhooks/github",
            content=missing_head_body,
            headers={
                "X-GitHub-Event": "pull_request",
                "X-GitHub-Delivery": "d-null-repo",
                "X-Hub-Signature-256": _sign(missing_head_body),
            },
        )
        assert r.status_code == 200
        assert r.json()["status"] == "ignored_fork"
        assert r.json()["is_fork"] is True
        assert not any(isinstance(x, OutboxJobRow) for x in sess_fork.added)


async def test_worker_process_outbox_job_branches_offline() -> None:
    worker_tasks._BREAKERS.clear()
    # Empty queue -> False
    empty_sess = _FakeAsyncSession([[], [], None])
    assert (
        await worker_tasks.run_outbox_relay(
            {"session_factory": lambda: _FakeSessionCtx(empty_sess)}
        )
        is False
    )

    # github_pr_comment job invokes handler and completes
    called: list[dict[str, Any]] = []

    async def _gh(payload: dict[str, Any]) -> None:
        called.append(payload)

    job = OutboxJobRow(
        id=uuid4(),
        org_id=uuid4(),
        job_type="github_pr_comment",
        status="pending",
        payload_json={"pr_number": 5},
        attempts=0,
        max_attempts=3,
        next_attempt_at=datetime.now(UTC),
        locked_until=None,
        last_error=None,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    sessions = [
        _FakeAsyncSession([[], [], job]),
        _FakeAsyncSession([]),
    ]
    assert (
        await worker_tasks.process_outbox_job(
            lambda: _FakeSessionCtx(sessions.pop(0)),  # type: ignore[arg-type]
            github_comment_handler=_gh,
        )
        is True
    )
    assert called == [{"pr_number": 5}]

    # Unsupported job_type records failure and schedules retry
    bad_job = OutboxJobRow(
        id=uuid4(),
        org_id=uuid4(),
        job_type="unknown_type",
        status="pending",
        payload_json={},
        attempts=0,
        max_attempts=3,
        next_attempt_at=datetime.now(UTC),
        locked_until=None,
        last_error=None,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    fail_sessions = [
        _FakeAsyncSession([[], [], bad_job]),
        _FakeAsyncSession([]),
        _FakeAsyncSession([bad_job]),
    ]
    assert (
        await worker_tasks.process_outbox_job(
            lambda: _FakeSessionCtx(fail_sessions.pop(0)),  # type: ignore[arg-type]
        )
        is True
    )
    assert bad_job.status == "pending"

    # Open circuit breaker short-circuits cleanly
    cb = CircuitBreaker(failure_threshold=1, recovery_timeout_seconds=60.0)
    cb.record_failure()
    worker_tasks._BREAKERS["github_pr_comment"] = cb
    cb_job = SimpleNamespace(
        id=uuid4(),
        org_id=uuid4(),
        job_type="github_pr_comment",
        status="pending",
        payload_json={},
        attempts=0,
        max_attempts=3,
        locked_until=None,
        last_error=None,
        updated_at=datetime.now(UTC),
    )
    cb_sessions = [
        _FakeAsyncSession([[], [], cb_job]),
        _FakeAsyncSession([cb_job]),
    ]
    assert (
        await worker_tasks.process_outbox_job(
            lambda: _FakeSessionCtx(cb_sessions.pop(0)),  # type: ignore[arg-type]
        )
        is True
    )
    worker_tasks._BREAKERS.clear()
    assert len(worker_tasks._to_domain_cases([{"case_id": "c1", "query": "q"}])) == 1


async def test_list_datasets_endpoint_cursor_pagination_and_bad_cursor_offline() -> None:
    from evalgate.infrastructure.db.models import EvalDatasetRow

    org_id = uuid4()
    proj_id = uuid4()
    auth = AuthContext(org_id=org_id, role="viewer", user_id=None, session_id=None, api_key_id=None)
    now = datetime.now(UTC)
    rows = [
        EvalDatasetRow(
            id=uuid4(),
            org_id=org_id,
            project_id=proj_id,
            name="ds-2",
            content_sha256="a" * 64,
            cases_payload=[{"case_id": "c1", "query": "q"}],
            created_at=now,
        ),
        EvalDatasetRow(
            id=uuid4(),
            org_id=org_id,
            project_id=proj_id,
            name="ds-1",
            content_sha256="b" * 64,
            cases_payload=[{"case_id": "c2", "query": "q2"}],
            created_at=now,
        ),
    ]

    def _make_app(session: _FakeAsyncSession) -> Any:
        app = create_app(
            session_factory=lambda: _FakeSessionCtx(session),  # type: ignore[arg-type]
            settings=ApiSettings(app_env="production"),
        )

        async def _fake_sess() -> Any:
            yield session

        async def _fake_auth() -> AuthContext:
            return auth

        app.dependency_overrides[get_db_session] = _fake_sess
        app.dependency_overrides[get_auth_context] = _fake_auth
        return app

    async with AsyncClient(
        transport=ASGITransport(app=_make_app(_FakeAsyncSession([rows]))), base_url="https://test"
    ) as cli:
        ok = await cli.get("/v1/datasets?limit=1")
        assert ok.status_code == 200
        body = ok.json()
        assert len(body["items"]) == 1
        assert body["items"][0]["name"] == "ds-2"
        assert body["next_cursor"] is not None

    async with AsyncClient(
        transport=ASGITransport(app=_make_app(_FakeAsyncSession([]))), base_url="https://test"
    ) as cli:
        bad = await cli.get("/v1/datasets?cursor=not-a-valid-cursor!!!")
        assert bad.status_code == 400
        assert bad.headers["content-type"].startswith("application/problem+json")
