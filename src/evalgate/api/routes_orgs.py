"""Tenant-scoped project and revocable API key management routes."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from evalgate.api.auth import AuthContext, generate_api_key
from evalgate.api.deps import ApiProblem, get_db_session, require_roles
from evalgate.infrastructure.db.models import ApiKeyRow, ProjectRow
from evalgate.infrastructure.db.repositories import TenantRepository

router = APIRouter(prefix="/v1", tags=["orgs"])


class CreateProjectRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    slug: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9-]*$")
    name: str = Field(min_length=1, max_length=120)


class CreateApiKeyRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    role: Literal["editor", "viewer"]
    live: bool = False


class ProjectCreatedResponse(BaseModel):
    id: str
    org_id: str
    slug: str
    name: str
    created_at: str


class ProjectResponse(BaseModel):
    id: str
    slug: str
    name: str
    created_at: str


class ApiKeyCreatedResponse(BaseModel):
    id: str
    prefix: str
    role: str
    api_key: str
    created_at: str


class ApiKeyResponse(BaseModel):
    id: str
    prefix: str
    role: str
    revoked_at: str | None
    created_at: str


@router.post("/projects", status_code=201, response_model=ProjectCreatedResponse)
async def create_project(
    payload: CreateProjectRequest,
    auth: AuthContext = Depends(require_roles("owner", "editor")),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> dict[str, str]:
    repo = TenantRepository(session)
    try:
        proj = await repo.create_project(org_id=auth.org_id, slug=payload.slug, name=payload.name)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ApiProblem(
            status=409, title="Conflict", detail="Project slug already exists."
        ) from exc
    return {
        "id": str(proj.id),
        "org_id": str(proj.org_id),
        "slug": proj.slug,
        "name": proj.name,
        "created_at": proj.created_at.isoformat(),
    }


@router.get("/projects", response_model=list[ProjectResponse])
async def list_projects(
    auth: AuthContext = Depends(require_roles("owner", "editor", "viewer")),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> list[dict[str, str]]:
    rows = (
        (
            await session.execute(
                select(ProjectRow).where(ProjectRow.org_id == auth.org_id).order_by(ProjectRow.slug)
            )
        )
        .scalars()
        .all()
    )
    return [
        {"id": str(r.id), "slug": r.slug, "name": r.name, "created_at": r.created_at.isoformat()}
        for r in rows
    ]


@router.get("/projects/{project_id}", response_model=ProjectResponse)
async def get_project(
    project_id: UUID,
    auth: AuthContext = Depends(require_roles("owner", "editor", "viewer")),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> dict[str, str]:
    row = (
        await session.execute(
            select(ProjectRow).where(ProjectRow.id == project_id, ProjectRow.org_id == auth.org_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise ApiProblem(status=404, title="Not Found", detail="Project not found.")
    return {
        "id": str(row.id),
        "slug": row.slug,
        "name": row.name,
        "created_at": row.created_at.isoformat(),
    }


@router.post("/api-keys", status_code=201, response_model=ApiKeyCreatedResponse)
async def create_api_key(
    payload: CreateApiKeyRequest,
    response: Response,
    auth: AuthContext = Depends(require_roles("owner", session_only=True)),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> dict[str, str]:
    plaintext, prefix, key_hash = generate_api_key(live=payload.live)
    now = datetime.now(UTC)
    row = ApiKeyRow(
        org_id=auth.org_id,
        prefix=prefix,
        key_sha256=key_hash,
        role=payload.role,
        created_at=now,
    )
    session.add(row)
    await session.commit()
    response.headers["Cache-Control"] = "no-store"
    return {
        "id": str(row.id),
        "prefix": row.prefix,
        "role": row.role,
        "api_key": plaintext,
        "created_at": now.isoformat(),
    }


@router.get("/api-keys", response_model=list[ApiKeyResponse])
async def list_api_keys(
    response: Response,
    auth: AuthContext = Depends(require_roles("owner", session_only=True)),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> list[dict[str, str | None]]:
    rows = (
        (
            await session.execute(
                select(ApiKeyRow)
                .where(ApiKeyRow.org_id == auth.org_id)
                .order_by(ApiKeyRow.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    response.headers["Cache-Control"] = "no-store"
    return [
        {
            "id": str(r.id),
            "prefix": r.prefix,
            "role": r.role,
            "revoked_at": r.revoked_at.isoformat() if r.revoked_at else None,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.delete("/api-keys/{key_id}", status_code=204)
async def revoke_api_key(
    key_id: UUID,
    auth: AuthContext = Depends(require_roles("owner", session_only=True)),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> None:
    result = await session.execute(
        update(ApiKeyRow)
        .where(
            ApiKeyRow.id == key_id,
            ApiKeyRow.org_id == auth.org_id,
            ApiKeyRow.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(UTC))
        .returning(ApiKeyRow.id)
    )
    if result.scalar_one_or_none() is None:
        await session.rollback()
        raise ApiProblem(status=404, title="Not Found", detail="API key not found.")
    await session.commit()
