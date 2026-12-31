# Tasks (TDD: RED -> GREEN -> REFACTOR): Phase 2 — API, Postgres & AppSec

> Each PR stays small (`<= 400-500` useful `src/` LOC), runs on `feat/*`, and requires green CI (including real Postgres 17) + HITL review before merging.

## PR 2.1 — PostgreSQL Schema, Alembic & Tenant Repositories (`feat/db-postgres-alembic`)
- [x] **2.1.1** Freeze approved `specs/phase2-*.md` and `specs/adr/0002-phase2-api-postgres-paas.md`.
- [x] **2.1.2** Add runtime deps (`sqlalchemy[asyncio]`, `psycopg[binary]`, `alembic`), dev dep (`pytest-asyncio`), `compose.yaml` (Postgres 17), `alembic.ini`, `migrations/env.py`, `import-linter` forbidden contract, and CI `postgres-integration` + append-only migration guard.
- [x] **2.1.3** `[RED]` Add offline schema/Alembic unit tests (`tests/unit/test_db_schema.py`) and real Postgres integration tests (`tests/integration/api/test_migrations.py`: `upgrade/downgrade/upgrade`, `CHECK (email = lower(email))`, `api_keys.role != 'owner'`, `UNIQUE(org_id, run_id)`, composite FK cross-tenant rejection, `cached_tokens <= tokens_in`, `TenantRepository`, cursor pagination).
- [x] **2.1.4** `[GREEN]` Implement `src/evalgate/infrastructure/db/{models,session,repositories,__init__}.py` and `migrations/versions/0001_initial_schema.py`.
- [x] **2.1.5** `[REFACTOR]` Run full local checks, open PR #7, verify all CI jobs (including real Postgres 17) pass green, stop for HITL review.

## PR 2.2 — Auth, Sessions, RBAC, API Keys & LGPD (`feat/api-auth-rbac`)
- [x] `[RED -> GREEN -> REFACTOR]` Implement `src/evalgate/api/{auth,deps,routes_auth,routes_orgs}.py` (`Argon2id` via `asyncio.to_thread`, SHA-256 session cookies `HttpOnly; SameSite=Strict; Secure` with `APP_ENV=local`-only non-`Secure` exception, re-validating `memberships(active_org_id, user_id)` every request, `eg_live_`/`eg_test_` API keys with prefix lookup + `hmac.compare_digest`, RBAC `owner`/`editor`/`viewer`, in-memory LRU+TTL rate limiter, `DELETE /v1/me` `409` with `SELECT ... FOR UPDATE`).
- [x] Add cross-tenant IDOR, privilege escalation, sole-owner race, and revocation tests (`tests/integration/api/test_auth_idor.py`).

## PR 2.3 — FastAPI App, Eval Routes & OpenAPI Contract Lock (`feat/api-evals-openapi`)
- [x] `[RED -> GREEN -> REFACTOR]` Implement `src/evalgate/api/{app,routes_evals}.py` (`lifespan`, `/health/live`, `/health/ready`, `/status` with `commit_sha`, RFC 9457 global handlers, `/docs` disabled outside `local`, explicit CORS, pre-body `BoundedSemaphore`, `POST /v1/datasets` rejecting custom regex `422`, `POST /v1/runs` running `execute_eval_run` in `asyncio.to_thread` with case/repeat caps, `GET /v1/runs` cursor pagination, `POST /v1/compare`).
- [x] Export & lock `contracts/openapi.json` (`git diff --exit-code` in CI) + add `tests/integration/api/test_evals_api.py`.

## PR 2.4 — Non-Root Docker, Fuzzing (`Hypothesis`/`Schemathesis`) & AppSec (`feat/docker-appsec-fuzz`)
- [x] Add multi-stage non-root `Dockerfile` (`UID 10001`, pinned base digest `@sha256:`, `HEALTHCHECK`, `--no-dev`) and `.dockerignore`.
- [x] Add `tests/integration/api/test_openapi_fuzz.py` (`Hypothesis` + authenticated `Schemathesis`, zero HTTP `500`).
- [x] Extend `ci.yml` with `bandit`, `pip-audit`, Docker build + `create_runtime_app()` smoke test + `trivy` pinned by `@sha256:` digest (blocking on `CRITICAL` with fix).
- [x] Add `SECURITY.md`, `docs/test-plan.md`, update `README.md` + `AGENTS.md` (Tier `T2 -> T3`).
