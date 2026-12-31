# Phase 6 Design

## Architecture Additions
- **Observability wiring:** `OutboxRepository.count_pending_jobs()` executes `SELECT count(*) FROM outbox_jobs WHERE status = 'pending'`. `GET /metrics` calls it under `asyncio.timeout(2.0)` with narrow exception handling (`TimeoutError`, `SQLAlchemyError`, `OSError`, `RuntimeError`, `AttributeError`) so slow/failing Postgres never causes HTTP `500` on scrapes.
- **Worker OTLP lifecycle:** `configure_telemetry(..., set_global: bool = False)` binds the global tracer provider only when explicitly requested (`set_global=True`) and `otlp_endpoint` is non-empty, keeping unit tests isolated. Worker `_startup` binds it and `_shutdown` flushes before disposing the SQLAlchemy engine.
- **Supply chain pins:** `compose.yaml` pins `mlflow` to `ghcr.io/mlflow/mlflow:v3.19.0@sha256:a4d5f76fe30e96644497b5d9ec8956364b73f4a5e6164806df1536926437a056`; `ci.yml` and `perf-soak.yml` pin `grafana/k6:2.4.0@sha256:d41bb79cd8de5a7ad619b53570e3712633e8bff0937010a5c6c57a4747e7a276`; `deploy-cloud-run.yml` pins `google-github-actions/auth` and `google-github-actions/deploy-cloudrun` by SHA-40.
- **Lighthouse without extra browser download:** `apps/web/scripts/lighthouse-check.mjs` spawns `chromium.executablePath()` from `@playwright/test` and passes a real `Cookie: evalgate_session=...` header via `extraHeaders` so the authenticated shell is audited cleanly.
- **Backup/restore drill:** `scripts/drill_backup_restore.sh` invokes `postgres:17-alpine` (`pg_dump`, `pg_restore`, `psql`) to match server major version `17` deterministically in CI.

## Cloud Run Topology (`southamerica-east1`)
- `evalgate-migrate`: Cloud Run Job running `alembic upgrade head` prior to traffic rollout.
- `evalgate-api`: Cloud Run Service serving FastAPI (`APP_ENV=production`, `COMMIT_SHA`).
- `evalgate-worker`: Cloud Run Service/Job running the `arq` worker against `outbox_jobs` and Redis, updated with the same image digest.

## Versioning & Contract Alignment
- Bump `pyproject.toml`, `src/evalgate/__init__.py`, `src/evalgate/api/app.py`, and `apps/web/package.json` to `1.0.0`, regenerate `uv.lock` (`--offline`), `contracts/openapi.json`, and `apps/web/src/api/schema.d.ts` so all locks stay in sync.
