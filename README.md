# EvalGate

Deterministic CI/CD and observability gate for AI/LLM changes.

> **Current stage:** `T2 -> T3` (Phase 1 offline CLI + Phase 2 multi-tenant FastAPI, PostgreSQL/Alembic, AppSec, and non-root Docker complete).
> **Python:** `>=3.12,<3.14` | **License:** MIT

## Why EvalGate

Teams shipping RAG, agents, or LLM pipelines tweak prompts, chunking, or models every week.
EvalGate compares a `baseline` (`champion`) against a `candidate` (`challenger`) using
versioned datasets verified by canonical UTF-8/LF SHA-256, separates retrieval from generation
checks, tracks unit economics (`Decimal`), accounts for repeat noise floors (`half_range`), and
applies ratchet gates (`known_floor` / `known_failure`) with immutable historical evidence.

## Implemented Today (`T2 -> T3`)

- **Deterministic domain core (`evalgate.domain`):** pure `stdlib` frozen models, `Decimal` unit economics, retrieval metrics (`Recall@k`, `MRR`, `Precision@k`), deterministic generation checks (RFC 8259 JSON schema, regex caps, literal citation allowlist), repeat noise floor, and ratchet gate.
- **Integrity verifier, stub & reporting (`evalgate.infrastructure`, `evalgate.application`):** canonical UTF-8/LF `.sha256` sidecar verification, path/symlink containment, seeded zero-cost `StubProvider`, immutable JSON (`6dp` `Decimal` strings) and Markdown reports.
- **CLI (`evalgate`):** `verify-dataset`, `run --provider stub`, and `compare`.
- **PostgreSQL 17 + Alembic (`evalgate.infrastructure.db`, `migrations/`):** multi-tenant schema (9 tables), `NUMERIC(18,6)`, `TIMESTAMPTZ`, `CHECK (email = lower(email))`, `UNIQUE(org_id, run_id)`, composite FKs `(project_id, org_id)` and `(dataset_id, org_id)`, descending keyset pagination indexes, and append-only migration CI guard.
- **Multi-tenant FastAPI API (`evalgate.api`):**
  - Auth & RBAC (`Argon2id` off-loop + dummy-hash timing guard, SHA-256 session cookies `HttpOnly; SameSite=Strict; Secure` fail-closed outside `APP_ENV=local`, membership revalidation per request, revocable `eg_live_`/`eg_test_` API keys with `hmac.compare_digest`, `DELETE /v1/me` sole-owner lock `409`, `Cache-Control: no-store`).
  - Eval routes (`POST /v1/datasets` rejecting custom regex `422`, `POST /v1/runs` running `execute_eval_run` in `asyncio.to_thread`, `GET /v1/runs` cursor pagination, `POST /v1/compare`).
  - Ops & hardening (`/health/live`, `/health/ready`, `/status`, RFC 9457 errors, `/docs` disabled outside `local`, wildcard CORS rejection, pre-body `Content-Length` + streaming chunked `413` cap, `BoundedSemaphore` `503`, locked [contracts/openapi.json](contracts/openapi.json)).
- **Container & AppSec (`Dockerfile`, [SECURITY.md](SECURITY.md), [docs/test-plan.md](docs/test-plan.md)):** multi-stage non-root image (`UID 10001`, `--no-dev`, pinned `@sha256:` digests, `HEALTHCHECK`), Hypothesis + authenticated Schemathesis fuzzing, `bandit`, `pip-audit --strict`, `gitleaks`, and pinned `trivy` (`CRITICAL` with fix blocks).

## Planned Roadmap (`[Proposed]` — Not Yet Implemented)

- **Phase 3 (`T3+`):** Redis distributed rate limit + async worker (`arq` preferred, pending ADR), Transactional Outbox, OTel trace ingestion, GitHub PR webhook, cross-family judge adapters.
- **Phase 4 (`T4`):** MLflow tracking/registry, aggregated drift (`PSI`), Prometheus + `promtool test rules`.
- **Phase 5 (`T3/T4`):** Minimal React + TypeScript dashboard (`Node >=22 LTS`, `WCAG 2.2 AA`, `Playwright` + `axe-core`).
- **Phase 6 (`T4`):** `k6` load/spike/soak tests against stub provider, backup/restore and rollback drills, `v1.0.0`.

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
  --seed 42

uv run evalgate compare \
  --baseline ./out/baseline.json \
  --candidate ./out/baseline.json \
  --policy tests/fixtures/minimal_golden/policy.json \
  --format markdown
```

### API & PostgreSQL 17 (Local Dev)

```bash
docker compose up -d postgres
export EVALGATE_DATABASE_URL="postgresql+psycopg://evalgate:evalgate@127.0.0.1:5432/evalgate"
export APP_ENV=local
uv run alembic upgrade head
uv run uvicorn evalgate.api:create_runtime_app --factory --host 127.0.0.1 --port 8080
```

### Docker (Production Runtime)

```bash
docker build -t evalgate:local .
docker run --rm -e EVALGATE_DATABASE_URL="..." -e APP_ENV=production -p 8080:8080 evalgate:local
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
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 uv run pytest -m "not postgres"
gitleaks git --redact --verbose
```

## License

MIT — see [LICENSE](LICENSE).
