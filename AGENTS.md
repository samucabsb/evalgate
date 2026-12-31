# AGENTS.md

- **Project:** EvalGate — deterministic CI/CD & observability gate for AI/LLM changes.
- **Current Tier:** `T4` (`v1.1.0` prep — Phases 1–7: pure-stdlib core, FastAPI/PG17/Docker, Redis 7/`arq` outbox, multi-tenant webhook `secret_env_key`, XFF trusted proxy, `OpenAICompatibleProvider` + `examples/rag_dogfood/`, OTel/Prometheus/Grafana/Tempo/MLflow REST, `Decimal` PSI drift, React/TS `apps/web` + 5x Playwright/`axe-core` + Lighthouse, `k6` smoke, `P1–P6`, PG17 drill, STRIDE, OpenTofu `infra/gcp/`, Dependabot; see `specs/adr/0001`–`0007`).
- **Primary commands:**
  - Setup: `uv sync --frozen --group dev` and `(cd apps/web && npm ci)`
  - Lint & format: `uv run ruff check . && uv run ruff format --check .`
  - Typecheck: `uv run mypy src tests && (cd apps/web && npm run typecheck)`
  - Architecture check: `uv run lint-imports`
  - Contract locks: `uv run python scripts/export_openapi.py && git diff --exit-code contracts/openapi.json` and `(cd apps/web && npm run generate:api && git diff --exit-code src/api/schema.d.ts)`
  - Tests (offline): `HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 uv run pytest -m "not postgres and not redis"`
  - Security: `uv run bandit -r src -ll -q && uv run pip-audit --strict && (cd apps/web && npm audit --audit-level=high) && gitleaks git --redact --verbose`

## Non-negotiable rules
1. **No over-engineering:** never add a library, service, or abstraction without a proven current pain and trigger in `specs/adr/`.
2. **SDD -> TDD -> HITL (zero direct push to `main`):** work on `feat/*`/`fix/*`/`chore/*` branches; follow `RED -> GREEN -> REFACTOR`; never weaken or delete tests to pass.
3. **Zero dead code, doc drift, or checklist theater:** delete legacy code in the same PR; never declare commands/controls in `README.md` or ADRs that do not exist in code or CI.
4. **Security & anti-slopsquatting:** zero `except Exception: pass` (`S110`/`BLE001`), zero secrets/PII in code or logs, lockfiles (`uv.lock`, `apps/web/package-lock.json`), no file > 1 MB in Git, LF/UTF-8 canonical line endings, pinned SHA-40 Actions and `@sha256:` Docker images, append-only Alembic migrations, and no new packages without explicit human approval.
5. **Determinism & FinOps:** use `Decimal` (never `float`) for money/cost/PSI drift, UTC-aware datetimes only, fail-closed ZDR for external providers outside `APP_ENV=local`, zero false-green noise badges in UI, and deterministic offline stubs in CI.
6. **Honest closing:** end every task by listing (a) what still seems fragile and (b) what could not be verified.
