# AGENTS.md

- **Project:** EvalGate — deterministic CI/CD & observability gate for AI/LLM changes.
- **Current Tier:** `T1` (pure-Python `stdlib` core; see `specs/adr/0001-progressive-tiering.md` before adding any tool or dependency).
- **Primary commands:**
  - Setup: `uv sync --frozen --group dev`
  - Lint & format: `uv run ruff check . && uv run ruff format --check .`
  - Typecheck: `uv run mypy src tests`
  - Architecture check: `uv run lint-imports`
  - Tests (offline): `HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 uv run pytest`
  - Secret scan: `gitleaks git --redact --verbose`

## Non-negotiable rules
1. **No over-engineering:** never add a library, service, or abstraction without a proven current pain and trigger in `specs/adr/`.
2. **SDD -> TDD -> HITL (zero direct push to `main`):** after the initial bootstrap commit, work on `feat/*`/`fix/*`/`chore/*` branches with small PRs (`<= 400-500` useful LOC). Follow `RED -> GREEN -> REFACTOR`; never weaken or delete tests to pass.
3. **Zero dead code, doc drift, or checklist theater:** delete legacy code in the same PR; never declare commands/controls in `README.md` or ADRs that do not exist in code or CI.
4. **Security & anti-slopsquatting:** zero `except Exception: pass` (`S110`/`BLE001`), zero secrets/PII in code or logs, single `uv.lock`, no file > 1 MB in Git, LF/UTF-8 canonical line endings, and no new packages without explicit human approval.
5. **Determinism & FinOps:** use `Decimal` (never `float`) for money/cost, UTC-aware datetimes only, and deterministic offline stubs in CI (never paid LLM APIs).
6. **Honest closing:** end every task by listing (a) what still seems fragile and (b) what could not be verified.
