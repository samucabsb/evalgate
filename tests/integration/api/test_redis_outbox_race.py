"""Real PostgreSQL 17 + Redis 7 integration tests for rate limit, traces, outbox, and races."""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from evalgate.api import ApiSettings, create_app
from evalgate.infrastructure.db.models import EvalRunRow, EvalTraceRow, OutboxJobRow
from evalgate.infrastructure.db.session import create_session_factory
from evalgate.infrastructure.outbox import OutboxRepository
from evalgate.infrastructure.redis_limiter import DistributedRateLimiter
from evalgate.worker.tasks import process_outbox_job

_MANIFEST_SHA = "c" * 64


@pytest.fixture
def redis_url() -> str:
    url = os.getenv("EVALGATE_TEST_REDIS_URL")
    if not url:
        pytest.skip("EVALGATE_TEST_REDIS_URL not set; skipping Redis integration test")
    return url


@pytest.mark.redis
async def test_redis_shared_rate_limit_across_two_instances(redis_url: str) -> None:
    r1 = Redis.from_url(redis_url, decode_responses=True)
    r2 = Redis.from_url(redis_url, decode_responses=True)
    try:
        key_scope = f"rltest-{uuid4().hex[:8]}"
        lim1 = DistributedRateLimiter(redis_client=r1, limit=2, window_seconds=30)
        lim2 = DistributedRateLimiter(redis_client=r2, limit=2, window_seconds=30)
        assert await lim1.check(key_scope, "1.2.3.4") is None
        assert await lim2.check(key_scope, "1.2.3.4") is None
        retry = await lim1.check(key_scope, "1.2.3.4")
        assert retry is not None and retry >= 1
    finally:
        await r1.aclose()
        await r2.aclose()


@pytest.mark.postgres
async def test_traces_idempotency_redaction_and_concurrent_replay(
    db_engine: AsyncEngine,
    db_session: AsyncSession,
) -> None:
    factory = create_session_factory(db_engine)
    app = create_app(
        session_factory=factory,
        settings=ApiSettings(app_env="production", commit_sha="p3"),
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://testserver") as cli:
        reg_a = await cli.post(
            "/v1/auth/register",
            json={
                "email": "trace-a@example.com",
                "password": "test-password-1234",
                "org_slug": "org-trace-a",
                "org_name": "Org Trace A",
            },
        )
        assert reg_a.status_code == 201
        proj_a = await cli.post("/v1/projects", json={"slug": "p-trace", "name": "Trace Proj"})
        assert proj_a.status_code == 201
        proj_a_id = proj_a.json()["id"]

        key_resp = await cli.post("/v1/api-keys", json={"role": "editor", "live": False})
        editor_key = key_resp.json()["api_key"]
        hdr = {"Authorization": f"Bearer {editor_key}"}

        # Missing Idempotency-Key -> 400 RFC 9457
        missing_hdr = await cli.post(
            "/v1/traces",
            headers=hdr,
            json={"project_id": proj_a_id, "spans": [{"trace_id": "t1", "span_id": "s1"}]},
        )
        assert missing_hdr.status_code == 400
        assert missing_hdr.headers["content-type"].startswith("application/problem+json")

        payload = {
            "project_id": proj_a_id,
            "spans": [
                {
                    "trace_id": "t1",
                    "span_id": "s1",
                    "name": "llm user=bob@example.com",
                    "prompt": "SECRET PROMPT DO NOT STORE",
                    "tokens_in": 42,
                    "attributes": {"gen_ai.system": "stub", "prompt.text": "secret"},
                }
            ],
        }
        idem_key = f"idem-{uuid4().hex[:10]}"
        responses = await asyncio.gather(
            *[
                cli.post("/v1/traces", headers={**hdr, "Idempotency-Key": idem_key}, json=payload)
                for _ in range(3)
            ]
        )
        statuses = sorted(r.status_code for r in responses)
        assert statuses == [200, 200, 201], statuses

        # Diverged payload with same Idempotency-Key -> 409
        conflict = await cli.post(
            "/v1/traces",
            headers={**hdr, "Idempotency-Key": idem_key},
            json={
                "project_id": proj_a_id,
                "spans": [{"trace_id": "t1", "span_id": "s2", "name": "different"}],
            },
        )
        assert conflict.status_code == 409

        # Stored row contains zero raw prompt or email
        rows = (await db_session.execute(select(EvalTraceRow))).scalars().all()
        assert len(rows) == 1
        dumped = str(rows[0].redacted_spans_json)
        assert "SECRET PROMPT" not in dumped
        assert "bob@example.com" not in dumped
        assert "prompt.text" not in dumped

        # Cross-tenant project_id returns 404
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="https://testserver"
        ) as cli_b:
            await cli_b.post(
                "/v1/auth/register",
                json={
                    "email": "trace-b@example.com",
                    "password": "test-password-1234",
                    "org_slug": "org-trace-b",
                    "org_name": "Org Trace B",
                },
            )
            idor = await cli_b.post(
                "/v1/traces",
                headers={"Idempotency-Key": "idor-key"},
                json={"project_id": proj_a_id, "spans": [{"trace_id": "t9", "span_id": "s9"}]},
            )
            assert idor.status_code == 404


