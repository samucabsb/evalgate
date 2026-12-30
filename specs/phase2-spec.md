# Spec: Phase 2 — Multi-Tenant API, Persistence & Security

- **Status:** `Approved` (`[Approved]`) — `Q1`–`Q6` and architectural reinforcements frozen
- **Tier:** `T2 -> T3`

## Frozen Decisions (`Q1`–`Q6`, `[Approved]`)
- **Q1 (PaaS):** Google Cloud Run (`southamerica-east1`) — avoids BR->`iad` RTT (`gru` removed on Fly.io), enables keyless OIDC deploys, and diversifies portfolio stack.
- **Q2 (External regex / `google-re2`):** Reject custom regex patterns (`422`) on `POST /v1/datasets` during Phase 2; allow `expected_schema`, literal citations, and safe presets. Adopt `google-re2` in a dedicated Linux/Docker PR later.
- **Q3 (Dependencies):** Approved incremental additions: `fastapi`, `uvicorn`, `pydantic`, `sqlalchemy[asyncio]`, `psycopg[binary]`, `alembic`, `argon2-cffi` (runtime); `httpx`, `hypothesis`, `schemathesis`, `bandit`, `pip-audit`, `pytest-asyncio` (dev). No `python-multipart`.
- **Q4 (API keys & `run_id`):** Org-scoped API keys restricted to `editor`/`viewer` (never `owner`) + `UNIQUE(org_id, run_id)`.
- **Q5 (`DELETE /v1/me`):** Return `409 Conflict` for sole `owner` of any organization, using `SELECT ... FOR UPDATE` on org owner memberships to prevent race conditions.
- **Q6 (Rate limiting):** Single-replica in-memory LRU+TTL limiter until distributed Redis enters in Phase 3.

## Functional Requirements & Acceptance Criteria

### RF-201 — Health, Status & RFC 9457 Errors
- **Given** the FastAPI service running with `APP_ENV != "local"`
- **When** a client requests `/docs`, `/redoc`, `/openapi.json`, `/health/live`, `/health/ready`, `/status`, or triggers an error
- **Then** docs/OpenAPI return `404`; `/health/live` returns `200`; `/health/ready` pings Postgres with a short timeout (returning `503` RFC 9457 if unreachable); `/status` exposes `env` and `commit_sha`; all errors return `application/problem+json` without stack traces or internal secrets.

### RF-202 — Tenant-Isolated Auth, Sessions & RBAC
- **Given** registered users belonging to distinct organizations (`owner`, `editor`, `viewer`)
- **When** a user authenticates via email/password (`Argon2id` via `asyncio.to_thread`)
- **Then** the server stores only the SHA-256 hash of a `secrets.token_urlsafe(32)` token, sets `HttpOnly; SameSite=Strict; Secure` (`APP_ENV=local` is the sole non-`Secure` exception), **re-validates `memberships(active_org_id, user_id)` on every authenticated request**, enforces RBAC per endpoint, and resolves `tenant_id` (`org_id`) strictly from the verified session.

### RF-203 — Revocable Org-Scoped API Keys (`eg_live_` / `eg_test_`)
- **Given** an authenticated `owner` of an organization
- **When** they create an API key (`role` restricted to `editor` or `viewer`)
- **Then** the plaintext key is returned once, only `prefix` and `key_sha256` are persisted, authentication looks up by `prefix` and compares hashes with `hmac.compare_digest`, and revocation invalidates subsequent requests immediately (`401`).

### RF-204 — Strict Anti-IDOR Isolation (App + Database Composite FKs)
- **Given** Tenant A owns `project_a`, `dataset_a`, `run_a`, and `api_key_a`
- **When** Tenant B attempts to read, compare, revoke, or reference any ID belonging to Tenant A (via path, query, body, or direct DB insert)
- **Then** the API ignores any client-supplied `tenant_id`, scopes every query by authenticated `org_id`, returns `404` without leaking existence, and Postgres enforces composite FKs `(project_id, org_id)` and `(dataset_id, org_id)` preventing cross-tenant references even at the database level.

