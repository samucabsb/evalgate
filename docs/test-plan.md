# Test Plan (Phase 6 — `T4` / `v1.0.0` Prep)

This document describes the test suites that actually exist and run in CI today, plus manual-dispatch suites ready after GCP/WIF setup.

## Implemented Test Pyramid

| Layer | Location | Execution | What It Verifies |
| --- | --- | --- | --- |
| Domain & core unit | `tests/unit/test_{models,economics,metrics,statistics,gate,integrity,stub_provider,use_cases,reporting}.py` | Offline CI (`3.12`, `3.13`) | `Decimal` economics, retrieval vs. generation metrics, RFC 8259 JSON parsing, repeat noise floor (`half_range`), ratchet gate invariants, canonical UTF-8/LF `.sha256` sidecars, seeded `StubProvider`, reporting loaders. |
| API hardening, Phase 3/4 core & schema unit | `tests/unit/test_{db_schema,auth_unit,api_hardening,phase3_core,phase3_offline_routes,judge_and_webhook,drift_and_observability,mlflow_registry}.py` | Offline CI (`3.12`, `3.13`) | 13-table schema invariants, Argon2id off-loop, wildcard CORS rejection, streaming chunked `413`, `BoundedSemaphore` `503`, unknown `Authorization` `401`, OpenAPI drift lock, trace PII/secret scrubbing (`allow_nan=False`), fail-closed fork guard, `DistributedRateLimiter` `Q3-1`, `CircuitBreaker`, cross-family judge router (`Q3-5`), pure-`Decimal` PSI drift (`AST` zero `float`/`math`), OTel noop offline + `force_flush()`, `/metrics` `Q4-3` fail-closed + `__unmatched__`, `POST /v1/drift`, lightweight MLflow REST client (`httpx.MockTransport`). |
| Property-based (Hypothesis) | `tests/integration/api/test_openapi_fuzz.py` (unmarked tests) | Offline CI (`3.12`, `3.13`) | Cursor encode/decode roundtrips and malformed input safety, custom regex / extra field rejection on `EvalCasePayload`, strict 64-hex `manifest_sha256` validation. |
| CLI integration | `tests/integration/test_cli.py` | Offline CI (`3.12`, `3.13`) | `evalgate verify-dataset`, `run --provider stub [--pricing] [--k]`, `compare`, exit codes, float pricing rejection, immutable artifacts, path traversal rejection. |
| Real PostgreSQL 17 + Redis 7 integration | `tests/integration/api/test_{migrations,auth_idor,evals_api,redis_outbox_race,webhooks_integration,p1_p6_acceptance}.py` | CI `postgres-integration` | Alembic `0001`/`0002` `upgrade/downgrade/upgrade`, composite FKs, IDOR/RBAC/LGPD, eval routes & cursor pagination, shared Redis 7 rate limit across 2 instances, concurrent `POST /v1/traces` `Idempotency-Key` race, 2-worker `FOR UPDATE SKIP LOCKED` claim race, `locked_until` lease reclaim, backoff -> `dead_letter`, webhook `UNIQUE(repo_full_name)`, HMAC `401`, fork guard, concurrent `X-GitHub-Delivery` idempotency, full `P1–P6` acceptance battery, and automated `scripts/drill_backup_restore.sh`. |
| Authenticated OpenAPI fuzzing (Schemathesis) | `tests/integration/api/test_openapi_fuzz.py` (`@pytest.mark.postgres`) | CI `postgres-integration` | Fuzzes `/v1/projects`, `/v1/datasets`, `/v1/runs`, `/v1/compare`, `/v1/auth/login`, `/v1/auth/register`, and `GET /v1/runs` with a real org/project/`editor` API key; asserts zero HTTP `500` and RFC 9457 content type on `>= 400`. |
| Prometheus alert rules (`promtool`) | `monitoring/prometheus/{alerts.yml,alerts_test.yml}` | CI `promtool-rules` | Runs pinned `prom/prometheus:v3.17.0@sha256:...` `promtool test rules` verifying firing and non-firing cases for `EvalGateHigh5xxRate`, `EvalGateGateBlockSpike`, `EvalGateCostSpike`, and `EvalGateOutboxBacklog`. |
| Web Dashboard E2E, WCAG 2.2 AA & Lighthouse | `apps/web/e2e/evalgate.spec.ts`, `apps/web/scripts/lighthouse-check.mjs` | CI `web-e2e` | Runs Playwright Chromium + `@axe-core/playwright` (`wcag2a/aa`, `wcag21a/aa`, `wcag22aa`) against real FastAPI + PostgreSQL 17 (light/dark/`390px`, zero dev-jargon, neutral noise badges, LGPD `409`), plus authenticated Lighthouse (`>= 0.90` Performance, Accessibility, Best Practices) reusing Playwright's Chromium. |
| `k6` deterministic smoke | `perf/k6/evalgate.js` | CI `k6-smoke` | Runs pinned `grafana/k6:2.4.0@sha256:...` (`PROFILE=smoke`, `StubProvider`) against real FastAPI + Postgres 17 + Redis 7 (`http_req_failed < 1%`, `p(95) < 1500ms`). |
| OpenTofu IaC validation | `infra/gcp/*.tf` | CI `tofu-validate` | Runs pinned `ghcr.io/opentofu/opentofu:1.13.14@sha256:...` (`fmt -check -recursive`, `init -backend=false`, `validate`). |
| Phase 7 security, LLM HTTP & observability unit | `tests/unit/test_{phase7_slice_a,http_provider,phase7_t4_artifacts}.py` | Offline CI (`3.12`, `3.13`) | XFF right-to-left anti-spoofing, `secret_env_key` prefix guard, `OpenAICompatibleProvider` HTTPS/ZDR/timeouts (`httpx.MockTransport`), `examples/rag_dogfood/` stub roundtrip, Grafana dashboard metric match against `EvalGateMetrics`, digest-pinned `compose.yaml` observability profile. |
| Container runtime smoke & CVE scan | `.github/workflows/ci.yml` (`docker-smoke-trivy`) | CI `docker-smoke-trivy` | Builds non-root `Dockerfile`, checks `UID == 10001`, runs `alembic upgrade head` inside container against Postgres 17, boots `create_runtime_app()`, verifies `/health/ready` (`200`), `/status` (`200`, `env=production`, `commit_sha`), `/docs` (`404`, RFC 9457), and scans image with pinned `trivy` (`CRITICAL`, `--ignore-unfixed`, exit `1`). |

