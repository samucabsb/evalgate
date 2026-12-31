"""Tenant-scoped async PostgreSQL repositories and keyset cursor helpers."""

from __future__ import annotations

import base64
import binascii
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import and_, desc, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from evalgate.infrastructure.db.models import (
    EvalDatasetRow,
    EvalRunRow,
    MetricSnapshotRow,
    OrganizationRow,
    ProjectRow,
)


class DuplicateRunError(ValueError):
    """Raised when attempting to persist a duplicate (org_id, run_id)."""


class CursorError(ValueError):
    """Raised when a pagination cursor is malformed or invalid."""


def encode_cursor(created_at: datetime, row_id: UUID) -> str:
    """Encode a deterministic (created_at, id) keyset cursor as base64url."""
    ts = created_at.astimezone(UTC).isoformat()
    raw = f"{ts}|{row_id}".encode()
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    """Decode and strictly validate an opaque keyset pagination cursor."""
    if not cursor or len(cursor) > 128:
        raise CursorError("invalid cursor length")
    padded = cursor + "=" * (-len(cursor) % 4)
    try:
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        ts_part, id_part = decoded.split("|", maxsplit=1)
        created_at = datetime.fromisoformat(ts_part)
        row_id = UUID(id_part)
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise CursorError("malformed pagination cursor") from exc
    if created_at.tzinfo is None:
        raise CursorError("cursor timestamp must be timezone-aware")
    return created_at.astimezone(UTC), row_id


class TenantRepository:
    """Data access layer requiring explicit org_id on every tenant-scoped query."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_organization(
        self,
        *,
        slug: str,
        name: str,
        created_at: datetime | None = None,
    ) -> OrganizationRow:
        row = OrganizationRow(
            slug=slug,
            name=name,
            created_at=created_at or datetime.now(UTC),
        )
        self._session.add(row)
        await self._session.flush()
        return row

    async def create_project(
        self,
        *,
        org_id: UUID,
        slug: str,
        name: str,
        created_at: datetime | None = None,
    ) -> ProjectRow:
        row = ProjectRow(
            org_id=org_id,
            slug=slug,
            name=name,
            created_at=created_at or datetime.now(UTC),
        )
        self._session.add(row)
        await self._session.flush()
        return row

    async def create_dataset(
        self,
        *,
        org_id: UUID,
        project_id: UUID,
        name: str,
        content_sha256: str,
        cases_payload: list[dict[str, Any]],
        created_at: datetime | None = None,
    ) -> EvalDatasetRow:
        row = EvalDatasetRow(
            org_id=org_id,
            project_id=project_id,
            name=name,
            content_sha256=content_sha256,
            cases_payload=cases_payload,
            created_at=created_at or datetime.now(UTC),
        )
        self._session.add(row)
        await self._session.flush()
        return row

    async def create_run(
        self,
        *,
        org_id: UUID,
        project_id: UUID,
        dataset_id: UUID,
        run_id: str,
        provider: str,
        manifest_sha256: str,
        repeats: int,
        seed: int,
        case_count: int,
        tokens_in: int,
        tokens_out: int,
        cached_tokens: int,
        cache_hit_ratio: Decimal,
        latency_p50_ms: Decimal,
        latency_p95_ms: Decimal,
        total_usd: Decimal,
        usd_per_task: Decimal,
        cost_per_success_usd: Decimal | None,
        case_outcomes: list[dict[str, Any]],
        metric_snapshots: Sequence[dict[str, Any]] = (),
        created_at: datetime | None = None,
    ) -> EvalRunRow:
        row = EvalRunRow(
            org_id=org_id,
            project_id=project_id,
            dataset_id=dataset_id,
            run_id=run_id,
            provider=provider,
            manifest_sha256=manifest_sha256,
            repeats=repeats,
            seed=seed,
            case_count=case_count,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cached_tokens=cached_tokens,
            cache_hit_ratio=cache_hit_ratio,
            latency_p50_ms=latency_p50_ms,
            latency_p95_ms=latency_p95_ms,
            total_usd=total_usd,
            usd_per_task=usd_per_task,
            cost_per_success_usd=cost_per_success_usd,
            case_outcomes=case_outcomes,
            created_at=created_at or datetime.now(UTC),
        )
        self._session.add(row)
        try:
            await self._session.flush()
            for snap in metric_snapshots:
                self._session.add(
                    MetricSnapshotRow(
                        eval_run_id=row.id,
                        metric_name=snap["metric_name"],
                        samples_decimal_str=snap["samples_decimal_str"],
                        mean_value=snap["mean_value"],
                        noise_floor=snap.get("noise_floor"),
                    )
                )
            await self._session.flush()
        except IntegrityError as exc:
            constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
            if constraint == "uq_eval_runs_org_run_id":
                raise DuplicateRunError(f"run_id '{run_id}' already exists for this org") from exc
            raise
        return row

    async def get_run_by_run_id(self, org_id: UUID, run_id: str) -> EvalRunRow | None:
        stmt = select(EvalRunRow).where(EvalRunRow.org_id == org_id, EvalRunRow.run_id == run_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_runs(
        self,
        org_id: UUID,
        *,
        limit: int = 20,
        cursor: str | None = None,
    ) -> tuple[list[EvalRunRow], str | None]:
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        stmt = select(EvalRunRow).where(EvalRunRow.org_id == org_id)
        if cursor is not None:
            cursor_ts, cursor_id = decode_cursor(cursor)
            stmt = stmt.where(
                or_(
                    EvalRunRow.created_at < cursor_ts,
                    and_(EvalRunRow.created_at == cursor_ts, EvalRunRow.id < cursor_id),
                )
            )
        stmt = stmt.order_by(desc(EvalRunRow.created_at), desc(EvalRunRow.id)).limit(limit + 1)
        result = await self._session.execute(stmt)
        rows = list(result.scalars().all())
        if len(rows) > limit:
            page = rows[:limit]
            last = page[-1]
            return page, encode_cursor(last.created_at, last.id)
        return rows, None

    async def list_datasets(
        self,
        org_id: UUID,
        *,
        limit: int = 20,
        cursor: str | None = None,
    ) -> tuple[list[EvalDatasetRow], str | None]:
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        stmt = select(EvalDatasetRow).where(EvalDatasetRow.org_id == org_id)
        if cursor is not None:
            cursor_ts, cursor_id = decode_cursor(cursor)
            stmt = stmt.where(
                or_(
                    EvalDatasetRow.created_at < cursor_ts,
                    and_(EvalDatasetRow.created_at == cursor_ts, EvalDatasetRow.id < cursor_id),
                )
            )
        stmt = stmt.order_by(desc(EvalDatasetRow.created_at), desc(EvalDatasetRow.id)).limit(
            limit + 1
        )
        result = await self._session.execute(stmt)
        rows = list(result.scalars().all())
        if len(rows) > limit:
            page = rows[:limit]
            last = page[-1]
            return page, encode_cursor(last.created_at, last.id)
        return rows, None