### RF-205 — Projects, Datasets & Immutable Runs
- **Given** an `editor` or `owner` (or matching API key)
- **When** they create a dataset or execute/persist a run via `POST /v1/runs` (running `execute_eval_run` in `asyncio.to_thread` with explicit case/repeat caps)
- **Then** Postgres persists `case_count`, `tokens_in`, `tokens_out`, `cached_tokens`, `cache_hit_ratio`, `latency_p50_ms`, `latency_p95_ms`, `total_usd`, `usd_per_task`, `cost_per_success_usd` (`NUMERIC(18,6)`), and `TIMESTAMPTZ` inside a single ACID transaction; duplicate `(org_id, run_id)` returns `409 Conflict` via `UNIQUE(org_id, run_id)`; historical runs are immutable.

### RF-206 — Comparison Endpoint & Cursor Pagination
- **Given** persisted runs belonging to the authenticated tenant
- **When** a `viewer`+ calls `GET /v1/runs?limit=20&cursor=<opaque>` or `POST /v1/compare`
- **Then** listings return deterministic `(created_at DESC, id DESC)` keyset pagination (never giant `OFFSET`), and `compare` reuses `evalgate.application.compare_run_artifacts` directly (preserving G-01..G-07).

### RF-207 — LGPD Account Deletion (`DELETE /v1/me`)
- **Given** an authenticated user
- **When** they call `DELETE /v1/me`
- **Then** the transaction acquires `SELECT ... FOR UPDATE` on owner memberships of each org where the user is an `owner`; if they are the sole `owner` of any org it returns `409 Conflict`; otherwise it atomically revokes sessions, deletes memberships, and removes/anonymizes personal credentials.

### RF-208 — Saturation Guard & OpenAPI Contract Lock
- **Given** concurrent requests hitting write/eval endpoints
- **When** concurrency exceeds the `BoundedSemaphore` limit
- **Then** the guard is acquired **before** reading the request body and returns `503` with `Retry-After`. `contracts/openapi.json` matches `app.openapi()` (exported under `APP_ENV=local`) via `git diff --exit-code` in CI.

### RF-209 — External Regex Block (Phase 2)
- **Given** `POST /v1/datasets` receives a dataset payload
- **When** any case includes non-empty `required_patterns` or `forbidden_patterns`
- **Then** the API returns `422` RFC 9457 until `google-re2` is introduced in a future Linux/Docker PR.

### Mandatory Edge Cases & Failure Modes
- **Oversized request body / excessive cases or repeats:** reject with `413` / `422` before heavy parsing or execution.
- **Database outage during request:** `/health/ready` returns `503`; write transactions roll back cleanly.
- **Concurrent duplicate `(org_id, run_id)`:** `UNIQUE` constraint translates cleanly to `409 Conflict` (`DuplicateRunError`, never `500`).
- **Uppercase email on `users`:** rejected at DB level via `CHECK (email = lower(email))` (no `citext`).
- **Invalid/tampered pagination cursor:** `400` RFC 9457 (`CursorError`, never `500`).
- **AppSec fuzzing:** zero HTTP `500` responses under `Schemathesis` against all documented endpoints.

## Non-Functional Requirements
- **Architecture:** `import-linter` enforces `api -> infrastructure -> application -> domain` and forbids `sqlalchemy`/`psycopg`/`alembic` inside `domain`/`application`.
- **Migrations:** Alembic *expand-and-contract*; CI enforces **append-only** revisions in `migrations/versions/`.
- **Container & Supply Chain:** multi-stage `Dockerfile` (`python:3.12-slim` pinned by `@sha256:`), non-root `UID 10001`, `.dockerignore` clean, `HEALTHCHECK` real, `bandit`, `pip-audit`, and `trivy` blocking on `CRITICAL` with fix.
- **Coverage & Testing:** `pytest --cov-fail-under=85`, real ephemeral Postgres 17 in CI, `Hypothesis`, `Schemathesis`, `--no-dev` import smoke check.
