# Test Plan (Phase 3 — `T3+`)

This document describes the test suites that actually exist and run in CI today, plus what is explicitly deferred to Phases 4–6.

## Implemented Test Pyramid

| Layer | Location | Execution | What It Verifies |
| --- | --- | --- | --- |
| Domain & core unit | `tests/unit/test_{models,economics,metrics,statistics,gate,integrity,stub_provider,use_cases,reporting}.py` | Offline CI (`3.12`, `3.13`) | `Decimal` economics, retrieval vs. generation metrics, RFC 8259 JSON parsing, repeat noise floor (`half_range`), ratchet gate invariants, canonical UTF-8/LF `.sha256` sidecars, seeded `StubProvider`, reporting loaders. |
| API hardening, Phase 3 core & schema unit | `tests/unit/test_{db_schema,auth_unit,api_hardening,phase3_core,judge_and_webhook}.py` | Offline CI (`3.12`, `3.13`) | 13-table schema invariants, Argon2id off-loop, wildcard CORS rejection, streaming chunked `413`, `BoundedSemaphore` `503`, unknown `Authorization` `401`, OpenAPI drift lock, trace PII/secret scrubbing, `DistributedRateLimiter` `Q3-1`, `CircuitBreaker`, exponential backoff, cross-family judge router (`same_family_warning`, `shadow`, `Q3-5` ZDR fail-closed), GitHub HMAC & `httpx.MockTransport` PR reporter. |
| Property-based (Hypothesis) | `tests/integration/api/test_openapi_fuzz.py` (unmarked tests) | Offline CI (`3.12`, `3.13`) | Cursor encode/decode roundtrips and malformed input safety, custom regex / extra field rejection on `EvalCasePayload`, strict 64-hex `manifest_sha256` validation. |
| CLI integration | `tests/integration/test_cli.py` | Offline CI (`3.12`, `3.13`) | `evalgate verify-dataset`, `run --provider stub [--pricing] [--k]`, `compare`, exit codes, float pricing rejection, immutable artifacts, path traversal rejection. |
| Real PostgreSQL 17 + Redis 7 integration | `tests/integration/api/test_{migrations,auth_idor,evals_api,redis_outbox_race,webhooks_integration}.py` | CI `postgres-integration` | Alembic `0001`/`0002` `upgrade/downgrade/upgrade`, composite FKs, IDOR/RBAC/LGPD, eval routes & cursor pagination, shared Redis 7 rate limit across 2 instances, concurrent `POST /v1/traces` `Idempotency-Key` race (`201`/`200`/`409`), 2-worker `FOR UPDATE SKIP LOCKED` claim race, `locked_until` lease reclaim (`G3-03`), backoff -> `dead_letter`, webhook `UNIQUE(repo_full_name)`, HMAC `401`, fork guard (`ignored_fork`), concurrent `X-GitHub-Delivery` idempotency. |
| Authenticated OpenAPI fuzzing (Schemathesis) | `tests/integration/api/test_openapi_fuzz.py` (`@pytest.mark.postgres`) | CI `postgres-integration` | Fuzzes `/v1/projects`, `/v1/datasets`, `/v1/runs`, `/v1/compare`, `/v1/auth/login`, `/v1/auth/register`, and `GET /v1/runs` with a real org/project/`editor` API key; asserts zero HTTP `500` and RFC 9457 content type on `>= 400`. |
| Container runtime smoke & CVE scan | `.github/workflows/ci.yml` (`docker-smoke-trivy`) | CI `docker-smoke-trivy` | Builds non-root `Dockerfile`, checks `UID == 10001`, runs `alembic upgrade head` inside container against Postgres 17, boots `create_runtime_app()`, verifies `/health/ready` (`200`), `/status` (`200`, `env=production`, `commit_sha`), `/docs` (`404`, RFC 9457), and scans image with pinned `trivy` (`CRITICAL`, `--ignore-unfixed`, exit `1`). |

## Coverage & Static Gates

- `pytest` enforces `--cov=evalgate --cov-fail-under=85` (offline and with Postgres/Redis).
- `ruff check .` and `ruff format --check .` (including `S110`, `BLE001`).
- `mypy src tests` (`strict = true`, `pydantic.mypy`).
- `lint-imports` (4 contracts: CLI, API, Worker layers, and pure-stdlib `domain`/`application` forbidding `sqlalchemy`, `psycopg`, `alembic`, `fastapi`, `pydantic`, `argon2`, `uvicorn`, `httpx`, `redis`, `arq`).
- `bandit -r src -ll -q`, `pip-audit --strict`, `gitleaks git --redact --verbose`.
- `uv run python scripts/export_openapi.py && git diff --exit-code contracts/openapi.json`.
- Append-only Alembic migrations guard (`git diff --diff-filter=MDR`).
- `--no-dev` smoke import including `evalgate.worker.WorkerSettings`.

## Deferred to Phases 4–6 (Not Yet Implemented)

- **Phase 4 (`T4`):** Prometheus alert rule tests (`promtool test rules`), OTLP trace export verification, MLflow integration tests.
- **Phase 5 (`T3/T4`):** Web dashboard E2E (`Playwright`), accessibility (`axe-core`), and Lighthouse checks.
- **Phase 6 (`T4`):** `k6` load/spike/soak tests against the stub provider and Cloud Run staging backup/restore + rollback drills.
