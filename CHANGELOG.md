# Changelog

All notable changes to EvalGate are documented here following [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/).

## [1.1.1] — 2026-12-31

### Fixed
- `src/evalgate/domain/gate.py`: preserve `comparison.verdict` on `GateFinding` when `known_floor` or `threshold` is breached (no longer overwrites `IMPROVED`/`UNCHANGED`/`INCONCLUSIVE_WITHIN_NOISE` with `REGRESSED`).
- `.github/workflows/perf-soak.yml`: add `--user "$(id -u):$(id -g)"` and `--summary-trend-stats="avg,min,med,max,p(90),p(95),p(99)"` so `perf-results/summary.json` is written cleanly with `P99`.

### Added
- `docs/reports/2026-12-day2-validation.md`: honest `[Measured]` report for the 15-minute `k6 soak` (`52981916185`, `75,973` reqs, `0.00%` error, `P95=27.42ms`; `P99`/RSS omitted due to write-perm bug) and local Ollama `qwen2.5vl:3b` dogfooding (`48/48` calls, `BLOCK` on `known_floor=30s`).

## [1.1.0] — 2026-12-31

### Added
- Trusted proxy `X-Forwarded-For` right-to-left extraction (`EVALGATE_TRUSTED_PROXY_HOPS`, default `0` fail-closed).
- Per-endpoint webhook `secret_env_key` (append-only migration `0003_webhook_secret_env_key.py`, DB `CHECK` + Pydantic `^EVALGATE_WH_SECRET_[A-Z0-9_]{1,40}$`, fail-closed `401` if unset; falls back to `GITHUB_WEBHOOK_SECRET` strictly when `secret_env_key IS NULL`).
- `OpenAICompatibleProvider` over `httpx` (zero new runtime dependencies) with `https://` enforcement for non-loopback hosts, fail-closed `ExternalProviderPolicy` (ZDR), CLI `--provider openai-compat` flags, and `examples/rag_dogfood/` (8-case canonical `.sha256` kit).
- STRIDE threat model (`docs/security/threat-model-stride.md`), versioned Grafana dashboard (`monitoring/grafana/evalgate-overview.json`, unit-tested against `EvalGateMetrics`), and digest-pinned Prometheus/Grafana/Tempo services under `compose.yaml` profile `observability`.
- Minimal OpenTofu GCP module (`infra/gcp/`) validated in CI via pinned `tofu fmt -check` + `init -backend=false` + `validate`.

### Honest Release Note (Not Yet `[Measured]`)
- Live GCP `tofu apply` / Cloud Run deployment (`southamerica-east1`), 15–30 min `k6 soak`, and live Ollama execution against `examples/rag_dogfood/` are **ready for manual execution** — not yet claimed as `[Measured]`.

## [1.0.1] — 2026-12-30

### Fixed
- Eliminated run-history pagination race condition in `apps/web` (`await onRefresh()` before `setNotice(...)` in `DatasetsRunsPanel`/`OverviewKeysPanel`, monotonic `runsReqSeqRef` + `runsBusy` guards in `App.tsx`/`RunHistoryTable.tsx`, and synchronized `waitForResponse` + `--repeat-each=5` in `evalgate.spec.ts`).

### Added
- `.github/dependabot.yml` with weekly grouped updates (`uv`, `npm`, `github-actions`, `docker`).
- `if: vars.GCP_PROJECT_ID != ''`, `skip_build` rollback input, and tag-matched `/status` verification in `.github/workflows/deploy-cloud-run.yml`.

## [1.0.0] — 2026-12-30

