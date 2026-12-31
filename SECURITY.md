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
| `main` (Phase 2, `T2 -> T3`) | Yes |
| `v0.1.0` (Phase 1 CLI) | Security fixes only on `main` |

## Implemented Security Controls

Every control below is active in code and verified in CI (`.github/workflows/ci.yml`):

- **Password hashing:** `Argon2id` (`argon2-cffi`) executed off the async event loop via `asyncio.to_thread`, including lazy dummy-hash verification (`get_dummy_password_hash()`) for unknown-user login timing parity.
- **Sessions & cookies:** opaque tokens (`secrets.token_urlsafe(32)`) stored only as SHA-256 hex digests in PostgreSQL; cookies set `HttpOnly; SameSite=Strict; Secure` (only `APP_ENV=local` allows non-`Secure` cookies); `memberships(active_org_id, user_id)` is revalidated on every session request.
- **API keys:** organization-scoped only (`editor` or `viewer`, enforced by Pydantic and DB `CHECK` constraint — never `owner`), identifiable prefix (`eg_live_` / `eg_test_` + 12 hex chars), stored only as SHA-256 hashes, verified via `hmac.compare_digest`, with instant revocation. Unknown `Authorization` schemes fail closed with `401` (no fallback to session cookies).
- **Cache hygiene:** `Cache-Control: no-store` on `/v1/auth/register`, `/v1/auth/login`, `/v1/me`, and `/v1/api-keys`.
- **Multi-tenant isolation (anti-IDOR):** `org_id` is derived solely from verified auth context (never request body); composite `UNIQUE(id, org_id)` and composite foreign keys enforce tenant isolation at the database level; cross-tenant lookups return `404`.
- **LGPD erasure guard:** `DELETE /v1/me` locks org owner rows with `SELECT ... FOR UPDATE` and returns `409 Conflict` if the user is the sole owner.
- **Input & ReDoS protection:** Pydantic v2 `extra="forbid"` DTOs; custom regex patterns rejected (`422`) in `POST /v1/datasets` (Phase 2 `Q2a`); RFC 8259 JSON parsing rejects `NaN`/`Infinity`/`-Infinity`; canonical UTF-8 (no BOM) + LF SHA-256 verification for CLI datasets/manifests.
- **Edge & HTTP hardening:** `PreBodyGuardMiddleware` enforces `Content-Length` and chunked streaming body limits (`413`) on all `POST`/`PUT`/`PATCH` requests plus `asyncio.BoundedSemaphore` concurrency shedding (`503` + `Retry-After: 5`) on `/v1/{datasets,runs,compare}`; explicit `CORS_ORIGINS` rejects `"*"` and blank entries at startup; security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `HSTS` outside `APP_ENV=local`); `/docs`, `/redoc`, and `/openapi.json` return RFC 9457 `404` outside `APP_ENV=local`; global `Exception` handler returns RFC 9457 `500` without stack traces.
- **Container & supply chain:** multi-stage non-root `Dockerfile` (`UID 10001`, `--no-dev`, pinned `@sha256:` base images), GitHub Actions pinned to verified SHA-40 commits, append-only Alembic migration guard (`--diff-filter=MDR`), `gitleaks` (SHA-256 verified), `bandit`, `pip-audit --strict`, and `trivy` (`@sha256:` pinned, blocking `CRITICAL` with fix).

## Known Limitations (Deferred by Progressive Tiering)

- Rate limiting is currently an in-memory single-replica LRU+TTL limiter (`Q6`); distributed Redis rate limiting and async worker queues are planned for Phase 3.
- OTel trace ingestion, GitHub PR webhooks, and external LLM judge adapters are not yet implemented (Phase 3).
