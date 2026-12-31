# Technical Design: Phase 4 — Observability, PSI Drift & MLflow REST (`T4`)

- **Status:** `Approved`

## 1. Architecture Additions
- `src/evalgate/domain/drift.py`: pure-`stdlib` `Decimal.ln()` PSI calculator (`DriftStatus`, `DriftReport`, `compute_psi`).
- `src/evalgate/infrastructure/observability.py`: `EvalGateMetrics` (isolated `CollectorRegistry`) and `TelemetryRuntime` (isolated `TracerProvider`, noop when `OTEL_EXPORTER_OTLP_ENDPOINT` blank, `force_flush()` helper).
- `src/evalgate/infrastructure/mlflow_registry.py`: `MLflowRegistryClient` over `httpx.AsyncClient(timeout=10.0)` with injectable `transport`, plus `compare_champion_challenger`.
- `monitoring/prometheus/alerts.yml` & `alerts_test.yml`: `EvalGateHigh5xxRate`, `EvalGateGateBlockSpike`, `EvalGateCostSpike`, `EvalGateOutboxBacklog`.
- `docs/runbooks/postgres-backup-restore.md` & `docs/runbooks/rollback.md`.

## 2. Layer Boundaries (`import-linter`)
- `evalgate.domain` and `evalgate.application` add `opentelemetry` and `prometheus_client` to `forbidden_modules`.

## 3. Supply-Chain Isolation
- Zero `mlflow`/`pandas`/`scipy` in `pyproject.toml` or `Dockerfile`.
- `compose.yaml` keeps `mlflow` behind `profiles: ["observability"]` (Postgres backend).
- CI `promtool-rules` job pins `prom/prometheus:v3.17.0@sha256:a6f2ddb4d32d78318cb4b13444db5bc15121785be19b74599ae1067a9a20761c`.
