# AGENTS.md

- **Project:** EvalGate — deterministic CI/CD & observability gate for AI/LLM changes.
- **Current Tier:** `T4` (Phase 1 pure-stdlib core + Phase 2 FastAPI/PostgreSQL/AppSec/Docker + Phase 3 Redis rate limit, Outbox/`arq` worker, traces, webhook, judge, CLI `--pricing`/`--k` + Phase 4 OTel OTLP, Prometheus `/metrics` & `promtool`, pure-`Decimal` PSI drift, lightweight MLflow REST client; see `specs/adr/0001`–`0004`).
- **Primary commands:**
  - Setup: `uv sync --frozen --group dev`
  - Lint & format: `uv run ruff check . && uv run ruff format --check .`
  - Typecheck: `uv run mypy src tests`
  - Architecture check: `uv run lint-imports`
  - OpenAPI lock: `uv run python scripts/export_openapi.py && git diff --exit-code contracts/openapi.json`
  - Tests (offline): `HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 uv run pytest -m "not postgres and not redis"`
  - Security: `uv run bandit -r src -ll -q && uv run pip-audit --strict && gitleaks git --redact --verbose`

## Non-negotiable rules
1. **No over-engineering:** never add a library, service, or abstraction without a proven current pain and trigger in `specs/adr/`.
2. **SDD -> TDD -> HITL (zero direct push to `main`):** work on `feat/*`/`fix/*`/`chore/*` branches; follow `RED -> GREEN -> REFACTOR`; never weaken or delete tests to pass.
3. **Zero dead code, doc drift, or checklist theater:** delete legacy code in the same PR; never declare commands/controls in `README.md` or ADRs that do not exist in code or CI.
4. **Security & anti-slopsquatting:** zero `except Exception: pass` (`S110`/`BLE001`), zero secrets/PII in code or logs, single `uv.lock`, no file > 1 MB in Git, LF/UTF-8 canonical line endings, pinned SHA-40 Actions and `@sha256:` Docker images, append-only Alembic migrations, and no new packages without explicit human approval.
5. **Determinism & FinOps:** use `Decimal` (never `float`) for money/cost/PSI drift, UTC-aware datetimes only, fail-closed ZDR for external providers outside `APP_ENV=local`, and deterministic offline stubs in CI.
6. **Honest closing:** end every task by listing (a) what still seems fragile and (b) what could not be verified.
