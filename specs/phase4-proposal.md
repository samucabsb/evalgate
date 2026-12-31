# Proposal: Phase 4 — Observability, PSI Drift & MLflow Tracking (`T4`)

- **Status:** `Approved`
- **Tier:** `T4`

## In Scope (`DOES`)
1. **2 PR #11 micro-fixes:** fail-closed `is_fork` check in `routes_webhooks.py` and `allow_nan=False` in `redaction.canonical_json_sha256`.
2. **Pure-`Decimal` PSI drift (`evalgate.domain.drift` + `POST /v1/drift`):** zero `float`/`math`, epsilon `Decimal("0.0001")`, mandatory `min_sample_size`.
3. **OpenTelemetry SDK + OTLP HTTP exporter:** disabled when `OTEL_EXPORTER_OTLP_ENDPOINT` is blank; spans in API, worker, and judge; `force_flush()` in `lifespan` `finally:`.
4. **Prometheus `/metrics` + alert rules + `promtool test rules`:** fail-closed bearer protection (`Q4-3`), low-cardinality route templates (`route.path`), 4 tested alert rules in `monitoring/prometheus/`.
5. **Lightweight MLflow REST client (`httpx`):** experiment logging, aliases (`candidate`/`staging`/`production`/`archived`), champion vs. challenger comparator (`USD/task × P95 × Faithfulness`), optional `compose.yaml` profile.
6. **Operational runbooks:** `docs/runbooks/postgres-backup-restore.md` and `docs/runbooks/rollback.md`.

## Out of Scope (`DOES NOT`)
- React + TypeScript dashboard `apps/web` (Phase 5).
- `k6` load/spike/soak tests and Cloud Run production deploy (Phase 6 -> `v1.0.0`).
- Bundling `mlflow`, `pandas`, `scipy`, or `scikit-learn` in the API runtime or `Dockerfile`.
- Sending PII, raw prompts, or raw outputs inside OTel span attributes or Prometheus labels.
