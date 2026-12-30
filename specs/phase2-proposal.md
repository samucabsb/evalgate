# Proposal: EvalGate Phase 2 — Multi-Tenant API, PostgreSQL & AppSec

- **Project Tier:** `T2 -> T3` (target `T4`)
- **Status:** `Approved` (`[Approved]`)
- **Depends on:** `v0.1.0` (`c40cf88`, Phase 1 `T1` complete)

## 1. Problem & Why
The Phase 1 CLI validates changes locally on a single machine using flat JSON files. Teams adopting EvalGate across multiple repositories and engineers need centralized, tenant-isolated persistence, revocable API keys for CI pipelines, strict RBAC (`owner`/`editor`/`viewer`), immutable run history protected by database constraints, and a production-hardened container image.

## 2. Strict Scope
- **DOES (`[Approved]`):**
  - Stateless FastAPI service (`lifespan`, `/health/live`, `/health/ready`, `/status` with `commit_sha`, RFC 9457 `application/problem+json`, `/docs`/`/redoc`/`/openapi.json` disabled outside `APP_ENV=local`, explicit CORS, pre-body `BoundedSemaphore` saturation guard returning `503 Retry-After`).
  - PostgreSQL + Alembic (*expand-and-contract*, append-only migrations enforced in CI) with `organizations`, `users`, `memberships`, `sessions`, `api_keys`, `projects`, `eval_datasets`, `eval_runs`, and `metric_snapshots`.
  - Strong auth: `Argon2id` via `asyncio.to_thread`, opaque SHA-256-hashed sessions in `HttpOnly; SameSite=Strict; Secure` cookies (`APP_ENV=local` is the sole non-`Secure` exception), revocable org-scoped API keys (`eg_live_`/`eg_test_`, role `editor`/`viewer` only, prefix lookup + `hmac.compare_digest(key_sha256)`), re-validating `memberships(active_org_id, user_id)` on every authenticated request, and LGPD `DELETE /v1/me` (`409 Conflict` for sole `owner` using `SELECT ... FOR UPDATE`).
  - Strict anti-IDOR: `tenant_id` (`org_id`) derived exclusively from authenticated session or API key; `UNIQUE(org_id, run_id)`; composite FKs `(project_id, org_id)` and `(dataset_id, org_id)` on `eval_runs` (+ `(project_id, org_id)` on `eval_datasets`).
  - Keyset/cursor pagination (`(created_at DESC, id DESC)`), `NUMERIC(18,6)` for money/metrics, `TIMESTAMPTZ` UTC everywhere, `CHECK (email = lower(email))` without `citext`.
  - Reject custom external regexes (`422`) in `POST /v1/datasets` during Phase 2 (`expected_schema` + literal citations + safe presets only); `google-re2` enters in a future Linux/Docker PR.
  - Run `execute_eval_run` via `asyncio.to_thread` with explicit case/repeat caps in `POST /v1/runs`.
  - In-memory LRU+TTL rate limiting (single replica) until Redis arrives in Phase 3.
  - Locked `contracts/openapi.json` verified in CI (`git diff --exit-code`), real Postgres integration tests, cross-tenant IDOR suite, `Hypothesis`, `Schemathesis`, `--no-dev` import smoke check, `bandit`, `pip-audit`, multi-stage non-root `Dockerfile` (`UID 10001`, pinned digest `@sha256:`), and blocking `trivy` scan (`CRITICAL` with fix).
- **STRICTLY DOES NOT DO (in Phase 2):**
  - No Redis, background worker (`arq`), or Transactional Outbox (Phase 3).
  - No OTel SDK/collector, Prometheus `/metrics`, or `promtool` (Phase 3/4 — anti-checklist-theater).
  - No MLflow tracking/registry or drift `PSI` (Phase 4).
  - No React/TypeScript dashboard (Phase 5).
  - No live/paid LLM provider calls or cross-family judge adapters (Phase 3).
  - No `python-multipart` (JSON bodies with size caps only).
  - No Kubernetes, Kafka, or Airflow 3 (`T5`).

## 3. Approved Dependencies (Added Only When Consumed)
- **PR 2.1 (DB):** runtime `sqlalchemy[asyncio]`, `psycopg[binary]`, `alembic`; dev `pytest-asyncio`.
- **PR 2.2 (Auth):** runtime `fastapi`, `uvicorn`, `pydantic`, `argon2-cffi`; dev `httpx`.
- **PR 2.4 (AppSec/Fuzz):** dev `hypothesis`, `schemathesis`, `bandit`, `pip-audit`.
- **Boundary rule:** `evalgate.domain` and `evalgate.application` remain 100% pure `stdlib` (enforced by `import-linter`).

## 4. Cost & Latency Budget (`[Proposed]`)
- **External LLM cost:** `$0.00` (deterministic stub/ingestion only).
- **CRUD / read endpoints (local/staging server time):** `P50 < 50 ms`, `P95 < 200 ms` (excluding client-to-region RTT).
- **Deploy target (`Q1`):** Google Cloud Run (`southamerica-east1`) with OIDC keyless auth from GitHub Actions.
