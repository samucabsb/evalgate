# Phase 6 Proposal: Release Readiness & `v1.0.0`

## Goal
Close the remaining observability wiring, supply-chain pins, deterministic performance/acceptance verification, authenticated Lighthouse check, Cloud Run OIDC keyless deployment workflow, automated PostgreSQL 17 backup/restore drill, and Diataxis documentation required to tag `v1.0.0`.

## In Scope
- `OutboxRepository.count_pending_jobs()` + scrape-time `/metrics` refresh with `<= 2s` timeout and safe fallback.
- Global `TracerProvider` binding when `OTEL_EXPORTER_OTLP_ENDPOINT` is non-empty (API runtime + `arq` worker startup/shutdown with `force_flush()`).
- Pinned `mlflow` digest in `compose.yaml`.
- Deterministic `k6` suite (`smoke` in PR CI; `load`/`spike`/`soak` in `workflow_dispatch`).
- Synthetic multi-tenant `P1–P6` acceptance suite (`@pytest.mark.postgres`).
- Authenticated Lighthouse check (`>= 0.90` Performance, Accessibility, Best Practices) reusing Playwright Chromium.
- Cloud Run (`southamerica-east1`) OIDC keyless deployment workflow (`evalgate-api` Service + `evalgate-worker` Job/Service).
- Automated PostgreSQL 17 backup/restore drill in CI.
- `CODEOWNERS`, `CHANGELOG.md`, `docs/release-checklist.md`, Diataxis docs (`tutorials/`, `how-to/`, `reference/`, `explanation/`), and version bump to `1.0.0`.

## Out of Scope
- Live GCP provisioning/deploy claims before manual WIF execution.
- 15–30 min `k6 soak` claims before manual `workflow_dispatch` execution.
- Zensical documentation site generator.
- Kubernetes, Kafka, Airflow, multi-region, and Stripe billing (`T5` triggers unmet).
