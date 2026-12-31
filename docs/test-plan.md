# Test Plan (Phase 2 — `T2 -> T3`)

This document describes the test suites that actually exist and run in CI today, plus what is explicitly deferred to later phases.

## Implemented Test Pyramid

| Layer | Location | Execution | What It Verifies |
| --- | --- | --- | --- |
| Domain & core unit | `tests/unit/test_{models,economics,metrics,statistics,gate,integrity,stub_provider,use_cases,reporting}.py` | Offline CI (`3.12`, `3.13`) | `Decimal` economics, retrieval vs. generation metrics, RFC 8259 JSON parsing, repeat noise floor (`half_range`), ratchet gate invariants, canonical UTF-8/LF `.sha256` sidecars, seeded `StubProvider`, reporting loaders. |
| API hardening & schema unit | `tests/unit/test_{db_schema,auth_unit,api_hardening}.py` | Offline CI (`3.12`, `3.13`) | ORM constraints/indexes, Argon2id off-loop, API key prefixes, fail-closed `cookie_secure` & wildcard CORS rejection, streaming chunked `413`, `BoundedSemaphore` `503`, unknown `Authorization` `401`, RFC 9457 global handlers, `contracts/openapi.json` drift lock. |
| Property-based (Hypothesis) | `tests/integration/api/test_openapi_fuzz.py` (unmarked tests) | Offline CI (`3.12`, `3.13`) | Cursor encode/decode roundtrips and malformed input safety, custom regex / extra field rejection on `EvalCasePayload`, strict 64-hex `manifest_sha256` validation. |
| CLI integration | `tests/integration/test_cli.py` | Offline CI (`3.12`, `3.13`) | `evalgate verify-dataset`, `run --provider stub`, `compare`, exit codes, immutable artifacts, path traversal rejection. |
| Real PostgreSQL 17 integration | `tests/integration/api/test_{migrations,auth_idor,evals_api}.py` | CI `postgres-integration` | Alembic `upgrade head -> downgrade base -> upgrade head`, composite FKs, `CHECK (email = lower(email))`, RBAC & API key revocation, cross-tenant IDOR (`404`), `DELETE /v1/me` sole-owner lock (`409`), `Cache-Control: no-store`, datasets/runs/cursor pagination/compare. |
| Authenticated OpenAPI fuzzing (Schemathesis) | `tests/integration/api/test_openapi_fuzz.py` (`@pytest.mark.postgres`) | CI `postgres-integration` | Fuzzes `/v1/projects`, `/v1/datasets`, `/v1/runs`, `/v1/compare`, `/v1/auth/login`, `/v1/auth/register`, and `GET /v1/runs` with a real org/project/`editor` API key; asserts zero HTTP `500` and RFC 9457 content type on `>= 400`. |
| Container runtime smoke & CVE scan | `.github/workflows/ci.yml` (`docker-smoke-trivy`) | CI `docker-smoke-trivy` | Builds non-root `Dockerfile`, checks `UID == 10001`, runs `alembic upgrade head` inside container against Postgres 17, boots `create_runtime_app()`, verifies `/health/ready` (`200`), `/status` (`200`, `env=production`, `commit_sha`), `/docs` (`404`, RFC 9457), and scans image with pinned `trivy` (`CRITICAL`, `--ignore-unfixed`, exit `1`). |

## Coverage & Static Gates

- `pytest` enforces `--cov=evalgate --cov-fail-under=85` (offline and with Postgres).
- `ruff check .` and `ruff format --check .` (including `S110`, `BLE001`).
- `mypy src tests` (`strict = true`, `pydantic.mypy`).
- `lint-imports` (Clean Architecture layer and pure-stdlib boundaries).
- `bandit -r src -ll -q` and `pip-audit --strict`.
- `gitleaks git --redact --verbose` (SHA-256 verified binary).
- `uv run python scripts/export_openapi.py && git diff --exit-code contracts/openapi.json`.
- Append-only Alembic migrations guard (`git diff --diff-filter=MDR`).

## Deferred to Later Phases (Not Yet Implemented)

- **Phase 3 (`T3+`):** Concurrency/race tests for Transactional Outbox workers, Redis distributed rate limiting, GitHub webhook HMAC/idempotency tests.
- **Phase 4 (`T4`):** Prometheus alert rule tests (`promtool test rules`), OTLP trace export verification, MLflow integration tests.
- **Phase 5 (`T3/T4`):** Web dashboard E2E (`Playwright`), accessibility (`axe-core`), and Lighthouse checks.
- **Phase 6 (`T4`):** `k6` load/spike/soak tests against the stub provider and staging backup/restore + rollback drills.
