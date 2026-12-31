# EvalGate

Deterministic CI/CD and observability gate for AI/LLM changes.

> **Current stage:** `T4` — `v1.1.0` prep (Phases 1–7 implemented in CI: deterministic core, multi-tenant FastAPI/PostgreSQL/AppSec/Docker, Redis/`arq` outbox worker, trace redaction, multi-tenant webhook `secret_env_key`, trusted-proxy XFF, `OpenAICompatibleProvider` over `httpx` + `examples/rag_dogfood/`, OTel OTLP, Prometheus `/metrics` & `promtool`, Grafana/Tempo observability profile, pure-`Decimal` PSI drift, lightweight MLflow REST client, React/TS `apps/web` with 5x Playwright/`axe-core` + Lighthouse `100/100/96`, `k6` smoke, `P1–P6`, PG17 drill, STRIDE threat model, and OpenTofu `infra/gcp/` CI-validated IaC).
> **Python:** `>=3.12,<3.14` | **Node:** `>=22 LTS` | **License:** MIT

## Why EvalGate

Teams shipping RAG, agents, or LLM pipelines tweak prompts, chunking, or models every week.
EvalGate compares a `baseline` (`champion`) against a `candidate` (`challenger`) using
versioned datasets verified by canonical UTF-8/LF SHA-256, separates retrieval from generation
checks, tracks unit economics (`Decimal`), accounts for repeat noise floors (`half_range`), and
applies ratchet gates (`known_floor` / `known_failure`) with immutable historical evidence.

## Implemented Today (`T4`)

- **Deterministic domain core (`evalgate.domain`):** pure `stdlib` frozen models, `Decimal` unit economics, retrieval metrics (`Recall@k`, `MRR`, `Precision@k`), deterministic generation checks (RFC 8259 JSON schema, regex caps, literal citation allowlist), repeat noise floor, ratchet gate, and **pure-`Decimal` PSI drift** (`Decimal.ln()`, zero `float`/`math`, epsilon `0.0001`, mandatory `min_sample_size`).
- **Integrity, stub, pricing & reporting (`evalgate.infrastructure`, `evalgate.application`):** canonical UTF-8/LF `.sha256` sidecars, strict `Decimal`-string pricing loader, seeded zero-cost `StubProvider`, immutable JSON (`6dp`) and Markdown reports.
- **CLI (`evalgate`):** `verify-dataset`, `run --provider stub [--pricing pricing.json] [--k 5]`, and `compare`.
- **PostgreSQL 17 + Redis 7 + Alembic (`evalgate.infrastructure`, `migrations/`):** 13 multi-tenant tables (`0001` + append-only `0002`), composite anti-IDOR FKs, `NUMERIC(18,6)`, `TIMESTAMPTZ`, `CHECK (email = lower(email))`, `UNIQUE(org_id, run_id)`, `UNIQUE(repo_full_name)` on webhook endpoints, `UNIQUE(org_id, idempotency_key)` on traces, and `FOR UPDATE SKIP LOCKED` + `locked_until` lease reclaim outbox.
- **Multi-tenant FastAPI API (`evalgate.api`):**
  - Auth & RBAC (`Argon2id` off-loop + async dummy-hash timing guard, SHA-256 session cookies `HttpOnly; SameSite=Strict; Secure` fail-closed outside `APP_ENV=local`, membership revalidation, revocable `eg_live_`/`eg_test_` API keys with `hmac.compare_digest`, `DELETE /v1/me` sole-owner lock `409`, `Cache-Control: no-store`).
  - Rate limiting: distributed Redis Lua limiter (`Q3-1`: fail-closed `503` on `/v1/auth/*`, local LRU fallback + warning log elsewhere).
  - Eval, trace, webhook & drift routes: `POST /v1/datasets`, `GET /v1/datasets` (cursor pagination), `POST /v1/runs`, `POST /v1/runs/async` (`202`), `GET /v1/runs` (cursor pagination), `POST /v1/compare`, `POST /v1/drift`, `POST /v1/traces` (allowlist/PII scrubbing + mandatory `Idempotency-Key` `201`/`200`/`409`), `POST /v1/webhooks/endpoints`, `POST /v1/webhooks/github` (`HMAC-SHA256`, fail-closed fork guard, idempotent `X-GitHub-Delivery`).
  - Hardening: `/health/live`, `/health/ready`, `/status`, fail-closed `/metrics` (`Q4-3`: `Bearer <EVALGATE_METRICS_TOKEN>` with `hmac.compare_digest`, `404` outside `local` when unset, `Cache-Control: no-store`), RFC 9457 errors, `/docs` disabled outside `local`, wildcard CORS rejection, `Content-Length` + streaming chunked `413` cap, `BoundedSemaphore` `503`, locked [contracts/openapi.json](contracts/openapi.json).
- **Observability, MLflow REST & runbooks:**
  - OpenTelemetry OTLP HTTP exporter (`observability.py`): disabled by default when `OTEL_EXPORTER_OTLP_ENDPOINT` is blank; spans on API, worker, and judge; `force_flush()` in `lifespan` `finally:`.
  - Prometheus alert rules (`monitoring/prometheus/alerts.yml`) tested via pinned `promtool test rules` in CI.
  - Lightweight MLflow REST client (`mlflow_registry.py`) over `httpx` (zero `mlflow`/`pandas`/`scipy` in API runtime or `Dockerfile`; optional MLflow server under `compose.yaml` profile `observability`).
  - Operational runbooks: [postgres-backup-restore.md](docs/runbooks/postgres-backup-restore.md) and [rollback.md](docs/runbooks/rollback.md).
