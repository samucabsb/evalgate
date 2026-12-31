# Security Policy

## Reporting a Vulnerability

Please do not open a public issue for suspected security vulnerabilities.
Report vulnerabilities privately via GitHub Security Advisories on
`samucabsb/evalgate` (`Security` tab → `Report a vulnerability`).

Include a minimal reproduction, affected commit/version, and potential impact.
We aim to acknowledge reports within 72 hours.

## Supported Versions

| Version / Branch | Supported |
| --- | --- |
| `main` (Phase 4, `T4`) | Yes |
| `v0.3.0` (Phase 3 Redis + Outbox/arq + webhook + judge) | Security fixes only on `main` |
| `v0.2.0` (Phase 2 API + Postgres + Docker) | Security fixes only on `main` |
| `v0.1.0` (Phase 1 CLI) | Security fixes only on `main` |

## Implemented Security Controls

Every control below is active in code and verified in CI (`.github/workflows/ci.yml`):

- **Password hashing:** `Argon2id` (`argon2-cffi`) executed off the async event loop via `asyncio.to_thread`, including async lazy dummy-hash verification (`get_dummy_password_hash()`) for unknown-user login timing parity.
- **Sessions & cookies:** opaque tokens (`secrets.token_urlsafe(32)`) stored only as SHA-256 hex digests in PostgreSQL; cookies set `HttpOnly; SameSite=Strict; Secure` (only `APP_ENV=local` allows non-`Secure` cookies); `memberships(active_org_id, user_id)` is revalidated on every session request.
- **API keys:** organization-scoped only (`editor` or `viewer`, enforced by Pydantic and DB `CHECK` constraint — never `owner`), identifiable prefix (`eg_live_` / `eg_test_` + 12 hex chars), stored only as SHA-256 hashes, verified via `hmac.compare_digest`, with instant revocation. Unknown `Authorization` schemes fail closed with `401` (no fallback to session cookies).
- **Distributed rate limiting (`Q3-1`):** atomic Redis Lua fixed-window limiter; fails closed (`503`, `Retry-After: 5`) on `/v1/auth/register` and `/v1/auth/login` when Redis is unreachable, with bounded local LRU fallback and warning log elsewhere.
- **Cache hygiene:** `Cache-Control: no-store` on `/v1/auth/register`, `/v1/auth/login`, `/v1/me`, `/v1/api-keys`, and `/metrics`.
- **Fail-closed observability (`Q4-3`, `Q4-4`):** `/metrics` requires `Authorization: Bearer <EVALGATE_METRICS_TOKEN>` (`hmac.compare_digest`) and returns `404` RFC 9457 outside `APP_ENV=local` when the token is empty. Labels use route templates (`route.path`, fallback `"__unmatched__"`). OTLP HTTP tracing stays disabled with zero network activity when `OTEL_EXPORTER_OTLP_ENDPOINT` is blank, and calls `force_flush()` on shutdown. Alert rules are tested with pinned `promtool test rules`.
- **MLflow supply-chain isolation (`Q4-1`):** lightweight REST client over `httpx` keeps `mlflow`, `pandas`, `scipy`, and `scikit-learn` out of the API runtime and Docker image; `MLflowRegistryClient.from_env()` stays disabled unless `MLFLOW_TRACKING_URI` is set.
- **Multi-tenant isolation (anti-IDOR):** `org_id` is derived solely from verified auth context; composite `UNIQUE(id, org_id)` and composite foreign keys enforce isolation at DB level across `projects`, `eval_datasets`, `eval_runs`, `eval_traces`, and `webhook_endpoints`; `UNIQUE(repo_full_name)` prevents cross-org webhook repo hijacking; cross-tenant lookups return `404`.
- **LGPD erasure guard:** `DELETE /v1/me` locks org owner rows with `SELECT ... FOR UPDATE` and returns `409 Conflict` if the user is the sole owner.
- **Trace redaction & idempotency (`Q3-4`):** `POST /v1/traces` enforces a strict span/attribute allowlist, scrubs emails, bearer headers, and API key patterns to `[REDACTED]`, drops raw prompts/completions, computes canonical SHA-256 with `allow_nan=False`, and enforces mandatory `Idempotency-Key` with permanent `UNIQUE(org_id, idempotency_key)` (`201` / `200` replay / `409` conflict).
- **GitHub PR webhooks (`Q3-2`):** secret supplied via `GITHUB_WEBHOOK_SECRET` env var (never stored in DB), verified with constant-time `hmac.compare_digest` (`X-Hub-Signature-256`), idempotent on `X-GitHub-Delivery`, and fails closed on forks (`not head_repo or not base_repo or head_repo != base_repo` → `ignored_fork`).
- **LLM / judge fail-closed ZDR (`Q3-5`):** outside `APP_ENV=local`, external provider/judge calls are blocked (`ExternalProviderBlockedError`) unless BOTH `EVALGATE_ALLOW_EXTERNAL_PROVIDER=1` AND `zdr_confirmed=True` are set; `max_input_tokens`/`max_output_tokens` caps are enforced.
- **Input & ReDoS protection:** Pydantic v2 `extra="forbid"` DTOs; custom regex patterns rejected (`422`) in `POST /v1/datasets`; RFC 8259 JSON parsing rejects `NaN`/`Infinity`/`-Infinity`; canonical UTF-8 (no BOM) + LF SHA-256 verification for CLI datasets/manifests; CLI `--pricing` rejects floats/bools/extra keys; `domain/drift.py` uses pure `Decimal.ln()`.
- **Edge & HTTP hardening:** `PreBodyGuardMiddleware` enforces `Content-Length` and chunked streaming body limits (`413`) on all `POST`/`PUT`/`PATCH` requests plus `asyncio.BoundedSemaphore` concurrency shedding (`503` + `Retry-After: 5`) on `/v1/{datasets,runs,compare}`; explicit `CORS_ORIGINS` rejects `"*"` and blank entries; security headers (`nosniff`, `DENY`, `no-referrer`, `HSTS` outside `local`); `/docs`, `/redoc`, `/openapi.json` return RFC 9457 `404` outside `local`; global `Exception` handler returns RFC 9457 `500` without stack traces.
- **Container & supply chain:** multi-stage non-root `Dockerfile` (`UID 10001`, `--no-dev --no-editable`, pinned `@sha256:` base images; `apps/` excluded via `.dockerignore`), GitHub Actions pinned to verified SHA-40 commits, append-only Alembic migration guard (`--diff-filter=MDR`), `gitleaks` (SHA-256 verified), `bandit`, `pip-audit --strict`, `npm audit --audit-level=high`, and `trivy` (`@sha256:` pinned, blocking `CRITICAL` with fix).
- **Web dashboard security (`apps/web/`):** same-origin `/v1` proxy preserving `HttpOnly; SameSite=Strict` cookies, generated strict OpenAPI TypeScript types (`src/api/schema.d.ts`), zero raw HTML injection, honest neutral badges on noisy/single-run comparisons, and Playwright + `axe-core` WCAG 2.2 AA checks in CI (no PNGs committed to Git; synthetic screenshot artifacts expire after 7 days).

## Known Limitations (Deferred by Progressive Tiering)

- GitHub webhooks currently use a single `GITHUB_WEBHOOK_SECRET` env var (`Q3-2`); per-tenant encrypted secrets via KMS/Secret Manager are deferred until multi-customer SaaS requires isolated signing keys.
- `k6` soak tests, Cloud Run production deployment, and live backup/restore + rollback drills are scheduled for Phase 6.
