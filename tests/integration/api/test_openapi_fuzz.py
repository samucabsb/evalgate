"""Property-based (Hypothesis) and authenticated OpenAPI fuzz tests (Schemathesis)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
import schemathesis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from evalgate.api import ApiSettings, create_app
from evalgate.api.routes_evals import CreateRunRequest, EvalCasePayload
from evalgate.infrastructure.db.models import Base
from evalgate.infrastructure.db.repositories import CursorError, decode_cursor, encode_cursor
from evalgate.infrastructure.db.session import create_async_db_engine, create_session_factory

_FUZZ_TARGETS = (
    ("POST", "/v1/projects"),
    ("POST", "/v1/datasets"),
    ("POST", "/v1/runs"),
    ("POST", "/v1/compare"),
    ("POST", "/v1/auth/login"),
    ("POST", "/v1/auth/register"),
    ("GET", "/v1/runs"),
)


@given(
    dt=st.datetimes(
        min_value=datetime(2000, 1, 1),
        max_value=datetime(2100, 1, 1),
        timezones=st.just(UTC),
    ),
    row_id=st.uuids(),
)
@settings(max_examples=40, deadline=None)
def test_cursor_roundtrip_property(dt: datetime, row_id: Any) -> None:
    token = encode_cursor(dt, row_id)
    assert decode_cursor(token) == (dt, row_id)


@given(raw=st.text(max_size=200))
@settings(max_examples=60, deadline=None)
def test_decode_cursor_never_raises_unexpected_error(raw: str) -> None:
    try:
        decode_cursor(raw)
    except CursorError:
        return


@given(
    field_name=st.sampled_from(["required_patterns", "forbidden_patterns", "extra_field"]),
    pattern=st.text(min_size=1, max_size=40),
)
@settings(max_examples=20, deadline=None)
def test_eval_case_payload_rejects_custom_regex_and_extra_fields(
    field_name: str, pattern: str
) -> None:
    with pytest.raises(ValidationError):
        EvalCasePayload.model_validate({"case_id": "c1", "query": "q", field_name: [pattern]})


@given(
    bad_sha=st.text(max_size=80).filter(
        lambda s: len(s) != 64 or any(c not in "0123456789abcdef" for c in s)
    )
)
@settings(max_examples=30, deadline=None)
def test_create_run_request_rejects_invalid_manifest_sha256(bad_sha: str) -> None:
    with pytest.raises(ValidationError):
        CreateRunRequest(dataset_id=uuid4(), run_id="valid-run", manifest_sha256=bad_sha)


def _build_fuzzed_app(database_url: str) -> FastAPI:
    engine = create_async_db_engine(database_url)

    @asynccontextmanager
    async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
                for table in reversed(Base.metadata.sorted_tables):
                    await conn.execute(table.delete())
            yield
        finally:
            await engine.dispose()

    return create_app(
        session_factory=create_session_factory(engine),
        settings=ApiSettings(app_env="local", commit_sha="fuzz"),
        lifespan=_lifespan,
    )


@pytest.mark.postgres
def test_authenticated_openapi_fuzz_zero_500(database_url: str) -> None:
    app = _build_fuzzed_app(database_url)
    with TestClient(app, raise_server_exceptions=False) as client:
        reg = client.post(
            "/v1/auth/register",
            json={
                "email": "fuzz-owner@example.com",
                "password": "test-password-1234",
                "org_slug": "org-fuzz",
                "org_name": "Org Fuzz",
            },
        )
        assert reg.status_code == 201, reg.text

        proj = client.post("/v1/projects", json={"slug": "fuzz-proj", "name": "Fuzz Project"})
        assert proj.status_code == 201, proj.text

        key_resp = client.post("/v1/api-keys", json={"role": "editor", "live": False})
        assert key_resp.status_code == 201, key_resp.text
        editor_key = key_resp.json()["api_key"]

        schema = schemathesis.openapi.from_dict(app.openapi())
        auth_headers = {"Authorization": f"Bearer {editor_key}"}

        for method, path in _FUZZ_TARGETS:
            operation = schema[path][method]
            use_auth = not path.startswith("/v1/auth/")

            @given(case=operation.as_strategy())
            @settings(
                max_examples=8,
                deadline=None,
                suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
            )
            def _exercise(
                case: Any,
                _auth: bool = use_auth,
                _method: str = method,
                _path: str = path,
            ) -> None:
                headers: dict[str, str] = {"Content-Type": "application/json"}
                if _auth:
                    headers.update(auth_headers)
                params = case.query if isinstance(case.query, dict) else None
                content: bytes | None = None
                if case.body is not None and type(case.body).__name__ != "NotSet":
                    if isinstance(case.body, bytes):
                        content = case.body
                    elif isinstance(case.body, str):
                        content = case.body.encode("utf-8")
                    else:
                        content = json.dumps(case.body, allow_nan=True).encode("utf-8")
                response = client.request(
                    method=case.method,
                    url=case.formatted_path,
                    params=params,
                    headers=headers,
                    content=content,
                )
                assert response.status_code < 500, (
                    f"HTTP {response.status_code} on {_method} {_path}: {response.text}"
                )
                if response.status_code >= 400:
                    assert response.headers.get("content-type", "").startswith(
                        "application/problem+json"
                    ), f"Expected RFC 9457 on {_method} {_path}: {response.headers}"

            _exercise()
