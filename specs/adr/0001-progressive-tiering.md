# ADR-0001: Progressive Tiering (T1 Start -> T4 Target) & Deferred T5 Infrastructure

- **Status:** `Accepted`
- **Date:** `2026-12-30`
- **Tier:** `T1` (target `T4`)

## Context
EvalGate's full product vision spans multi-tenant API, PostgreSQL + Alembic, Redis + async worker, GitHub PR webhooks, OTel/Prometheus observability, MLflow registry, and a React + TypeScript dashboard. Building all of that on day one imposes permanent CI, runtime, security, and cognitive tax before the core statistical gating logic is proven.

## Decision
Start EvalGate at **T1 (pure-Python `stdlib` deterministic core + CLI + stub provider)** and promote strictly phase-by-phase only when each component solves a measurable current pain:
- **Phase 1 (`T1`):** `stdlib` domain core, canonical LF/UTF-8 SHA-256 verification, noise floor (`half_range`), ratchet gate (`known_floor`/`known_failure`), seeded stub CLI, `uv.lock`, `ruff`, `mypy --strict`, `import-linter`, `pytest`, `gitleaks`.
- **Phase 2 (`T2 -> T3`):** FastAPI, PostgreSQL + Alembic (*expand-and-contract*), Auth/RBAC/API keys (SHA-256), non-root Docker (`trivy`), IDOR/`Hypothesis`/`Schemathesis` tests. PaaS choice (`Fly.io` vs. `Cloud Run`) deferred to Phase 2 ADR.
- **Phase 3 (`T3+`):** Redis (distributed rate limit + queue), isolated worker (`arq` preferred, confirmed in Phase 3 ADR), Transactional Outbox, GitHub PR webhook (`HMAC-SHA256` + idempotency), cross-family judge adapters (fail-closed ZDR).
- **Phase 4 (`T4`):** MLflow (Postgres backend), aggregated drift (`PSI` with `min_sample_size`), OTLP HTTP, Prometheus `/metrics` (`route.path`), `promtool test rules`.
- **Phase 5 (`T3/T4`):** `apps/web` (React + TS strict, `Node >=22 LTS`, `openapi-typescript`, 4 UI states, light/dark, `Playwright` + `axe-core`, Lighthouse `>= 90`, Goldfish visual review).
- **Phase 6 (`T4`):** `k6` (`smoke`/`load`/`spike`/`soak` against stub), synthetic multi-tenant suite `P1-P6`, Diataxis docs, backup/restore & rollback drills.

`import-linter` is included early at `T1` (dev-only) because it adds negligible CI time and enforces the `domain <- application <- infrastructure <- cli` boundary from commit 1.

## Alternatives Discarded
- **Jump straight to T3/T4 monorepo in Phase 1:** high setup/CI cost, empty abstractions, and high risk of checklist theater (unused OTel/MLflow/Docker).
- **Stay script-only with no `import-linter` or strict typing:** invites rapid boundary erosion when Phase 2 wraps the core with FastAPI.
- **Adopt T5 tooling upfront (Kubernetes, Kafka, Airflow 3):** zero current multi-zone/multi-team/multi-DAG workload justifies the operational burden.

## Consequences
- **Positive:** Fast CI, zero runtime dependency bloat, 100% deterministic tests with `$0` API spend, and clean core ready to embed in Phase 2 API / Phase 3 worker without rewrites.
- **Trade-offs accepted:** No web UI, multi-tenancy, or async queue until Phases 2–5. CLI users manage local JSON reports until Phase 2 persistence lands.

## Review Triggers (Deferred Tools)
- **PostgreSQL + Alembic:** when multi-user/multi-project state, RBAC, or concurrent run history is required (Phase 2).
- **`google-re2`:** when accepting user/external regex patterns over the API (Phase 2).
- **Redis + Async Worker (`arq`):** when eval jobs exceed `5s` blocking HTTP or multi-replica rate limiting is needed (Phase 3).
- **MLflow:** when recurring experiment comparisons (prompt/model/chunking) warrant centralized tracking/aliases (Phase 4).
- **Airflow 3:** only when `>= 2` interdependent recurring pipelines exist beyond the eval job queue.
- **Kafka:** only when Redis-backed queue/Streams hits a measured throughput or durability bottleneck.
- **Kubernetes:** only when conflicting scaling profiles (e.g., GPU vs. stateless API) or `>= 99.9%` multi-zone SLA are required.
