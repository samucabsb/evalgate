# ADR-0003: Phase 3 — Redis Rate Limiting, `arq` Outbox Worker, Webhook Secret & Judge ZDR

- **Status:** `Accepted`
- **Date:** `2026-12-30`
- **Tier:** `T3+`

## Context
Phase 2 (`v0.2.0`) delivered the multi-tenant FastAPI API, PostgreSQL 17/Alembic schema, AppSec hardening, and non-root Docker image. Running eval jobs inline inside HTTP requests blocks worker threads and fails under timeouts, and the in-memory LRU rate limiter (`Q6`) cannot coordinate across multiple Cloud Run replicas.

## Decision
1. **Redis + `arq`:** Adopt **`redis>=5.2,<6`** and **`arq>=0.28,<0.29`** (pinned below `redis` 6 because `arq 0.28.0` requires `redis<6,>=4.2.0`) for distributed rate limiting and the isolated async worker. Promote **`httpx>=0.28`** to runtime dependencies for GitHub PR comment delivery and future HTTP provider adapters. Keep `redis`, `arq`, and `httpx` forbidden in `evalgate.domain` and `evalgate.application` via `import-linter`, and enforce `evalgate.worker -> evalgate.infrastructure -> evalgate.application -> evalgate.domain`.
2. **Redis outage policy (`Q3-1`):** Fail closed (`503` RFC 9457, `Retry-After: 5`) on `/v1/auth/*` (`register`, `login`) when Redis is configured and unreachable; fall back to the local bounded LRU limiter with a warning log on all other routes.
3. **Transactional Outbox + Lease Reclaim (`G3-03`):** Enqueue jobs in PostgreSQL (`outbox_jobs`) inside the same ACID transaction as domain state changes. Workers claim rows with `FOR UPDATE SKIP LOCKED`, set `locked_until`, and reclaim expired `processing` leases back to `pending` (or `dead_letter` once `attempts >= max_attempts`).
4. **GitHub webhook secret (`Q3-2`):** Read `GITHUB_WEBHOOK_SECRET` from environment variables (no dead `secret_sha256` column in `webhook_endpoints`). Enforce **`UNIQUE(repo_full_name)`** on `webhook_endpoints` to prevent cross-org repository hijacking.
5. **Trace ingestion idempotency (`Q3-4`):** Require `Idempotency-Key` on `POST /v1/traces` (`400` if missing/blank) with permanent `UNIQUE(org_id, idempotency_key)` and canonical JSON SHA-256 (`201` created, `200` replay, `409` payload conflict).
6. **External provider / judge fail-closed ZDR (`Q3-5`):** Outside `APP_ENV=local`, block any external provider or judge call unless BOTH `EVALGATE_ALLOW_EXTERNAL_PROVIDER=1` AND `zdr_confirmed=True` are set.

## Alternatives Discarded
- **Celery / Kombu:** heavy broker abstraction and operational complexity without a multi-DAG requirement.
- **Per-tenant encrypted webhook secrets in DB:** requires KMS/encryption dependency not yet needed for Phase 3; deferred to a future ADR if multi-secret tenants are required.
- **Vendor LLM SDKs (OpenAI/Anthropic):** unnecessary runtime bloat and supply-chain surface; deterministic stubs run in CI.

## Consequences
- **Positive:** Real multi-replica rate limiting, atomic durable job dispatch without dual-write loss, race-safe concurrent workers, zero PII stored in traces, safe PR webhook handling against forks, and zero paid API calls in CI.
- **Trade-offs accepted:** Adds Redis 7 operational dependency (`compose.yaml` + CI service container) and keeps a single shared `GITHUB_WEBHOOK_SECRET` env var until KMS-backed per-tenant secrets are justified.

## Review Triggers
- **Per-tenant KMS-backed webhook secrets:** when external customers require isolated webhook secrets in the same deployment.
- **MLflow / Prometheus / `promtool` / OTLP export SDK:** Phase 4 (`T4`).
- **Kafka / Kubernetes:** remain deferred (`T5`).
