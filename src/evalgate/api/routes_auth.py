"""Authentication, session lifecycle, and LGPD account deletion routes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from evalgate.api.auth import (
    AuthContext,
    generate_session_token,
    get_dummy_password_hash,
    hash_password,
    needs_rehash,
    verify_password,
)
from evalgate.api.deps import (
    SESSION_COOKIE_NAME,
    ApiProblem,
    ApiSettings,
    enforce_rate_limit,
    get_db_session,
    get_settings,
    require_roles,
)
from evalgate.infrastructure.db.models import (
    MembershipRow,
    OrganizationRow,
    SessionRow,
    UserRow,
)

router = APIRouter(prefix="/v1", tags=["auth"])


class RegisterRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=12, max_length=128)
    org_slug: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9-]*$")
    org_name: str = Field(min_length=1, max_length=120)


class LoginRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class RegisterResponse(BaseModel):
    user_id: str
    org_id: str
    email: str
    role: str
    created_at: str


class LoginResponse(BaseModel):
    user_id: str
    org_id: str
    role: str


class MeResponse(BaseModel):
    user_id: str
    org_id: str
    email: str
    role: str


def _set_session_cookie(response: Response, token: str, settings: ApiSettings) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="strict",
        secure=settings.cookie_secure,
        max_age=settings.session_ttl_hours * 3600,
        path="/",
    )


@router.post("/auth/register", status_code=201, response_model=RegisterResponse)
async def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    settings: ApiSettings = Depends(get_settings),  # noqa: B008
) -> dict[str, str]:
    await enforce_rate_limit(request, "register")
    email = payload.email.strip().lower()
    now = datetime.now(UTC)
    pw_hash = await hash_password(payload.password)
    token, token_hash = generate_session_token()

    user = UserRow(email=email, password_hash=pw_hash, created_at=now)
    org = OrganizationRow(slug=payload.org_slug, name=payload.org_name, created_at=now)
    session.add_all([user, org])
    try:
        await session.flush()
        session.add(MembershipRow(org_id=org.id, user_id=user.id, role="owner"))
        session.add(
            SessionRow(
                user_id=user.id,
                active_org_id=org.id,
                token_sha256=token_hash,
                expires_at=now + timedelta(hours=settings.session_ttl_hours),
            )
        )
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ApiProblem(
            status=409,
            title="Conflict",
            detail="Email or organization slug already exists.",
        ) from exc

    _set_session_cookie(response, token, settings)
    response.headers["Cache-Control"] = "no-store"
    return {
        "user_id": str(user.id),
        "org_id": str(org.id),
        "email": user.email,
        "role": "owner",
        "created_at": now.isoformat(),
    }


@router.post("/auth/login", response_model=LoginResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    settings: ApiSettings = Depends(get_settings),  # noqa: B008
) -> dict[str, str]:
    await enforce_rate_limit(request, "login")
    email = payload.email.strip().lower()
    user = (
        await session.execute(select(UserRow).where(UserRow.email == email))
    ).scalar_one_or_none()
    if user is None:
        await verify_password(await get_dummy_password_hash(), payload.password)
        raise ApiProblem(status=401, title="Unauthorized", detail="Invalid email or password.")
    if not await verify_password(user.password_hash, payload.password):
        raise ApiProblem(status=401, title="Unauthorized", detail="Invalid email or password.")

    mem = (
        (
            await session.execute(
                select(MembershipRow)
                .where(MembershipRow.user_id == user.id)
                .order_by(MembershipRow.org_id)
            )
        )
        .scalars()
        .first()
    )
    if mem is None:
        raise ApiProblem(status=401, title="Unauthorized", detail="No active organization.")

    if needs_rehash(user.password_hash):
        user.password_hash = await hash_password(payload.password)

    now = datetime.now(UTC)
    token, token_hash = generate_session_token()
    session.add(
        SessionRow(
            user_id=user.id,
            active_org_id=mem.org_id,
            token_sha256=token_hash,
            expires_at=now + timedelta(hours=settings.session_ttl_hours),
        )
    )
    await session.commit()
    _set_session_cookie(response, token, settings)
    response.headers["Cache-Control"] = "no-store"
    return {"user_id": str(user.id), "org_id": str(mem.org_id), "role": mem.role}


@router.post("/auth/logout", status_code=204)
async def logout(
    response: Response,
    auth: AuthContext = Depends(require_roles(session_only=True)),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    settings: ApiSettings = Depends(get_settings),  # noqa: B008
) -> None:
    await session.execute(
        update(SessionRow)
        .where(SessionRow.id == auth.session_id)
        .values(revoked_at=datetime.now(UTC))
    )
    await session.commit()
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        httponly=True,
        samesite="strict",
        secure=settings.cookie_secure,
        path="/",
    )


@router.get("/me", response_model=MeResponse)
async def get_me(
    response: Response,
    auth: AuthContext = Depends(require_roles(session_only=True)),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> dict[str, str]:
    user = (
        await session.execute(select(UserRow).where(UserRow.id == auth.user_id))
    ).scalar_one_or_none()
    if user is None:
        raise ApiProblem(status=401, title="Unauthorized", detail="User not found.")
    response.headers["Cache-Control"] = "no-store"
    return {
        "user_id": str(user.id),
        "org_id": str(auth.org_id),
        "email": user.email,
        "role": auth.role,
    }


@router.delete("/me", status_code=204)
async def delete_me(
    response: Response,
    auth: AuthContext = Depends(require_roles(session_only=True)),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    settings: ApiSettings = Depends(get_settings),  # noqa: B008
) -> None:
    """LGPD erasure: block sole owner (409) using FOR UPDATE lock on org owners."""
    owner_orgs = list(
        (
            await session.execute(
                select(MembershipRow.org_id)
                .where(MembershipRow.user_id == auth.user_id, MembershipRow.role == "owner")
                .order_by(MembershipRow.org_id)
            )
        )
        .scalars()
        .all()
    )
    for org_id in owner_orgs:
        locked_owners = list(
            (
                await session.execute(
                    select(MembershipRow.user_id)
                    .where(MembershipRow.org_id == org_id, MembershipRow.role == "owner")
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        if len(locked_owners) <= 1:
            await session.rollback()
            raise ApiProblem(
                status=409,
                title="Conflict",
                detail="Cannot delete the sole owner of an organization.",
            )

    await session.execute(delete(SessionRow).where(SessionRow.user_id == auth.user_id))
    await session.execute(delete(MembershipRow).where(MembershipRow.user_id == auth.user_id))
    await session.execute(delete(UserRow).where(UserRow.id == auth.user_id))
    await session.commit()
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        httponly=True,
        samesite="strict",
        secure=settings.cookie_secure,
        path="/",
    )
