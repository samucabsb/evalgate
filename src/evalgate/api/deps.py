"""FastAPI dependencies, RFC 9457 error helpers, and fail-closed tenant auth."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Coroutine
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from evalgate.api.auth import AuthContext, sha256_hex, verify_hash
from evalgate.infrastructure.db.models import ApiKeyRow, MembershipRow, SessionRow
from evalgate.infrastructure.redis_limiter import (
    DistributedRateLimiter,
    RateLimiterUnavailableError,
)

SESSION_COOKIE_NAME = "eg_session"


@dataclass(frozen=True, slots=True)
class ApiSettings:
    """Runtime API settings with fail-closed cookie security outside APP_ENV=local."""

    app_env: str = "production"
    session_ttl_hours: int = 24
    commit_sha: str = "dev"
    cors_origins: tuple[str, ...] = ()
    max_concurrent_writes: int = 16
    max_body_bytes: int = 2 * 1024 * 1024
    github_webhook_secret: str = ""
    allow_external_provider: bool = False
    metrics_token: str = ""
    otlp_endpoint: str = ""
    trusted_proxy_hops: int = 0

    def __post_init__(self) -> None:
        for origin in self.cors_origins:
            stripped = origin.strip()
            if not stripped:
                raise ValueError("cors_origins must not contain blank entries")
            if stripped == "*":
                raise ValueError("wildcard '*' is forbidden in cors_origins")
        if self.trusted_proxy_hops < 0:
            raise ValueError("trusted_proxy_hops must be >= 0")

    @property
    def cookie_secure(self) -> bool:
        return self.app_env != "local"


class ApiProblem(Exception):
    """Structured RFC 9457 error converted into application/problem+json."""

    def __init__(
        self,
        *,
        status: int,
        title: str,
        detail: str,
        problem_type: str = "about:blank",
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status = status
        self.title = title
        self.detail = detail
        self.problem_type = problem_type
        self.headers = headers


def problem_response(
    *,
    status: int,
    title: str,
    detail: str,
    instance: str,
    problem_type: str = "about:blank",
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Build an RFC 9457 application/problem+json response."""
    return JSONResponse(
        status_code=status,
        media_type="application/problem+json",
        headers=headers,
        content={
            "type": problem_type,
            "title": title,
            "status": status,
            "detail": detail,
            "instance": instance,
        },
    )


def get_settings(request: Request) -> ApiSettings:
    settings: ApiSettings = request.app.state.settings
    return settings


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    factory = request.app.state.session_factory
    async with factory() as session:
        yield session


def extract_client_ip(request: Request, trusted_proxy_hops: int = 0) -> str:
    """Resolve client IP safely using right-to-left X-Forwarded-For indexing."""
    direct = request.client.host if request.client else "unknown"
    if trusted_proxy_hops <= 0:
        return direct
    raw_xff = request.headers.get("x-forwarded-for", "")
    hops = [part.strip() for part in raw_xff.split(",") if part.strip()]
    if len(hops) >= trusted_proxy_hops:
        return hops[-trusted_proxy_hops]
    return direct


async def enforce_rate_limit(request: Request, scope: str) -> None:
    limiter: DistributedRateLimiter = request.app.state.rate_limiter
    settings: ApiSettings = request.app.state.settings
    client_host = extract_client_ip(request, settings.trusted_proxy_hops)
    try:
        retry_after = await limiter.check(scope, client_host)
    except RateLimiterUnavailableError as exc:
        raise ApiProblem(
            status=503,
            title="Service Unavailable",
            detail="Rate limiter unavailable. Retry shortly.",
            headers={"Retry-After": "5"},
        ) from exc
    if retry_after is not None:
        raise ApiProblem(
            status=429,
            title="Too Many Requests",
            detail="Rate limit exceeded. Retry later.",
            headers={"Retry-After": str(retry_after)},
        )


def _extract_api_key_prefix(token: str) -> str | None:
    parts = token.split("_", maxsplit=3)
    if len(parts) != 4 or parts[0] != "eg" or parts[1] not in ("live", "test"):
        return None
    return f"{parts[0]}_{parts[1]}_{parts[2]}"


async def _authenticate_api_key(token: str, session: AsyncSession) -> AuthContext:
    prefix = _extract_api_key_prefix(token)
    if prefix is None:
        raise ApiProblem(status=401, title="Unauthorized", detail="Invalid credentials.")
    stmt = select(ApiKeyRow).where(ApiKeyRow.prefix == prefix, ApiKeyRow.revoked_at.is_(None))
    key_row = (await session.execute(stmt)).scalar_one_or_none()
    if key_row is None or not verify_hash(token, key_row.key_sha256):
        raise ApiProblem(status=401, title="Unauthorized", detail="Invalid credentials.")
    return AuthContext(
        org_id=key_row.org_id,
        role=key_row.role,
        user_id=None,
        session_id=None,
        api_key_id=key_row.id,
    )


async def get_auth_context(
    request: Request,
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> AuthContext:
    """Resolve AuthContext via API key (prefix + HMAC) or session (+ membership revalidation)."""
    auth_header = request.headers.get("authorization", "")
    if auth_header:
        if not auth_header.lower().startswith("bearer "):
            raise ApiProblem(
                status=401,
                title="Unauthorized",
                detail="Unsupported authorization scheme.",
            )
        return await _authenticate_api_key(auth_header[7:].strip(), session)

    raw_token = request.cookies.get(SESSION_COOKIE_NAME)
    if not raw_token:
        raise ApiProblem(status=401, title="Unauthorized", detail="Authentication required.")

    now = datetime.now(UTC)
    stmt = select(SessionRow).where(
        SessionRow.token_sha256 == sha256_hex(raw_token),
        SessionRow.revoked_at.is_(None),
        SessionRow.expires_at > now,
    )
    sess_row = (await session.execute(stmt)).scalar_one_or_none()
    if sess_row is None or not verify_hash(raw_token, sess_row.token_sha256):
        raise ApiProblem(status=401, title="Unauthorized", detail="Invalid or expired session.")

    mem_stmt = select(MembershipRow).where(
        MembershipRow.org_id == sess_row.active_org_id,
        MembershipRow.user_id == sess_row.user_id,
    )
    membership = (await session.execute(mem_stmt)).scalar_one_or_none()
    if membership is None:
        raise ApiProblem(
            status=401, title="Unauthorized", detail="Organization membership revoked."
        )

    return AuthContext(
        org_id=sess_row.active_org_id,
        role=membership.role,
        user_id=sess_row.user_id,
        session_id=sess_row.id,
        api_key_id=None,
    )


def require_roles(
    *allowed_roles: str,
    session_only: bool = False,
) -> Callable[[AuthContext], Coroutine[Any, Any, AuthContext]]:
    """Dependency enforcing role membership and optional session-only access."""

    async def _check(
        auth: AuthContext = Depends(get_auth_context),  # noqa: B008
    ) -> AuthContext:
        if session_only and auth.user_id is None:
            raise ApiProblem(
                status=403, title="Forbidden", detail="Session authentication required."
            )
        if allowed_roles and auth.role not in allowed_roles:
            raise ApiProblem(status=403, title="Forbidden", detail="Insufficient permissions.")
        return auth

    return _check
