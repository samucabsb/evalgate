"""Real PostgreSQL integration tests for datasets, runs, cursor pagination, and compare."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from evalgate.api import ApiSettings, create_app
from evalgate.infrastructure.db.session import create_session_factory

_MANIFEST_SHA = "a" * 64


def _build_client(db_engine: AsyncEngine) -> AsyncClient:
    app = create_app(
        session_factory=create_session_factory(db_engine),
        settings=ApiSettings(app_env="production", commit_sha="testsha"),
    )
    return AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="https://testserver",
    )


async def _register_and_project(
    client: AsyncClient,
    *,
    email: str,
    org_slug: str,
    project_slug: str,
) -> str:
    reg = await client.post(
        "/v1/auth/register",
        json={
            "email": email,
            "password": "test-password-1234",
            "org_slug": org_slug,
            "org_name": org_slug.upper(),
        },
    )
    assert reg.status_code == 201, reg.text
    assert reg.headers.get("cache-control") == "no-store"

    proj = await client.post(
        "/v1/projects",
        json={"slug": project_slug, "name": f"Project {project_slug}"},
    )
    assert proj.status_code == 201, proj.text
    return str(proj.json()["id"])


@pytest.mark.postgres
async def test_no_store_cache_headers_on_auth_and_api_key_routes(db_engine: AsyncEngine) -> None:
    async with _build_client(db_engine) as client:
        await _register_and_project(
            client,
            email="cache@example.com",
            org_slug="org-cache",
            project_slug="proj-cache",
        )
        assert (await client.get("/v1/me")).headers.get("cache-control") == "no-store"

        login = await client.post(
            "/v1/auth/login",
            json={"email": "cache@example.com", "password": "test-password-1234"},
        )
        assert login.status_code == 200
        assert login.headers.get("cache-control") == "no-store"

        bad_login = await client.post(
            "/v1/auth/login",
            json={"email": "nobody@example.com", "password": "test-password-1234"},
        )
        assert bad_login.status_code == 401

        created_key = await client.post("/v1/api-keys", json={"role": "viewer", "live": False})
        assert created_key.status_code == 201
        assert created_key.headers.get("cache-control") == "no-store"
        listed_keys = await client.get("/v1/api-keys")
        assert listed_keys.status_code == 200
        assert listed_keys.headers.get("cache-control") == "no-store"


@pytest.mark.postgres
async def test_datasets_runs_pagination_compare_and_cross_tenant_isolation(
    db_engine: AsyncEngine,
) -> None:
    async with _build_client(db_engine) as client_a, _build_client(db_engine) as client_b:
        proj_a = await _register_and_project(
            client_a,
            email="eval-a@example.com",
            org_slug="org-eval-a",
            project_slug="proj-a",
        )
        proj_b = await _register_and_project(
            client_b,
            email="eval-b@example.com",
            org_slug="org-eval-b",
            project_slug="proj-b",
        )

        # Reject custom regex in datasets (Q2a)
        bad_ds = await client_a.post(
            "/v1/datasets",
            json={
                "project_id": proj_a,
                "name": "bad-regex-ds",
                "cases": [
                    {
                        "case_id": "c1",
                        "query": "hi",
                        "required_patterns": ["(a+)+$"],
                    }
                ],
            },
        )
        assert bad_ds.status_code == 422

        # Cross-tenant project_id returns 404
        idor_ds = await client_b.post(
            "/v1/datasets",
            json={
                "project_id": proj_a,
                "name": "stolen",
                "cases": [{"case_id": "c1", "query": "hi"}],
            },
        )
        assert idor_ds.status_code == 404

        ds_a1 = await client_a.post(
            "/v1/datasets",
            json={
                "project_id": proj_a,
                "name": "golden-v1",
                "cases": [
                    {
                        "case_id": "c1",
                        "query": "What is EvalGate?",
                        "relevant_doc_ids": ["doc-1"],
                        "evidence_ids": ["ev-1"],
                    },
                    {
                        "case_id": "c2",
                        "query": "Why noise floor?",
                        "relevant_doc_ids": ["doc-2"],
                        "evidence_ids": ["ev-2"],
                    },
                ],
            },
        )
        assert ds_a1.status_code == 201, ds_a1.text
        ds_a1_id = ds_a1.json()["id"]
        assert len(ds_a1.json()["content_sha256"]) == 64

        ds_a2 = await client_a.post(
            "/v1/datasets",
            json={
                "project_id": proj_a,
                "name": "golden-v2",
                "cases": [{"case_id": "c1", "query": "Different dataset"}],
            },
        )
        assert ds_a2.status_code == 201
        ds_a2_id = ds_a2.json()["id"]

        # GET /v1/datasets cursor pagination and cross-tenant isolation
        ds_page1 = await client_a.get("/v1/datasets?limit=1")
        assert ds_page1.status_code == 200
        assert len(ds_page1.json()["items"]) == 1
        ds_cursor = ds_page1.json()["next_cursor"]
        assert ds_cursor is not None
        ds_page2 = await client_a.get(f"/v1/datasets?limit=1&cursor={ds_cursor}")
        assert ds_page2.status_code == 200
        assert len(ds_page2.json()["items"]) == 1
        assert ds_page1.json()["items"][0]["id"] != ds_page2.json()["items"][0]["id"]
        assert (await client_b.get("/v1/datasets")).json()["items"] == []
        assert (await client_a.get("/v1/datasets?cursor=invalid!!!")).status_code == 400

        # Tenant B cannot run against Tenant A dataset
        assert (
            await client_b.post(
                "/v1/runs",
                json={
                    "dataset_id": ds_a1_id,
                    "run_id": "idor-run",
                    "manifest_sha256": _MANIFEST_SHA,
                },
            )
        ).status_code == 404

        # Cap repeats > 5 with 422
        assert (
            await client_a.post(
                "/v1/runs",
                json={
                    "dataset_id": ds_a1_id,
                    "run_id": "too-many",
                    "manifest_sha256": _MANIFEST_SHA,
                    "repeats": 6,
                },
            )
        ).status_code == 422

        # Execute baseline & candidate runs
        base = await client_a.post(
            "/v1/runs",
            json={
                "dataset_id": ds_a1_id,
                "run_id": "baseline-001",
                "manifest_sha256": _MANIFEST_SHA,
                "repeats": 2,
                "seed": 42,
            },
        )
        assert base.status_code == 201, base.text
        base_body = base.json()
        assert base_body["case_count"] == 2
        assert base_body["repeats"] == 2
        assert base_body["usd_per_task"].count(".") == 1
        assert len(base_body["usd_per_task"].split(".")[1]) == 6

        # Duplicate (org_id, run_id) -> 409 Conflict
        dup = await client_a.post(
            "/v1/runs",
            json={
                "dataset_id": ds_a1_id,
                "run_id": "baseline-001",
                "manifest_sha256": _MANIFEST_SHA,
            },
        )
        assert dup.status_code == 409

        cand = await client_a.post(
            "/v1/runs",
            json={
                "dataset_id": ds_a1_id,
                "run_id": "candidate-001",
                "manifest_sha256": _MANIFEST_SHA,
                "repeats": 2,
                "seed": 42,
            },
        )
        assert cand.status_code == 201

        other_ds_run = await client_a.post(
            "/v1/runs",
            json={
                "dataset_id": ds_a2_id,
                "run_id": "mismatch-001",
                "manifest_sha256": _MANIFEST_SHA,
                "repeats": 2,
                "seed": 42,
            },
        )
        assert other_ds_run.status_code == 201

        # Cursor pagination returns 2 then 1 with no overlap
        page1 = await client_a.get("/v1/runs?limit=2")
        assert page1.status_code == 200
        ids1 = [item["run_id"] for item in page1.json()["items"]]
        cursor = page1.json()["next_cursor"]
        assert len(ids1) == 2
        assert cursor is not None

        page2 = await client_a.get(f"/v1/runs?limit=2&cursor={cursor}")
        assert page2.status_code == 200
        ids2 = [item["run_id"] for item in page2.json()["items"]]
        assert len(ids2) == 1
        assert set(ids1).isdisjoint(set(ids2))

        # Malformed cursor -> 400 RFC 9457
        bad_cursor = await client_a.get("/v1/runs?cursor=not-a-valid-cursor!!!")
        assert bad_cursor.status_code == 400
        assert bad_cursor.headers["content-type"].startswith("application/problem+json")

        # Compare identical runs -> PASS
        cmp_pass = await client_a.post(
            "/v1/compare",
            json={
                "baseline_run_id": "baseline-001",
                "candidate_run_id": "candidate-001",
                "thresholds": {"generation_pass_rate": "0.9"},
                "lower_is_better": ["latency_p95_ms"],
            },
        )
        assert cmp_pass.status_code == 200, cmp_pass.text
        assert cmp_pass.json()["status"] == "PASS"
        assert cmp_pass.json()["exit_code"] == 0

        # Compare mismatched dataset -> BLOCK by default, WARN with override
        cmp_block = await client_a.post(
            "/v1/compare",
            json={
                "baseline_run_id": "baseline-001",
                "candidate_run_id": "mismatch-001",
            },
        )
        assert cmp_block.status_code == 200
        assert cmp_block.json()["status"] == "BLOCK"
        assert cmp_block.json()["dataset_mismatch"] is True

        cmp_warn = await client_a.post(
            "/v1/compare",
            json={
                "baseline_run_id": "baseline-001",
                "candidate_run_id": "mismatch-001",
                "allow_dataset_mismatch": True,
            },
        )
        assert cmp_warn.status_code == 200
        assert cmp_warn.json()["status"] == "WARN"
        assert cmp_warn.json()["dataset_mismatch"] is True

        # Cross-tenant compare returns 404
        assert proj_b
        assert (
            await client_b.post(
                "/v1/compare",
                json={
                    "baseline_run_id": "baseline-001",
                    "candidate_run_id": "candidate-001",
                },
            )
        ).status_code == 404