@pytest.mark.postgres
async def test_outbox_skip_locked_race_lease_reclaim_backoff_and_async_run(
    db_engine: AsyncEngine,
    db_session: AsyncSession,
) -> None:
    factory = create_session_factory(db_engine)
    app = create_app(
        session_factory=factory,
        settings=ApiSettings(app_env="production", commit_sha="p3"),
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://testserver") as cli:
        reg = await cli.post(
            "/v1/auth/register",
            json={
                "email": "worker@example.com",
                "password": "test-password-1234",
                "org_slug": "org-worker",
                "org_name": "Org Worker",
            },
        )
        assert reg.status_code == 201
        org_id = reg.json()["org_id"]
        proj = await cli.post("/v1/projects", json={"slug": "pw", "name": "PW"})
        proj_id = proj.json()["id"]
        ds = await cli.post(
            "/v1/datasets",
            json={
                "project_id": proj_id,
                "name": "ds-async",
                "cases": [{"case_id": "c1", "query": "hello", "relevant_doc_ids": ["d1"]}],
            },
        )
        ds_id = ds.json()["id"]

        # Enqueue async eval run via API (202)
        queued = await cli.post(
            "/v1/runs/async",
            json={
                "dataset_id": ds_id,
                "run_id": "async-run-001",
                "manifest_sha256": _MANIFEST_SHA,
                "repeats": 2,
                "seed": 42,
            },
        )
        assert queued.status_code == 202, queued.text

    # 2 concurrent workers race to claim the same pending job via SKIP LOCKED
    async def _claim() -> OutboxJobRow | None:
        async with factory() as sess:
            job = await OutboxRepository(sess).claim_next_job(lease_seconds=30)
            await sess.commit()
            return job

    claimed_a, claimed_b = await asyncio.gather(_claim(), _claim())
    winners = [j for j in (claimed_a, claimed_b) if j is not None]
    assert len(winners) == 1
    claimed_id = winners[0].id

    # G3-03: force expired locked_until and verify reclaim returns it to pending
    async with factory() as sess:
        job_row = (
            await sess.execute(select(OutboxJobRow).where(OutboxJobRow.id == claimed_id))
        ).scalar_one()
        job_row.locked_until = datetime.now(UTC) - timedelta(seconds=5)
        await sess.commit()
        reclaimed = await OutboxRepository(sess).reclaim_expired_leases()
        await sess.commit()
        assert reclaimed == 1

    # Process the reclaimed job to completion and verify EvalRunRow exists
    processed = await process_outbox_job(factory)
    assert processed is True
    runs = (await db_session.execute(select(EvalRunRow))).scalars().all()
    assert [r.run_id for r in runs] == ["async-run-001"]

    # Verify repeated failures transition to dead_letter after max_attempts
    async with factory() as sess:
        from uuid import UUID

        bad = await OutboxRepository(sess).enqueue_job(
            org_id=UUID(org_id),
            job_type="eval_run",
            payload_json={"invalid": True},
            max_attempts=2,
        )
        bad_id = bad.id
        await sess.commit()

    for _ in range(2):
        async with factory() as sess:
            repo = OutboxRepository(sess)
            job = await repo.claim_next_job(lease_seconds=30)
            assert job is not None
            await repo.mark_failed(
                job.id,
                error="boom",
                now=datetime.now(UTC),
                base_backoff_seconds=0.0,
            )
            await sess.commit()

    final_row = (
        await db_session.execute(select(OutboxJobRow).where(OutboxJobRow.id == bad_id))
    ).scalar_one()
    assert final_row.status == "dead_letter"
    assert final_row.attempts == 2
