# Technical Design: Phase 3 — Schema, Worker, Redaction & Webhooks (`T3+`)

- **Status:** `Approved`

## 1. Append-Only Migration `0002_phase3_outbox_traces_webhooks.py`
All new tables carry `org_id`, UTC `TIMESTAMPTZ` columns, and strict DB constraints:
- **`outbox_jobs`**: `id` PK, `org_id` FK `organizations.id` CASCADE, `job_type` (`CHECK IN ('eval_run', 'github_pr_comment')`), `status` (`CHECK IN ('pending', 'processing', 'completed', 'dead_letter')`), `payload_json` JSONB, `attempts` (`CHECK >= 0`), `max_attempts` (`CHECK >= 1`), `next_attempt_at`, `locked_until` nullable, `last_error` nullable, `created_at`, `updated_at`. Indexes: `(status, next_attempt_at)` and `(org_id, created_at DESC, id DESC)`.
- **`eval_traces`**: `id` PK, `org_id`, `project_id`, `idempotency_key`, `payload_sha256` `CHAR(64)`, `redacted_spans_json` JSONB, `span_count` (`CHECK >= 1`), `created_at`. Composite FK `(project_id, org_id) -> projects(id, org_id)`, `UNIQUE(org_id, idempotency_key)`, index `(org_id, created_at DESC, id DESC)`.
- **`webhook_endpoints`**: `id` PK, `org_id`, `project_id`, `repo_full_name`, `active`, `created_at`. Composite FK `(project_id, org_id) -> projects(id, org_id)`, **`UNIQUE(repo_full_name)`** (`uq_webhook_endpoints_repo_full_name`). No `secret_sha256` column (`Q3-2`).
- **`webhook_deliveries`**: `id` PK, `org_id` FK `organizations.id` CASCADE, `delivery_id`, `event_type`, `repo_full_name`, `pr_number` nullable, `status` (`CHECK IN ('accepted', 'ignored_fork', 'ignored_event', 'failed')`), `is_fork`, `created_at`. `UNIQUE(org_id, delivery_id)`.

## 2. Layer Boundaries (`import-linter`)
- `evalgate.worker` -> `evalgate.infrastructure` -> `evalgate.application` -> `evalgate.domain`.
- `evalgate.api` -> `evalgate.infrastructure` -> `evalgate.application` -> `evalgate.domain`.
- `evalgate.domain` and `evalgate.application` forbid: `sqlalchemy`, `psycopg`, `alembic`, `fastapi`, `pydantic`, `argon2`, `uvicorn`, `httpx`, `redis`, `arq`.

## 3. Infrastructure & Runtime Wiring
- `compose.yaml` and `.github/workflows/ci.yml` (`postgres-integration`) run `redis:7-alpine` alongside `postgres:17-alpine`.
- API reads optional `EVALGATE_REDIS_URL`, `GITHUB_WEBHOOK_SECRET`, and `EVALGATE_ALLOW_EXTERNAL_PROVIDER`.
- Worker entrypoint: `evalgate.worker.WorkerSettings` (`arq`).
