"""OTel-compatible trace ingestion route with strict redaction and idempotency."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from evalgate.api.auth import AuthContext
from evalgate.api.deps import ApiProblem, get_db_session, require_roles
from evalgate.infrastructure.db.models import EvalTraceRow, ProjectRow
from evalgate.infrastructure.redaction import canonical_json_sha256, redact_otel_spans

router = APIRouter(prefix="/v1", tags=["traces"])
MAX_SPANS_PER_REQUEST = 100


class IngestTracesRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    project_id: UUID
    spans: list[dict[str, Any]] = Field(min_length=1, max_length=MAX_SPANS_PER_REQUEST)


def _trace_payload(row: EvalTraceRow, *, replayed: bool) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "project_id": str(row.project_id),
        "idempotency_key": row.idempotency_key,
        "payload_sha256": row.payload_sha256,
        "span_count": row.span_count,
        "replayed": replayed,
        "created_at": row.created_at.isoformat(),
    }


@router.post("/traces", status_code=201)
async def ingest_traces(
    payload: IngestTracesRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(require_roles("owner", "editor")),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> dict[str, Any]:
    key = (idempotency_key or "").strip()
    if not key or len(key) > 128:
        raise ApiProblem(
            status=400,
            title="Bad Request",
            detail="Idempotency-Key header is required (1..128 chars).",
        )

    proj = (
        await session.execute(
            select(ProjectRow.id).where(
                ProjectRow.id == payload.project_id,
                ProjectRow.org_id == auth.org_id,
            )
        )
    ).scalar_one_or_none()
    if proj is None:
        raise ApiProblem(status=404, title="Not Found", detail="Project not found.")

    redacted = redact_otel_spans(payload.spans)
    payload_sha = canonical_json_sha256({"project_id": str(payload.project_id), "spans": redacted})

    existing = (
        await session.execute(
            select(EvalTraceRow).where(
                EvalTraceRow.org_id == auth.org_id,
                EvalTraceRow.idempotency_key == key,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.payload_sha256 != payload_sha:
            raise ApiProblem(
                status=409,
                title="Conflict",
                detail="Idempotency-Key already used with a different payload.",
            )
        response.status_code = 200
        return _trace_payload(existing, replayed=True)

    row = EvalTraceRow(
        org_id=auth.org_id,
        project_id=payload.project_id,
        idempotency_key=key,
        payload_sha256=payload_sha,
        redacted_spans_json=redacted,
        span_count=len(redacted),
        created_at=datetime.now(UTC),
    )
    session.add(row)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        winner = (
            await session.execute(
                select(EvalTraceRow).where(
                    EvalTraceRow.org_id == auth.org_id,
                    EvalTraceRow.idempotency_key == key,
                )
            )
        ).scalar_one()
        if winner.payload_sha256 != payload_sha:
            raise ApiProblem(
                status=409,
                title="Conflict",
                detail="Idempotency-Key already used with a different payload.",
            ) from None
        response.status_code = 200
        return _trace_payload(winner, replayed=True)

    return _trace_payload(row, replayed=False)
