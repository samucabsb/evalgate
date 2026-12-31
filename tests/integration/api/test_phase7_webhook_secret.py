"""Real PostgreSQL 17 integration tests for per-endpoint webhook secret_env_key (0003)."""

from __future__ import annotations

import hashlib
import hmac
import json

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from evalgate.api import ApiSettings, create_app
from evalgate.infrastructure.db.models import OrganizationRow, ProjectRow, WebhookEndpointRow
from evalgate.infrastructure.db.session import create_session_factory

_GLOBAL_SECRET = "global-fallback-secret"
_TENANT_SECRET = "tenant-acme-secret"


def _sign(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


@pytest.mark.postgres
async def test_webhook_secret_env_key_validation_and_fail_closed_hmac(
    db_engine: AsyncEngine,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = create_app(
        session_factory=create_session_factory(db_engine),
        settings=ApiSettings(app_env="production", github_webhook_secret=_GLOBAL_SECRET),
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://testserver") as cli:
        reg = await cli.post(
            "/v1/auth/register",
            json={
                "email": "wh7@example.com",
                "password": "test-password-1234",
                "org_slug": "org-wh7",
                "org_name": "Org WH7",
            },
        )
        assert reg.status_code == 201
        proj_id = (await cli.post("/v1/projects", json={"slug": "p-wh7", "name": "WH7"})).json()[
            "id"
        ]

        # Reject dangerous env var names (422)
        bad_ep = await cli.post(
            "/v1/webhooks/endpoints",
            json={
                "project_id": proj_id,
                "repo_full_name": "acme/bad",
                "secret_env_key": "EVALGATE_DATABASE_URL",
            },
        )
        assert bad_ep.status_code == 422

        # Register valid per-tenant secret_env_key
        ok_ep = await cli.post(
            "/v1/webhooks/endpoints",
            json={
                "project_id": proj_id,
                "repo_full_name": "acme/scoped",
                "secret_env_key": "EVALGATE_WH_SECRET_ACME_TEST",
            },
        )
        assert ok_ep.status_code == 201, ok_ep.text
        assert ok_ep.json()["secret_env_key"] == "EVALGATE_WH_SECRET_ACME_TEST"

        body = json.dumps(
            {
                "action": "opened",
                "repository": {"full_name": "acme/scoped"},
                "pull_request": {
                    "number": 1,
                    "head": {"repo": {"full_name": "acme/scoped"}, "sha": "a" * 40},
                    "base": {"repo": {"full_name": "acme/scoped"}},
                },
            }
        ).encode("utf-8")
        headers_base = {
            "Content-Type": "application/json",
            "X-GitHub-Event": "pull_request",
            "X-GitHub-Delivery": "deliv-s7-1",
        }

        # Unset env var -> fail-closed 401 (does NOT fall back to global secret)
        monkeypatch.delenv("EVALGATE_WH_SECRET_ACME_TEST", raising=False)
        unset_resp = await cli.post(
            "/v1/webhooks/github",
            content=body,
            headers={**headers_base, "X-Hub-Signature-256": _sign(body, _GLOBAL_SECRET)},
        )
        assert unset_resp.status_code == 401

        # Set env var -> global secret still 401, tenant secret -> 202
        monkeypatch.setenv("EVALGATE_WH_SECRET_ACME_TEST", _TENANT_SECRET)
        wrong_resp = await cli.post(
            "/v1/webhooks/github",
            content=body,
            headers={**headers_base, "X-Hub-Signature-256": _sign(body, _GLOBAL_SECRET)},
        )
        assert wrong_resp.status_code == 401

        ok_resp = await cli.post(
            "/v1/webhooks/github",
            content=body,
            headers={**headers_base, "X-Hub-Signature-256": _sign(body, _TENANT_SECRET)},
        )
        assert ok_resp.status_code == 202

    # Direct DB CHECK constraint rejects unprefixed secret_env_key
    from datetime import UTC, datetime
    from uuid import uuid4

    org = OrganizationRow(id=uuid4(), slug="org-ck", name="Org CK", created_at=datetime.now(UTC))
    db_session.add(org)
    await db_session.flush()
    proj = ProjectRow(
        id=uuid4(), org_id=org.id, slug="p-ck", name="CK", created_at=datetime.now(UTC)
    )
    db_session.add(proj)
    await db_session.flush()
    db_session.add(
        WebhookEndpointRow(
            org_id=org.id,
            project_id=proj.id,
            repo_full_name="acme/ck-fail",
            secret_env_key="EVALGATE_METRICS_TOKEN",
            active=True,
            created_at=datetime.now(UTC),
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()