- **Web dashboard (`apps/web/`):** React 19 + TypeScript strict + Vite + custom WCAG 2.2 AA light/dark CSS tokens, same-origin `/v1` proxy (preserving `SameSite=Strict` cookies), `openapi-typescript` contract lock (`src/api/schema.d.ts`), 4 screens (Auth/LGPD, Projects & API Keys, Datasets & cursor-paginated Runs, Champion vs. Challenger Comparator with retrieval/generation separation and neutral noise-floor badges — zero false-green badges), excluded from the API Docker image via `.dockerignore`, verified in CI with Playwright E2E + `@axe-core/playwright` (light, dark, `390px`).
- **Container & AppSec (`Dockerfile`, [SECURITY.md](SECURITY.md), [docs/test-plan.md](docs/test-plan.md)):** multi-stage non-root image (`UID 10001`, `--no-dev --no-editable`, pinned `@sha256:` digests, `HEALTHCHECK`), Hypothesis + authenticated Schemathesis fuzzing, `bandit`, `pip-audit --strict`, `npm audit --audit-level=high`, `gitleaks`, and pinned `trivy`.

## Release Readiness Status (Honest Reporting)

| Control | Status |
| --- | --- |
| Offline CLI, domain math (`Decimal`), OpenAPI & `schema.d.ts` locks, `bandit`, `pip-audit`, `npm audit`, `gitleaks` | Verified in CI |
| Real PostgreSQL 17 + Redis 7, `P1–P6` acceptance, Schemathesis fuzzing, PG17 backup/restore drill | Verified in CI |
| Non-root Docker (`UID 10001`), pinned `trivy`, pinned `promtool test rules`, `k6` deterministic `smoke` | Verified in CI |
| Playwright E2E + `axe-core` (light/dark/`390px`) + authenticated Lighthouse (`>= 0.90`) | Verified in CI |
| Live Google Cloud Run deploy (`southamerica-east1`, OpenTofu + OIDC keyless WIF) | Ready for manual dispatch after GCP/WIF setup (**not yet `[Measured]`**) |
| `k6 soak` (15 min, `perf-soak.yml`, run `52981916185`) | **`[Measured]`** — `75,973` reqs (`79.12/s`), `0.00%` error, `P50=7.37ms`, `P95=27.42ms` (`P99`/RSS pending next run; see [report](docs/reports/2026-12-day2-validation.md)) |
| Real local LLM dogfooding (`examples/rag_dogfood/` via Ollama `qwen2.5vl:3b`) | **`[Measured]`** — `48/48` calls, `gen=1.0`, `citations=0.25`, `noise_floor=4758.38ms`, `BLOCK` (`P95 > 30s` floor; see [report](docs/reports/2026-12-day2-validation.md)) |

## Documentation (Diataxis)

- **Tutorial:** [docs/tutorials/quickstart.md](docs/tutorials/quickstart.md)
- **How-To:** [docs/how-to/cloud-run-deploy.md](docs/how-to/cloud-run-deploy.md), [docs/runbooks/postgres-backup-restore.md](docs/runbooks/postgres-backup-restore.md), [docs/runbooks/rollback.md](docs/runbooks/rollback.md)
- **Reference:** [docs/reference/api-and-cli.md](docs/reference/api-and-cli.md), [contracts/openapi.json](contracts/openapi.json), [CHANGELOG.md](CHANGELOG.md)
- **Explanation:** [docs/explanation/architecture.md](docs/explanation/architecture.md), [docs/release-checklist.md](docs/release-checklist.md), [docs/test-plan.md](docs/test-plan.md)

## Quickstart

### Offline CLI

```bash
uv sync --frozen --group dev

uv run evalgate verify-dataset \
  --root tests/fixtures/minimal_golden \
  --dataset golden.jsonl \
  --manifest manifest.json

uv run evalgate run --provider stub \
  --root tests/fixtures/minimal_golden \
  --dataset golden.jsonl \
  --manifest manifest.json \
  --out ./out \
  --run-id baseline \
  --repeats 3 \
  --seed 42 \
  --k 5

uv run evalgate compare \
  --baseline ./out/baseline.json \
  --candidate ./out/baseline.json \
  --policy tests/fixtures/minimal_golden/policy.json \
  --format markdown
```

### API, Worker, PostgreSQL 17 & Redis 7 (Local Dev)

```bash
docker compose up -d postgres redis
# Optional MLflow server (Postgres backend):
# docker compose --profile observability up -d mlflow
export EVALGATE_DATABASE_URL="postgresql+psycopg://evalgate:evalgate@127.0.0.1:5432/evalgate"
export EVALGATE_REDIS_URL="redis://127.0.0.1:6379/0"
export APP_ENV=local
uv run alembic upgrade head
uv run uvicorn evalgate.api:create_runtime_app --factory --host 127.0.0.1 --port 8080
uv run arq evalgate.worker.WorkerSettings
```

### Docker (Production Runtime)

```bash
docker build -t evalgate:local .
docker run --rm -e EVALGATE_DATABASE_URL="..." -e EVALGATE_REDIS_URL="..." -e EVALGATE_METRICS_TOKEN="..." -e APP_ENV=production -p 8080:8080 evalgate:local
```

## Checks

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests
uv run lint-imports
uv run python scripts/export_openapi.py && git diff --exit-code contracts/openapi.json
uv run bandit -r src -ll -q
uv run pip-audit --strict
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 uv run pytest -m "not postgres and not redis"
gitleaks git --redact --verbose
```

## License

MIT — see [LICENSE](LICENSE).
