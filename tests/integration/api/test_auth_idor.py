"""Real PostgreSQL integration tests for auth, sessions, RBAC, API keys, IDOR, and LGPD."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from evalgate.api import create_app
from evalgate.api.auth import hash_password
from evalgate.api.deps import ApiSettings
from evalgate.infrastructure.db.models import MembershipRow, UserRow
from evalgate.infrastructure.db.session import create_session_factory


def _build_client(db_engine: AsyncEngine, *, app_env: str = "production") -> AsyncClient:
    app = create_app(
        session_factory=create_session_factory(db_engine),
        settings=ApiSettings(app_env=app_env),
    )
    return AsyncClient(transport=ASGITransport(app=app), base_url="https://testserver")


async def _register(
    client: AsyncClient,
    *,
    email: str,
    org_slug: str,
    org_name: str,
    password: str = "test-password-1234",
) -> tuple[dict[str, str], str]:
    resp = await client.post(
        "/v1/auth/register",
        json={
            "email": email,
            "password": password,
            "org_slug": org_slug,
            "org_name": org_name,
        },
    )
    assert resp.status_code == 201, resp.text
    set_cookie = resp.headers["set-cookie"]
    return resp.json(), set_cookie


@pytest.mark.postgres
async def test_auth_lifecycle_cookie_security_and_membership_revalidation(
    db_engine: AsyncEngine,
    db_session: AsyncSession,
) -> None:
    async with _build_client(db_engine, app_env="production") as prod_client:
        reg, cookie_hdr = await _register(
            prod_client,
            email="Alice@Example.com",
            org_slug="org-alice",
            org_name="Org Alice",
        )
        assert reg["email"] == "alice@example.com"
        lower_cookie = cookie_hdr.lower()
        assert "httponly" in lower_cookie
        assert "samesite=strict" in lower_cookie
        assert "secure" in lower_cookie

        me_ok = await prod_client.get("/v1/me")
        assert me_ok.status_code == 200
        assert me_ok.json()["role"] == "owner"

        # Logout revokes session immediately
        out = await prod_client.post("/v1/auth/logout")
        assert out.status_code == 204
        me_after = await prod_client.get("/v1/me")
        assert me_after.status_code == 401
        assert me_after.headers["content-type"].startswith("application/problem+json")

        # Login restores session
        login = await prod_client.post(
            "/v1/auth/login",
            json={"email": "alice@example.com", "password": "test-password-1234"},
        )
        assert login.status_code == 200
        assert (await prod_client.get("/v1/me")).status_code == 200

        # Deleting membership must invalidate active session on NEXT request
        await db_session.execute(delete(MembershipRow))
        await db_session.commit()
        me_revoked = await prod_client.get("/v1/me")
        assert me_revoked.status_code == 401

    # APP_ENV=local omits Secure flag
    async with _build_client(db_engine, app_env="local") as local_client:
        _, local_cookie = await _register(
            local_client,
            email="local@example.com",
            org_slug="org-local",
            org_name="Org Local",
        )
        assert "secure" not in local_cookie.lower()


@pytest.mark.postgres
async def test_api_keys_rbac_revocation_and_cross_tenant_idor(db_engine: AsyncEngine) -> None:
    async with _build_client(db_engine) as client_a, _build_client(db_engine) as client_b:
        await _register(client_a, email="owner-a@example.com", org_slug="org-a", org_name="Org A")
        await _register(client_b, email="owner-b@example.com", org_slug="org-b", org_name="Org B")

        # Reject client-supplied org_id (extra="forbid")
        extra_org = await client_a.post(
            "/v1/projects",
            json={"slug": "p1", "name": "P1", "org_id": "00000000-0000-0000-0000-000000000000"},
        )
        assert extra_org.status_code == 422

        proj_a = await client_a.post("/v1/projects", json={"slug": "proj-a", "name": "Project A"})
        assert proj_a.status_code == 201
        proj_a_id = proj_a.json()["id"]

        # owner cannot be assigned to API key
        bad_role = await client_a.post("/v1/api-keys", json={"role": "owner", "live": False})
        assert bad_role.status_code == 422

        viewer_resp = await client_a.post("/v1/api-keys", json={"role": "viewer", "live": False})
        assert viewer_resp.status_code == 201
        viewer_key = viewer_resp.json()["api_key"]
        viewer_key_id = viewer_resp.json()["id"]
        assert viewer_key.startswith("eg_test_")

        editor_resp = await client_a.post("/v1/api-keys", json={"role": "editor", "live": True})
        assert editor_resp.status_code == 201
        editor_key = editor_resp.json()["api_key"]
        assert editor_key.startswith("eg_live_")

        # Listing API keys never exposes plaintext or hash
        listed = await client_a.get("/v1/api-keys")
        assert listed.status_code == 200
        body_text = listed.text
        assert viewer_key not in body_text
        assert editor_key not in body_text
        assert "key_sha256" not in body_text

        # Test viewer & editor RBAC via API key (no cookie client)
        async with _build_client(db_engine) as key_client:
            v_hdr = {"Authorization": f"Bearer {viewer_key}"}
            e_hdr = {"Authorization": f"Bearer {editor_key}"}

            assert (await key_client.get("/v1/projects", headers=v_hdr)).status_code == 200
            assert (
                await key_client.post(
                    "/v1/projects", json={"slug": "pv", "name": "PV"}, headers=v_hdr
                )
            ).status_code == 403

            assert (
                await key_client.post(
                    "/v1/projects", json={"slug": "pe", "name": "PE"}, headers=e_hdr
                )
            ).status_code == 201
            assert (
                await key_client.post("/v1/api-keys", json={"role": "viewer"}, headers=e_hdr)
            ).status_code == 403
            assert (await key_client.get("/v1/me", headers=e_hdr)).status_code == 403

            # Cross-tenant IDOR returns 404 without leaking existence
            assert (await client_b.get(f"/v1/projects/{proj_a_id}")).status_code == 404
            assert (await client_b.delete(f"/v1/api-keys/{viewer_key_id}")).status_code == 404

            # Instant revocation by Tenant A owner
            assert (await client_a.delete(f"/v1/api-keys/{viewer_key_id}")).status_code == 204
            assert (await key_client.get("/v1/projects", headers=v_hdr)).status_code == 401


@pytest.mark.postgres
async def test_lgpd_delete_me_blocks_sole_owner_and_allows_with_co_owner(
    db_engine: AsyncEngine,
    db_session: AsyncSession,
) -> None:
    async with _build_client(db_engine) as client:
        reg, _ = await _register(
            client,
            email="sole@example.com",
            org_slug="org-sole",
            org_name="Org Sole",
        )
        # Sole owner -> 409 Conflict
        blocked = await client.delete("/v1/me")
        assert blocked.status_code == 409
        assert blocked.headers["content-type"].startswith("application/problem+json")

        # Add a second owner directly to the org
        co_owner = UserRow(
            email="coowner@example.com",
            password_hash=await hash_password("test-password-1234"),
            created_at=datetime.fromisoformat(reg["created_at"]),
        )
        db_session.add(co_owner)
        await db_session.flush()
        db_session.add(
            MembershipRow(
                org_id=UUID(reg["org_id"]),
                user_id=co_owner.id,
                role="owner",
            )
        )
        await db_session.commit()

        # Now DELETE /v1/me succeeds and revokes session
        deleted = await client.delete("/v1/me")
        assert deleted.status_code == 204
        assert (await client.get("/v1/me")).status_code == 401
