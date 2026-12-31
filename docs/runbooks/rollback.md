# Runbook: Application & Migration Rollback

## Scope
Fast, repeatable rollback procedures for EvalGate API/worker releases and Alembic schema migrations.

## 1. Application Rollback (Immutable Container Digest)
1. Confirm the issue via `/status`, `/health/ready`, and Prometheus alerts (`EvalGateHigh5xxRate`, `EvalGateOutboxBacklog`).
2. Redeploy the previous known-good immutable image digest (`sha-<previous_commit>`).
3. Verify post-rollback health:
   - `GET /health/live` returns `200` (`{"status": "ok"}`).
   - `GET /health/ready` returns `200` (`{"status": "ready"}`).
   - `GET /status` reports the expected previous `commit_sha`.
   - `GET /metrics` (with `EVALGATE_METRICS_TOKEN`) confirms 5xx rate dropped below `5%`.

## 2. Schema Migration Policy (*Expand-and-Contract*)
Committed Alembic revisions in `migrations/versions/` are append-only (enforced by CI `--diff-filter=MDR`).
- **Preferred rollback:** leave additive columns/tables in place and roll back application code first.
- **Last-resort single-step downgrade** (only after confirming zero active writers and taking a verified `pg_dump` backup):
  ```bash
  uv run alembic current
  uv run alembic downgrade -1
  uv run alembic current
  ```

## 3. Disabling External Telemetry or MLflow Without Redeploying Code
- Clear `OTEL_EXPORTER_OTLP_ENDPOINT` to switch OTel tracing back to zero-network no-op.
- Clear `MLFLOW_TRACKING_URI` to disable optional MLflow run logging.
- Clear `EVALGATE_METRICS_TOKEN` outside `APP_ENV=local` to fail-close `/metrics` (`404`).

## Drill Cadence
A live Cloud Run (`southamerica-east1`) rollback drill is scheduled in Phase 6 before `v1.0.0`.