### Added
- Resilient `/metrics` outbox gauge refresh (`OutboxRepository.count_pending_jobs()` with `<= 2s` timeout and safe fallback — never HTTP `500` if PostgreSQL slows down).
- Global `TracerProvider` binding when `OTEL_EXPORTER_OTLP_ENDPOINT` is non-empty in API runtime (`create_runtime_app`) and `arq` worker (`_startup` / `_shutdown` with `force_flush()`).
- Deterministic `k6` load suite (`perf/k6/evalgate.js`) against `StubProvider`, blocking `k6-smoke` CI job, and manual `workflow_dispatch` workflow (`.github/workflows/perf-soak.yml`) for `load`, `spike`, and `soak` (15–30 min).
- Synthetic multi-tenant `P1–P6` acceptance battery (`tests/integration/api/test_p1_p6_acceptance.py`).
- Authenticated Lighthouse check (`apps/web/scripts/lighthouse-check.mjs`) reusing Playwright's Chromium binary (`>= 0.90` Performance, Accessibility, Best Practices).
- OIDC keyless Google Cloud Run deployment workflow (`.github/workflows/deploy-cloud-run.yml`, `southamerica-east1`) separating `evalgate-migrate`, `evalgate-api` (Service), and `evalgate-worker` (Job).
- Automated PostgreSQL 17 backup/restore drill (`scripts/drill_backup_restore.sh`) executed in CI.
- Governance & Diataxis documentation: `CODEOWNERS`, `CHANGELOG.md`, `docs/release-checklist.md`, `docs/tutorials/quickstart.md`, `docs/how-to/cloud-run-deploy.md`, `docs/reference/api-and-cli.md`, `docs/explanation/architecture.md`.

### Changed
- Pinned optional `compose.yaml` MLflow image to `ghcr.io/mlflow/mlflow:v3.19.0@sha256:a4d5f76fe30e96644497b5d9ec8956364b73f4a5e6164806df1536926437a056`.
- Aligned package, API, and web versions to `1.0.0`.

### Honest Release Note (Not Yet `[Measured]`)
- **Live GCP Cloud Run deployment (`southamerica-east1`):** workflow and runbooks are complete and pinned, but live deployment is **ready for manual dispatch after WIF/GCP setup** — not yet claimed as `[Measured]`.
- **`k6 soak` (15–30 min):** workflow is complete and pinned, but soak latency/memory stability is **ready for manual `workflow_dispatch`** — not yet claimed as `[Measured]`.

## [0.5.0] — 2026-12-30
- React 19 + TypeScript `apps/web/` dashboard with `openapi-typescript` lock (`src/api/schema.d.ts`), light/dark WCAG 2.2 AA tokens, mobile `390px` card layout, `GET /v1/datasets`, cursor pagination, neutral noise-floor badges, Playwright E2E + `@axe-core/playwright`.

## [0.4.0] — 2026-12-30
- OpenTelemetry OTLP HTTP exporter (noop offline), fail-closed Prometheus `/metrics`, `promtool test rules` in CI, pure-`Decimal` PSI drift (`POST /v1/drift`), lightweight MLflow REST client, operational runbooks.

## [0.3.0] — 2026-12-30
- Redis 7 distributed rate limiter (`Q3-1`), PostgreSQL Transactional Outbox + `arq` worker (`SKIP LOCKED` + lease reclaim), `POST /v1/traces` PII scrubbing + `Idempotency-Key`, cross-family judge adapter (ZDR fail-closed), GitHub PR HMAC webhook, CLI `--pricing`/`--k`.

## [0.2.0] — 2026-12-30
- Multi-tenant FastAPI + PostgreSQL 17 + Alembic (`0001_initial_schema.py`), Argon2id auth, RBAC, revocable SHA-256 API keys, LGPD `DELETE /v1/me` sole-owner lock, RFC 9457 errors, locked `contracts/openapi.json`, non-root `Dockerfile`, Hypothesis + Schemathesis fuzzing, `bandit`, `pip-audit`, `trivy`.

## [0.1.0] — 2026-12-30
- Pure-stdlib deterministic domain core, canonical UTF-8/LF `.sha256` integrity, `StubProvider`, immutable JSON/Markdown reporting, `evalgate` CLI.