## Coverage & Static Gates

- `pytest` enforces `--cov=evalgate --cov-fail-under=85` (offline and with Postgres/Redis).
- `ruff check .`, `ruff format --check .`, `mypy src tests` (`strict = true`, `pydantic.mypy`).
- `lint-imports` (4 contracts: CLI, API, Worker layers, and pure-stdlib `domain`/`application` forbidding `sqlalchemy`, `psycopg`, `alembic`, `fastapi`, `pydantic`, `argon2`, `uvicorn`, `httpx`, `opentelemetry`, `prometheus_client`, `redis`, `arq`).
- `bandit -r src -ll -q`, `pip-audit --strict`, `npm audit --audit-level=high`, `gitleaks git --redact --verbose`.
- `uv run python scripts/export_openapi.py && git diff --exit-code contracts/openapi.json` and `npm run generate:api && git diff --exit-code apps/web/src/api/schema.d.ts`.
- Append-only Alembic migrations guard (`git diff --diff-filter=MDR`).
- `--no-dev` smoke import including `evalgate.worker.WorkerSettings`, `evalgate.infrastructure.observability.EvalGateMetrics`, and `evalgate.infrastructure.mlflow_registry.MLflowRegistryClient`.

## Manual-Dispatch Suites (Not Yet `[Measured]`)

- **`.github/workflows/perf-soak.yml` (`load` / `spike` / `soak` 15–30 min):** implemented and pinned, ready for manual `workflow_dispatch`.
- **`.github/workflows/deploy-cloud-run.yml` (`southamerica-east1`):** implemented and pinned with OIDC keyless WIF, ready for manual dispatch after GCP/WIF setup.
