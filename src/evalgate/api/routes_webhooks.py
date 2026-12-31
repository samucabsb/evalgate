"""GitHub PR webhook endpoint registration and HMAC-verified idempotent ingestion."""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from evalgate.api.auth import AuthContext
from evalgate.api.deps import ApiProblem, ApiSettings, get_db_session, get_settings, require_roles
from evalgate.infrastructure.db.models import (
    ProjectRow,
    WebhookDeliveryRow,
    WebhookEndpointRow,
)
from evalgate.infrastructure.github_reporter import verify_github_signature
from evalgate.infrastructure.outbox import OutboxRepository

router = APIRouter(prefix="/v1/webhooks", tags=["webhooks"])
_REPO_RE = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_SECRET_ENV_KEY_RE = re.compile(r"EVALGATE_WH_SECRET_[A-Z0-9_]{1,40}")


class CreateWebhookEndpointRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    project_id: UUID
    repo_full_name: str = Field(min_length=3, max_length=200)
    secret_env_key: str | None = Field(default=None, min_length=20, max_length=59)


@router.post("/endpoints", status_code=201)
async def create_webhook_endpoint(
    payload: CreateWebhookEndpointRequest,
    auth: AuthContext = Depends(require_roles("owner")),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> dict[str, Any]:
    if not _REPO_RE.fullmatch(payload.repo_full_name):
        raise ApiProblem(status=422, title="Validation Error", detail="Invalid repo_full_name.")
    if payload.secret_env_key is not None and not _SECRET_ENV_KEY_RE.fullmatch(
        payload.secret_env_key
    ):
        raise ApiProblem(
            status=422,
            title="Validation Error",
            detail="secret_env_key must match ^EVALGATE_WH_SECRET_[A-Z0-9_]{1,40}$.",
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

    row = WebhookEndpointRow(
        org_id=auth.org_id,
        project_id=payload.project_id,
        repo_full_name=payload.repo_full_name,
        secret_env_key=payload.secret_env_key,
        active=True,
        created_at=datetime.now(UTC),
    )
    session.add(row)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ApiProblem(
            status=409,
            title="Conflict",
            detail="Webhook endpoint already registered for this repository.",
        ) from exc
    return {
        "id": str(row.id),
        "project_id": str(row.project_id),
        "repo_full_name": row.repo_full_name,
        "secret_env_key": row.secret_env_key,
        "active": row.active,
        "created_at": row.created_at.isoformat(),
    }


@router.post("/github", status_code=202)
async def receive_github_webhook(
    request: Request,
    response: Response,
    x_github_event: str | None = Header(default=None, alias="X-GitHub-Event"),
    x_github_delivery: str | None = Header(default=None, alias="X-GitHub-Delivery"),
    x_hub_signature_256: str | None = Header(default=None, alias="X-Hub-Signature-256"),
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    settings: ApiSettings = Depends(get_settings),  # noqa: B008
) -> dict[str, Any]:
    raw_body = await request.body()
    payload: Any = None
    repo_full_name: str | None = None
    endpoint: WebhookEndpointRow | None = None
    try:
        payload = json.loads(raw_body.decode("utf-8"))
        if isinstance(payload, dict):
            repo_info = payload.get("repository")
            raw_name = repo_info.get("full_name") if isinstance(repo_info, dict) else None
            if isinstance(raw_name, str) and raw_name:
                repo_full_name = raw_name
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = None

    if repo_full_name is not None:
        endpoint = (
            await session.execute(
                select(WebhookEndpointRow).where(
                    WebhookEndpointRow.repo_full_name == repo_full_name,
                    WebhookEndpointRow.active.is_(True),
                )
            )
        ).scalar_one_or_none()

    # Fallback to GITHUB_WEBHOOK_SECRET strictly when secret_env_key IS NULL.
    # If secret_env_key is configured but unset/empty, fail closed (401).
    secret = (
        os.getenv(endpoint.secret_env_key, "")
        if endpoint is not None and endpoint.secret_env_key is not None
        else settings.github_webhook_secret
    )
    if not verify_github_signature(raw_body, x_hub_signature_256, secret):
        raise ApiProblem(status=401, title="Unauthorized", detail="Invalid webhook signature.")

    delivery_id = (x_github_delivery or "").strip()
    event_type = (x_github_event or "").strip()
    if not delivery_id or not event_type:
        raise ApiProblem(
            status=400,
            title="Bad Request",
            detail="X-GitHub-Delivery and X-GitHub-Event headers are required.",
        )

    if not isinstance(payload, dict):
        raise ApiProblem(status=400, title="Bad Request", detail="Invalid JSON payload.")

    if repo_full_name is None:
        raise ApiProblem(status=400, title="Bad Request", detail="Missing repository.full_name.")

    if endpoint is None:
        raise ApiProblem(status=404, title="Not Found", detail="Repository not registered.")

    existing = (
        await session.execute(
            select(WebhookDeliveryRow).where(
                WebhookDeliveryRow.org_id == endpoint.org_id,
                WebhookDeliveryRow.delivery_id == delivery_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        response.status_code = 200
        return {"status": existing.status, "delivery_id": delivery_id, "duplicate": True}

    pr_info = payload.get("pull_request")
    pr_number: int | None = None
    is_fork = False
    status = "ignored_event"
    head_sha = ""
    if event_type == "pull_request" and isinstance(pr_info, dict):
        num = pr_info.get("number")
        pr_number = num if isinstance(num, int) and not isinstance(num, bool) else None
        raw_head = pr_info.get("head")
        raw_base = pr_info.get("base")
        head_info: dict[str, Any] = raw_head if isinstance(raw_head, dict) else {}
        base_info: dict[str, Any] = raw_base if isinstance(raw_base, dict) else {}
        raw_head_repo = head_info.get("repo")
        raw_base_repo = base_info.get("repo")
        head_repo = raw_head_repo.get("full_name") if isinstance(raw_head_repo, dict) else None
        base_repo = raw_base_repo.get("full_name") if isinstance(raw_base_repo, dict) else None
        head_sha = str(head_info.get("sha", ""))[:40]
        is_fork = (not head_repo) or (not base_repo) or (head_repo != base_repo)
        if is_fork:
            status = "ignored_fork"
        elif payload.get("action") in {"opened", "synchronize", "reopened"} and pr_number:
            status = "accepted"

    now = datetime.now(UTC)
    delivery = WebhookDeliveryRow(
        org_id=endpoint.org_id,
        delivery_id=delivery_id,
        event_type=event_type,
        repo_full_name=repo_full_name,
        pr_number=pr_number,
        status=status,
        is_fork=is_fork,
        created_at=now,
    )
    session.add(delivery)
    try:
        await session.flush()
        if status == "accepted" and pr_number is not None:
            await OutboxRepository(session).enqueue_job(
                org_id=endpoint.org_id,
                job_type="github_pr_comment",
                payload_json={
                    "repo_full_name": repo_full_name,
                    "pr_number": pr_number,
                    "head_sha": head_sha,
                    "delivery_id": delivery_id,
                },
                now=now,
            )
        await session.commit()
    except IntegrityError:
        await session.rollback()
        response.status_code = 200
        return {"status": "duplicate", "delivery_id": delivery_id, "duplicate": True}

    if status != "accepted":
        response.status_code = 200
    return {"status": status, "delivery_id": delivery_id, "is_fork": is_fork, "duplicate": False}
