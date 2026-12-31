# Explanation: Architecture & Progressive Tiering

EvalGate is structured around **Clean Architecture** enforced by `import-linter` and `mypy --strict`:

```text
CLI / FastAPI API / arq Worker
            │
            ▼
      infrastructure/   (SQLAlchemy/Postgres, Redis, Outbox, OTel, Prometheus, MLflow REST, stub, judge)
            │
            ▼
       application/     (Use cases & ports — zero framework imports)
            │
            ▼
         domain/        (Pure stdlib frozen models, Decimal economics/PSI drift, metrics, noise floor, gate)
```

## Key Design Invariants
1. **Deterministic math over heuristics:** cost, token ratios, latency deltas, noise floor (`half_range`), and PSI drift (`Decimal.ln()`) use `Decimal` exclusively (no `float`).
2. **Retrieval separated from generation:** `Recall@k`, `MRR`, and `Precision@k` are reported independently from schema compliance, citations, and latency so regressions cannot mask each other.
3. **Zero false-green badges:** single-run comparisons emit `SINGLE_RUN_NO_NOISE_ESTIMATE` and deltas within noise emit `INCONCLUSIVE_WITHIN_NOISE`, styled neutrally in the web UI.
4. **Multi-tenant fail-closed security:** composite FKs (`(project_id, org_id)`, `(dataset_id, org_id)`), Argon2id password hashing off the event loop, SHA-256 session cookies (`HttpOnly; SameSite=Strict; Secure` outside `local`), `hmac.compare_digest` on API keys / webhook HMAC / metrics bearer token, mandatory PII scrubbing on `/v1/traces`, and fail-closed external provider consent (ZDR).
5. **Resilient observability:** `/metrics` refreshes `evalgate_outbox_jobs_pending` with a `<= 2s` timeout and safe fallback so a slow database never breaks Prometheus scrapes. OTLP tracing stays completely inactive when `OTEL_EXPORTER_OTLP_ENDPOINT` is blank.

## Decision Records
- [ADR-0001](../../specs/adr/0001-progressive-tiering.md) — Progressive tiering (`T1` -> `T4`)
- [ADR-0002](../../specs/adr/0002-phase2-api-postgres-paas.md) — API, PostgreSQL 17, Cloud Run choice
- [ADR-0003](../../specs/adr/0003-phase3-redis-arq-outbox-judge.md) — Redis 7, Transactional Outbox, `arq`
- [ADR-0004](../../specs/adr/0004-phase4-otel-prometheus-mlflow-drift.md) — OTel OTLP, Prometheus, MLflow REST client
- [ADR-0005](../../specs/adr/0005-phase5-web-dashboard.md) — React/TS dashboard & OpenAPI contract lock
- [ADR-0006](../../specs/adr/0006-phase6-production-release.md) — Release readiness (`v1.0.0`) and unmet `T5` triggers
