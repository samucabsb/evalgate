"""Real PostgreSQL integration tests for GitHub webhook endpoints, HMAC, fork guard, and races."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from evalgate.api import ApiSettings, create_app
from evalgate.infrastructure.db.models import OutboxJobRow, WebhookDeliveryRow
from evalgate.infrastructure.db.session import create_session_factory

_WEBHOOK_SECRET = "test-webhook-secret"


def _sign(body: bytes, secret: str = _WEBHOOK_SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


@pytest.mark.postgres
async def test_webhook_unique_repo_hmac_fork_guard_and_concurrent_delivery_idempotency(
    db_engine: AsyncEngine,
    db_session: AsyncSession,
) -> None:
    app = create_app(
        session_factory=create_session_factory(db_engine),
        settings=ApiSettings(
            app_env="production",
            commit_sha="p3",
            github_webhook_secret=_WEBHOOK_SECRET,
        ),
    )
    async with (
        AsyncClient(transport=ASGITransport(app=app), base_url="https://testserver") as cli_a,
        AsyncClient(transport=ASGITransport(app=app), base_url="https://testserver") as cli_b,
    ):
        await cli_a.post(
            "/v1/auth/register",
            json={
                "email": "wh-a@example.com",
                "password": "test-password-1234",
                "org_slug": "org-wh-a",
                "org_name": "Org WH A",
            },
        )
        await cli_b.post(
            "/v1/auth/register",
            json={
                "email": "wh-b@example.com",
                "password": "test-password-1234",
                "org_slug": "org-wh-b",
                "org_name": "Org WH B",
            },
        )
        proj_a = (
            await cli_a.post("/v1/projects", json={"slug": "p-wh", "name": "WH Proj"})
        ).json()["id"]

        # Owner registers webhook endpoint for repo
        ep_ok = await cli_a.post(
            "/v1/webhooks/endpoints",
            json={"project_id": proj_a, "repo_full_name": "acme/rag-app"},
        )
        assert ep_ok.status_code == 201, ep_ok.text

        # Org B cannot hijack same repo_full_name (409) or reference Org A project (404)
        proj_b = (
            await cli_b.post("/v1/projects", json={"slug": "p-whb", "name": "WHB Proj"})
        ).json()["id"]
        hijack = await cli_b.post(
            "/v1/webhooks/endpoints",
            json={"project_id": proj_b, "repo_full_name": "acme/rag-app"},
        )
        assert hijack.status_code == 409
        idor = await cli_b.post(
            "/v1/webhooks/endpoints",
            json={"project_id": proj_a, "repo_full_name": "other/repo"},
        )
        assert idor.status_code == 404

        # Invalid HMAC -> 401
        raw_ok = json.dumps(
            {
                "action": "opened",
                "repository": {"full_name": "acme/rag-app"},
                "pull_request": {
                    "number": 7,
                    "head": {"repo": {"full_name": "acme/rag-app"}, "sha": "deadbeef"},
                    "base": {"repo": {"full_name": "acme/rag-app"}},
                },
            }
        ).encode("utf-8")
        bad_sig = await cli_a.post(
            "/v1/webhooks/github",
            content=raw_ok,
            headers={
                "Content-Type": "application/json",
                "X-GitHub-Event": "pull_request",
                "X-GitHub-Delivery": f"deliv-bad-{uuid4().hex[:6]}",
                "X-Hub-Signature-256": "sha256=0000",
            },
        )
        assert bad_sig.status_code == 401

        # Fork PR -> 200 ignored_fork, zero outbox job
        fork_body = json.dumps(
            {
                "action": "opened",
                "repository": {"full_name": "acme/rag-app"},
                "pull_request": {
                    "number": 8,
                    "head": {"repo": {"full_name": "stranger/rag-app"}, "sha": "badc0de"},
                    "base": {"repo": {"full_name": "acme/rag-app"}},
                },
            }
        ).encode("utf-8")
        fork_resp = await cli_a.post(
            "/v1/webhooks/github",
            content=fork_body,
            headers={
                "Content-Type": "application/json",
                "X-GitHub-Event": "pull_request",
                "X-GitHub-Delivery": f"deliv-fork-{uuid4().hex[:6]}",
                "X-Hub-Signature-256": _sign(fork_body),
            },
        )
        assert fork_resp.status_code == 200
        assert fork_resp.json()["status"] == "ignored_fork"

        # Concurrent duplicate delivery -> only 1 delivery row & 1 outbox job
        deliv_id = f"deliv-dup-{uuid4().hex[:8]}"
        headers = {
            "Content-Type": "application/json",
            "X-GitHub-Event": "pull_request",
            "X-GitHub-Delivery": deliv_id,
            "X-Hub-Signature-256": _sign(raw_ok),
        }
        res_pair = await asyncio.gather(
            cli_a.post("/v1/webhooks/github", content=raw_ok, headers=headers),
            cli_a.post("/v1/webhooks/github", content=raw_ok, headers=headers),
        )
        assert sorted(r.status_code for r in res_pair) == [200, 202]

        jobs = (await db_session.execute(select(OutboxJobRow))).scalars().all()
        assert len(jobs) == 1
        assert jobs[0].job_type == "github_pr_comment"

        deliveries = (
            (
                await db_session.execute(
                    select(WebhookDeliveryRow).where(WebhookDeliveryRow.delivery_id == deliv_id)
                )
            )
            .scalars()
            .all()
        )
        assert len(deliveries) == 1
