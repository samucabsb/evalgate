# ADR-0006: Phase 6 Production Release (`T4` -> `v1.0.0`)

- **Status:** Accepted
- **Date:** 2026-12-30
- **Tier:** `T4` (release candidate `v1.0.0`; `T5` triggers not met)

## Context
Phases 1–5 delivered the pure-stdlib evaluation core, multi-tenant FastAPI/PostgreSQL API, Redis rate limiter + Transactional Outbox/`arq` worker + GitHub PR webhook, OTel OTLP + Prometheus `/metrics` + `promtool` + pure-`Decimal` PSI drift + lightweight MLflow REST client, and React/TypeScript WCAG 2.2 AA dashboard.

Before tagging `v1.0.0`, EvalGate needs:
1. Final observability wiring (`evalgate_outbox_jobs_pending` refreshed on `/metrics` with a `<= 2s` timeout and safe fallback, plus global `TracerProvider` binding when OTLP is configured in API and worker).
2. Reproducible performance and multi-tenant acceptance tests (`k6` strictly against the deterministic `stub` provider, plus `P1–P6` integration tests).
3. Automated frontend quality gating (authenticated Lighthouse check reusing Playwright's Chromium).
4. Supply-chain-pinned deployment automation to Google Cloud Run (`southamerica-east1`) using Workload Identity Federation (OIDC keyless, no static JSON keys), separating `evalgate-api` (Service) and `evalgate-worker` (Job/Service draining `outbox_jobs`).
5. An automated PostgreSQL 17 backup/restore drill in CI, Diataxis documentation, and governance artifacts (`CODEOWNERS`, `CHANGELOG.md`, `docs/release-checklist.md`).

## Decisions
1. **Lighthouse reuse (`Q6-1`):** install `lighthouse` as a `devDependency` in `apps/web` and invoke Playwright's Chromium executable (`chromium.executablePath()`) against an authenticated session cookie. Enforce `>= 0.90` on Performance, Accessibility, and Best Practices using desktop `throttlingMethod: "provided"` to avoid artificial CPU flakiness on shared CI runners.
2. **Deterministic `k6` (`Q6-2`):** run `grafana/k6:2.4.0@sha256:d41bb79cd8de5a7ad619b53570e3712633e8bff0937010a5c6c57a4747e7a276` strictly against `StubProvider`. `smoke` blocks PR CI; `load`, `spike`, and `soak` (15–30 min) run via `workflow_dispatch` only.
3. **Cloud Run OIDC keyless (`Q6-3`):** `.github/workflows/deploy-cloud-run.yml` runs only on `workflow_dispatch` or published `release` (never `pull_request`/forks), using `google-github-actions/auth` (WIF) and `google-github-actions/deploy-cloudrun` pinned to verified SHA-40s.
4. **Pinned MLflow image (`Q6-4`):** pin `compose.yaml` optional `observability` profile to `ghcr.io/mlflow/mlflow:v3.19.0@sha256:a4d5f76fe30e96644497b5d9ec8956364b73f4a5e6164806df1536926437a056`.
5. **No Zensical (`Q6-5`):** keep Diataxis Markdown directly in GitHub (`docs/`) without adding documentation generator tooling.
6. **Honest release reporting:** live GCP Cloud Run deployment (`southamerica-east1`) and 15–30 min `k6 soak` are marked ready for manual execution after GCP/WIF setup — never claimed as `[Measured]` until actually executed.

## Unmet `T5` Triggers (Deferred)
- **Kubernetes / GKE:** not triggered (`< 3` independent services, single-region Cloud Run handles target load).
- **Kafka / RabbitMQ:** not triggered (PostgreSQL Transactional Outbox + `SKIP LOCKED` + Redis/`arq` handles current eval job throughput).
- **Airflow:** not triggered (`< 2` recurring interdependent batch pipelines).
- **Multi-region active-active:** not triggered (`southamerica-east1` single-region meets latency goals for initial users).
- **Billing / Stripe:** explicitly out of scope for open-source `v1.0.0`.

## Consequences
- Every runtime container, CI action, and load/observability tool is pinned by SHA-40 or `@sha256:` digest.
- No external paid LLM call occurs in CI, `k6`, Lighthouse, or acceptance tests.
- `/metrics` remains resilient even if PostgreSQL slows down or disconnects during scraping.
