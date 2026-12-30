"""Real PostgreSQL integration tests for migrations, constraints, and TenantRepository."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from evalgate.infrastructure.db.models import ApiKeyRow, EvalRunRow, UserRow
from evalgate.infrastructure.db.repositories import (
    CursorError,
    DuplicateRunError,
    TenantRepository,
    decode_cursor,
    encode_cursor,
)
from evalgate.infrastructure.db.session import check_database_ready

REPO_ROOT = Path(__file__).resolve().parents[3]
SHA_A = "a" * 64
SHA_B = "b" * 64


def _run_alembic(database_url: str, *args: str) -> None:
    env = {**os.environ, "EVALGATE_DATABASE_URL": database_url}
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"alembic {args} failed: {result.stderr}\n{result.stdout}"


@pytest.mark.postgres
async def test_alembic_upgrade_downgrade_upgrade_cycle(database_url: str) -> None:
    _run_alembic(database_url, "upgrade", "head")
    _run_alembic(database_url, "downgrade", "base")
    _run_alembic(database_url, "upgrade", "head")


@pytest.mark.postgres
async def test_database_ready_check(db_engine: AsyncEngine) -> None:
    assert await check_database_ready(db_engine) is True


@pytest.mark.postgres
async def test_db_constraints_lowercase_email_api_key_role_and_composite_fk(
    db_session: AsyncSession,
) -> None:
    repo = TenantRepository(db_session)
    org_a = await repo.create_organization(slug=f"org-a-{uuid4().hex[:6]}", name="Org A")
    org_b = await repo.create_organization(slug=f"org-b-{uuid4().hex[:6]}", name="Org B")
    proj_a = await repo.create_project(org_id=org_a.id, slug="proj-a", name="Project A")
    proj_b = await repo.create_project(org_id=org_b.id, slug="proj-b", name="Project B")
    ds_a = await repo.create_dataset(
        org_id=org_a.id,
        project_id=proj_a.id,
        name="ds-a",
        content_sha256=SHA_A,
        cases_payload=[{"case_id": "c-1", "query": "q"}],
    )
    ds_b = await repo.create_dataset(
        org_id=org_b.id,
        project_id=proj_b.id,
        name="ds-b",
        content_sha256=SHA_B,
        cases_payload=[{"case_id": "c-1", "query": "q"}],
    )
    org_a_id, org_b_id = org_a.id, org_b.id
    proj_a_id, proj_b_id = proj_a.id, proj_b.id
    ds_a_id, ds_b_id = ds_a.id, ds_b.id
    await db_session.commit()

    # CHECK (email = lower(email))
    db_session.add(
        UserRow(
            email="UPPER@Example.com",
            password_hash="not-a-secret",
            created_at=datetime.now(UTC),
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()

    # api_keys role CHECK IN ('editor', 'viewer')
    db_session.add(
        ApiKeyRow(
            org_id=org_a_id,
            prefix=f"eg_test_{uuid4().hex[:8]}",
            key_sha256=SHA_A,
            role="owner",
            created_at=datetime.now(UTC),
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()

    # Composite FK anti-IDOR: org_a run cannot reference proj_b/ds_b
    db_session.add(
        EvalRunRow(
            org_id=org_a_id,
            project_id=proj_b_id,
            dataset_id=ds_a_id,
            run_id="cross-proj",
            provider="stub",
            manifest_sha256=SHA_A,
            repeats=1,
            seed=1,
            case_count=1,
            tokens_in=10,
            tokens_out=5,
            cached_tokens=0,
            cache_hit_ratio=Decimal("0.000000"),
            latency_p50_ms=Decimal("10.000000"),
            latency_p95_ms=Decimal("10.000000"),
            total_usd=Decimal("0.000000"),
            usd_per_task=Decimal("0.000000"),
            cost_per_success_usd=Decimal("0.000000"),
            case_outcomes=[{"case_id": "c-1", "passed": True}],
            created_at=datetime.now(UTC),
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()

    db_session.add(
        EvalRunRow(
            org_id=org_a_id,
            project_id=proj_a_id,
            dataset_id=ds_b_id,
            run_id="cross-ds",
            provider="stub",
            manifest_sha256=SHA_A,
            repeats=1,
            seed=1,
            case_count=1,
            tokens_in=10,
            tokens_out=5,
            cached_tokens=0,
            cache_hit_ratio=Decimal("0.000000"),
            latency_p50_ms=Decimal("10.000000"),
            latency_p95_ms=Decimal("10.000000"),
            total_usd=Decimal("0.000000"),
            usd_per_task=Decimal("0.000000"),
            cost_per_success_usd=Decimal("0.000000"),
            case_outcomes=[{"case_id": "c-1", "passed": True}],
            created_at=datetime.now(UTC),
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()

    # CHECK (cached_tokens <= tokens_in)
    db_session.add(
        EvalRunRow(
            org_id=org_a_id,
            project_id=proj_a_id,
            dataset_id=ds_a_id,
            run_id="bad-cache",
            provider="stub",
            manifest_sha256=SHA_A,
            repeats=1,
            seed=1,
            case_count=1,
            tokens_in=10,
            tokens_out=5,
            cached_tokens=11,
            cache_hit_ratio=Decimal("0.000000"),
            latency_p50_ms=Decimal("10.000000"),
            latency_p95_ms=Decimal("10.000000"),
            total_usd=Decimal("0.000000"),
            usd_per_task=Decimal("0.000000"),
            cost_per_success_usd=Decimal("0.000000"),
            case_outcomes=[{"case_id": "c-1", "passed": True}],
            created_at=datetime.now(UTC),
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()
    assert org_b_id != org_a_id


@pytest.mark.postgres
async def test_repository_unique_run_id_isolation_and_cursor_pagination(
    db_session: AsyncSession,
) -> None:
    repo = TenantRepository(db_session)
    org_a = await repo.create_organization(slug=f"pa-{uuid4().hex[:6]}", name="PA")
    org_b = await repo.create_organization(slug=f"pb-{uuid4().hex[:6]}", name="PB")
    proj_a = await repo.create_project(org_id=org_a.id, slug="p1", name="P1")
    proj_b = await repo.create_project(org_id=org_b.id, slug="p1", name="P1")
    ds_a = await repo.create_dataset(
        org_id=org_a.id,
        project_id=proj_a.id,
        name="ds",
        content_sha256=SHA_A,
        cases_payload=[{"case_id": "c-1", "query": "q"}],
    )
    ds_b = await repo.create_dataset(
        org_id=org_b.id,
        project_id=proj_b.id,
        name="ds",
        content_sha256=SHA_A,
        cases_payload=[{"case_id": "c-1", "query": "q"}],
    )

    org_a_id, org_b_id = org_a.id, org_b.id
    proj_a_id, ds_a_id = proj_a.id, ds_a.id
    base_ts = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
    for idx in range(3):
        await repo.create_run(
            org_id=org_a_id,
            project_id=proj_a_id,
            dataset_id=ds_a_id,
            run_id=f"run-{idx}",
            provider="stub",
            manifest_sha256=SHA_B,
            repeats=2,
            seed=idx,
            case_count=1,
            tokens_in=100,
            tokens_out=50,
            cached_tokens=20,
            cache_hit_ratio=Decimal("0.200000"),
            latency_p50_ms=Decimal("50.000000"),
            latency_p95_ms=Decimal("80.000000"),
            total_usd=Decimal("0.000100"),
            usd_per_task=Decimal("0.000100"),
            cost_per_success_usd=Decimal("0.000100"),
            case_outcomes=[{"case_id": "c-1", "passed": True}],
            metric_snapshots=[
                {
                    "metric_name": "recall@5",
                    "samples_decimal_str": ["0.800000", "0.820000"],
                    "mean_value": Decimal("0.810000"),
                    "noise_floor": Decimal("0.010000"),
                }
            ],
            created_at=base_ts + timedelta(seconds=idx),
        )

    # Same run_id in another org is allowed
    await repo.create_run(
        org_id=org_b_id,
        project_id=proj_b.id,
        dataset_id=ds_b.id,
        run_id="run-0",
        provider="stub",
        manifest_sha256=SHA_B,
        repeats=1,
        seed=1,
        case_count=1,
        tokens_in=10,
        tokens_out=5,
        cached_tokens=0,
        cache_hit_ratio=Decimal("0.000000"),
        latency_p50_ms=Decimal("10.000000"),
        latency_p95_ms=Decimal("10.000000"),
        total_usd=Decimal("0.000000"),
        usd_per_task=Decimal("0.000000"),
        cost_per_success_usd=Decimal("0.000000"),
        case_outcomes=[{"case_id": "c-1", "passed": True}],
        metric_snapshots=[],
        created_at=base_ts,
    )
    await db_session.commit()

    # Duplicate (org_id, run_id) raises DuplicateRunError
    with pytest.raises(DuplicateRunError):
        await repo.create_run(
            org_id=org_a_id,
            project_id=proj_a_id,
            dataset_id=ds_a_id,
            run_id="run-0",
            provider="stub",
            manifest_sha256=SHA_B,
            repeats=1,
            seed=99,
            case_count=1,
            tokens_in=10,
            tokens_out=5,
            cached_tokens=0,
            cache_hit_ratio=Decimal("0.000000"),
            latency_p50_ms=Decimal("10.000000"),
            latency_p95_ms=Decimal("10.000000"),
            total_usd=Decimal("0.000000"),
            usd_per_task=Decimal("0.000000"),
            cost_per_success_usd=Decimal("0.000000"),
            case_outcomes=[{"case_id": "c-1", "passed": True}],
            metric_snapshots=[],
            created_at=base_ts,
        )
    await db_session.rollback()

    # Cross-tenant isolation
    assert await repo.get_run_by_run_id(org_b_id, "run-2") is None
    assert await repo.get_run_by_run_id(org_a_id, "run-2") is not None

    # Disjoint deterministic cursor pagination (DESC)
    page1, cursor1 = await repo.list_runs(org_a_id, limit=2)
    assert [r.run_id for r in page1] == ["run-2", "run-1"]
    assert cursor1 is not None

    page2, cursor2 = await repo.list_runs(org_a_id, limit=2, cursor=cursor1)
    assert [r.run_id for r in page2] == ["run-0"]
    assert cursor2 is None

    # Invalid cursor raises CursorError
    with pytest.raises(CursorError):
        decode_cursor("not-valid-base64!!!")

    round_trip_id = uuid4()
    encoded = encode_cursor(base_ts, round_trip_id)
    assert decode_cursor(encoded) == (base_ts, round_trip_id)
