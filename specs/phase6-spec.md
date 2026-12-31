# Phase 6 Specification (`Given/When/Then`)

## S6-01: Resilient `/metrics` Outbox Gauge
- **Given** a scrape of `GET /metrics` with valid auth (or local mode),
- **When** PostgreSQL returns `N` pending rows in `outbox_jobs` within `2s`,
- **Then** the response is `200` and includes `evalgate_outbox_jobs_pending N.0`.
- **When** PostgreSQL raises `TimeoutError` / `SQLAlchemyError` / `OSError` or exceeds `2s`,
- **Then** `GET /metrics` still returns `200` with HTTP metrics intact and logs a warning (never HTTP `500`).

## S6-02: Worker & API OTLP Binding
- **Given** `OTEL_EXPORTER_OTLP_ENDPOINT` is empty,
- **When** API or worker starts,
- **Then** `trace.set_tracer_provider` is never called and zero network processors start.
- **Given** `OTEL_EXPORTER_OTLP_ENDPOINT` is non-empty and `set_global=True`,
- **When** API (`create_runtime_app`) or worker (`_startup`) initializes,
- **Then** `trace.set_tracer_provider` is called with the configured `TracerProvider`, and worker `_shutdown` calls `force_flush()`.

## S6-03: Deterministic `k6` Profiles
- **Given** `perf/k6/evalgate.js` running against `APP_ENV=local` + Postgres 17 + Redis 7,
- **When** executed with `PROFILE=smoke`,
- **Then** it registers one synthetic org/API key/dataset/baseline, runs deterministic `stub` evals + comparisons + list calls, enforces `http_req_failed < 1%` and `p(95) < 1500ms`, and exits `0`.

## S6-04: Synthetic `P1–P6` Multi-Tenant Acceptance
- **Given** real PostgreSQL 17,
- **When** `test_p1_p6_acceptance.py` runs,
- **Then** happy path (P1), champion/challenger + `SINGLE_RUN_NO_NOISE_ESTIMATE` (P2), webhook HMAC/idempotency/fork (P3), IDOR/regex-422/413/prompt-injection (P4), outbox pending gauge/reclaim/dead-letter (P5), and LGPD `DELETE /v1/me` `409`/`204` (P6) all pass.

## S6-05: Authenticated Lighthouse Gate
- **Given** `apps/web` built and served by `vite preview` behind `/v1` proxy to FastAPI + Postgres 17,
- **When** `npm run audit:lighthouse` runs with a freshly registered `evalgate_session` cookie and Playwright's Chromium binary,
- **Then** Performance, Accessibility, and Best Practices scores are each `>= 0.90`.

## S6-06: Cloud Run OIDC Keyless Workflow
- **Given** `.github/workflows/deploy-cloud-run.yml`,
- **Then** it triggers only on `workflow_dispatch` or `release: [published]`, uses WIF OIDC (`id-token: write`), pins all Actions to SHA-40, migrates DB, deploys `evalgate-api` and `evalgate-worker` in `southamerica-east1`, and verifies `/health/ready`, `/status`, and `/docs == 404`.

## S6-07: Automated PostgreSQL 17 Backup/Restore Drill
- **Given** a migrated PostgreSQL 17 database with synthetic data,
- **When** `scripts/drill_backup_restore.sh` executes in CI,
- **Then** `pg_dump` -> SHA-256 verify -> `pg_restore` into a clean DB -> `alembic current == head` -> row count check all succeed, and temporary DB/files are cleaned up.
