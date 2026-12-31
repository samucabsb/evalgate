# Tasks: Phase 4 (`T4`) — Single PR (`feat/phase4-complete`, 4 Slice Commits)

- [x] **Slice 1 — SDD, Deps & PR #11 Micro-Fixes:**
  - Write `specs/adr/0004-phase4-otel-prometheus-mlflow-drift.md` and `specs/phase4-{proposal,spec,design,tasks}.md`.
  - Add `prometheus-client>=0.27,<0.28`, `opentelemetry-api>=1.46,<2`, `opentelemetry-sdk>=1.46,<2`, `opentelemetry-exporter-otlp-proto-http>=1.46,<2` + update `import-linter`.
  - Apply fail-closed `is_fork` (`routes_webhooks.py`) and `allow_nan=False` (`redaction.py`) with tests.
- [x] **Slice 2 — Pure-`Decimal` PSI Drift, OTel, Prometheus `/metrics` & Spans:**
  - `[RED -> GREEN]` `domain/drift.py`, `infrastructure/observability.py`, API `/metrics` (`Q4-3`) & `POST /v1/drift`, spans in API, worker, and judge, `force_flush()` in `lifespan`.
- [x] **Slice 3 — Lightweight MLflow REST Client, Alert Rules & `promtool` CI:**
  - `[RED -> GREEN]` `infrastructure/mlflow_registry.py`, `monitoring/prometheus/{alerts.yml,alerts_test.yml}`, `compose.yaml` optional `observability` profile, CI `promtool-rules` job & updated `--no-dev` smoke import.
- [x] **Slice 4 — OpenAPI Lock, Runbooks, Docs & Full Verification Gate:**
  - Export `contracts/openapi.json`, add `docs/runbooks/{postgres-backup-restore.md,rollback.md}`, update `README.md`, `SECURITY.md`, `docs/test-plan.md`, `AGENTS.md` (`T4`).
  - Pass all local checks and 6/6 CI jobs on PR #12.
