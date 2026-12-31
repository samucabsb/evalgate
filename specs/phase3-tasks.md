# Tasks: Phase 3 (`T3+`) — Single PR (`feat/phase3-complete`, 4 Slice Commits)

- [ ] **Slice 1 — SDD, Deps, Migration `0002`, Redis Compose:**
  - Write `specs/adr/0003-phase3-redis-arq-outbox-judge.md` and `specs/phase3-{proposal,spec,design,tasks}.md`.
  - Add `redis>=5.2,<6`, `arq>=0.28,<0.29`, promote `httpx>=0.28` to runtime; update `import-linter` contracts.
  - Add ORM models + append-only `migrations/versions/0002_phase3_outbox_traces_webhooks.py` + `compose.yaml`/`ci.yml` `redis:7-alpine`.
- [ ] **Slice 2 — Redis Rate Limit, Traces, Outbox & `arq` Worker:**
  - `[RED -> GREEN]` `redis_limiter.py` (`Q3-1`), `redaction.py`, `outbox.py` (`SKIP LOCKED` + `locked_until` reclaim `G3-03`), `worker/{circuit_breaker,tasks,__init__}.py`, `routes_traces.py` (`Q3-4`), `POST /v1/runs/async`.
  - Real Postgres 17 + Redis 7 concurrency tests (2 workers `SKIP LOCKED`, concurrent `Idempotency-Key`, lease reclaim, backoff -> `dead_letter`).
- [ ] **Slice 3 — Judge/Provider Adapters, GitHub Webhook & CLI `--pricing`/`--k`:**
  - `[RED -> GREEN]` `judge.py` (`Q3-5` ZDR fail-closed, cross-family warning, `shadow`, deterministic-first), `github_reporter.py` (`HMAC-SHA256`, formatter, `httpx` reporter), `routes_webhooks.py` (`Q3-2`, `UNIQUE(repo_full_name)`, fork guard, idempotent `X-GitHub-Delivery`), CLI `--pricing` & `--k`.
- [ ] **Slice 4 — OpenAPI Lock, Docs & Full Verification Gate:**
  - Export `contracts/openapi.json`, update `README.md`, `SECURITY.md`, `docs/test-plan.md`, `AGENTS.md` (`T3+`).
  - Pass local checks (`ruff`, `mypy`, `lint-imports`, `bandit`, `pip-audit`, offline `pytest >= 85%`, `gitleaks`, `--no-dev` smoke incl. `evalgate.worker`) and all 5 CI jobs on PR #11.
