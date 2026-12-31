"""Transactional Outbox repository with SKIP LOCKED claim, lease reclaim, and backoff."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from evalgate.infrastructure.db.models import OutboxJobRow


def compute_backoff_seconds(
    attempt: int,
    *,
    base_seconds: float = 2.0,
    max_seconds: float = 300.0,
) -> float:
    """Compute bounded exponential backoff delay for retry attempt >= 1."""
    exp = max(0, attempt - 1)
    return float(min(max_seconds, base_seconds * (2**exp)))


class OutboxRepository:
    """PostgreSQL Transactional Outbox supporting concurrent worker claims and G3-03 reclaim."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def enqueue_job(
        self,
        *,
        org_id: UUID,
        job_type: str,
        payload_json: dict[str, Any],
        max_attempts: int = 3,
        now: datetime | None = None,
    ) -> OutboxJobRow:
        ts = now or datetime.now(UTC)
        row = OutboxJobRow(
            org_id=org_id,
            job_type=job_type,
            status="pending",
            payload_json=payload_json,
            attempts=0,
            max_attempts=max_attempts,
            next_attempt_at=ts,
            locked_until=None,
            last_error=None,
            created_at=ts,
            updated_at=ts,
        )
        self._session.add(row)
        await self._session.flush()
        return row

    async def reclaim_expired_leases(self, *, now: datetime | None = None) -> int:
        """Return expired processing jobs to pending, or dead_letter if attempts exhausted."""
        ts = now or datetime.now(UTC)
        dead_res = await self._session.execute(
            update(OutboxJobRow)
            .where(
                OutboxJobRow.status == "processing",
                OutboxJobRow.locked_until.is_not(None),
                OutboxJobRow.locked_until < ts,
                OutboxJobRow.attempts >= OutboxJobRow.max_attempts,
            )
            .values(
                status="dead_letter",
                locked_until=None,
                last_error="lease expired after max_attempts",
                updated_at=ts,
            )
            .returning(OutboxJobRow.id)
        )
        requeue_res = await self._session.execute(
            update(OutboxJobRow)
            .where(
                OutboxJobRow.status == "processing",
                OutboxJobRow.locked_until.is_not(None),
                OutboxJobRow.locked_until < ts,
                OutboxJobRow.attempts < OutboxJobRow.max_attempts,
            )
            .values(
                status="pending",
                locked_until=None,
                next_attempt_at=ts,
                updated_at=ts,
            )
            .returning(OutboxJobRow.id)
        )
        return len(dead_res.scalars().all()) + len(requeue_res.scalars().all())

    async def claim_next_job(
        self,
        *,
        lease_seconds: int = 60,
        now: datetime | None = None,
    ) -> OutboxJobRow | None:
        """Atomically claim one due pending job using FOR UPDATE SKIP LOCKED."""
        ts = now or datetime.now(UTC)
        stmt = (
            select(OutboxJobRow)
            .where(
                OutboxJobRow.status == "pending",
                OutboxJobRow.next_attempt_at <= ts,
            )
            .order_by(OutboxJobRow.next_attempt_at, OutboxJobRow.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        row.status = "processing"
        row.attempts += 1
        row.locked_until = ts + timedelta(seconds=lease_seconds)
        row.updated_at = ts
        await self._session.flush()
        return row

    async def mark_completed(self, job_id: UUID, *, now: datetime | None = None) -> None:
        ts = now or datetime.now(UTC)
        await self._session.execute(
            update(OutboxJobRow)
            .where(OutboxJobRow.id == job_id)
            .values(status="completed", locked_until=None, updated_at=ts)
        )

    async def mark_failed(
        self,
        job_id: UUID,
        *,
        error: str,
        now: datetime | None = None,
        base_backoff_seconds: float = 2.0,
    ) -> str:
        """Schedule exponential retry or transition to dead_letter when attempts >= max_attempts."""
        ts = now or datetime.now(UTC)
        row = (
            await self._session.execute(select(OutboxJobRow).where(OutboxJobRow.id == job_id))
        ).scalar_one()
        truncated = error[:500]
        if row.attempts >= row.max_attempts:
            row.status = "dead_letter"
            row.locked_until = None
            row.last_error = truncated
            row.updated_at = ts
        else:
            delay = compute_backoff_seconds(row.attempts, base_seconds=base_backoff_seconds)
            row.status = "pending"
            row.locked_until = None
            row.next_attempt_at = ts + timedelta(seconds=delay)
            row.last_error = truncated
            row.updated_at = ts
        await self._session.flush()
        return row.status

    async def count_pending_jobs(self) -> int:
        """Return count of outbox jobs currently in pending status."""
        stmt = (
            select(func.count()).select_from(OutboxJobRow).where(OutboxJobRow.status == "pending")
        )
        value = (await self._session.execute(stmt)).scalar_one()
        return int(value)
