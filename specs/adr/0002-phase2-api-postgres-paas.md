# ADR-0002: Phase 2 API Stack, PostgreSQL Persistence & Google Cloud Run Target

- **Status:** `Accepted`
- **Date:** `2026-12-30`
- **Tier:** `T2 -> T3`

## Context
Phase 1 (`v0.1.0`) delivered a pure-`stdlib` CLI and domain core. Phase 2 introduces multi-tenant HTTP access, persistent immutable run history, RBAC, revocable API keys, and container hardening.

## Decision
1. Use **FastAPI + Pydantic v2 + SQLAlchemy 2 (async) + `psycopg` v3 + Alembic** behind the existing `evalgate.application` / `evalgate.domain` boundary (zero framework leakage into `domain`/`application`).
2. Use **PostgreSQL** with `NUMERIC(18,6)`, `TIMESTAMPTZ`, `CHECK (email = lower(email))` (no `citext`), `UNIQUE(org_id, run_id)`, composite FKs `(project_id, org_id)` and `(dataset_id, org_id)` enforcing tenant isolation at the DB layer, opaque SHA-256 sessions, and org-scoped SHA-256 API keys (`eg_live_`/`eg_test_`, `editor`/`viewer` only).
3. Defer **Redis, worker (`arq`), Outbox, MLflow, Prometheus/`promtool`, OTel SDK, and React UI** strictly to Phases 3–5.
4. Target **Google Cloud Run (`southamerica-east1`)** for staging/production: eliminates BR->`iad` RTT (`gru` was removed on Fly.io), provides scale-to-zero, supports native GitHub Actions OIDC keyless deploys, and diversifies portfolio deployment experience vs. Fly.io.
5. Reject custom external regex patterns (`422`) in `POST /v1/datasets` during Phase 2 (`expected_schema`, literal citations, and safe presets remain allowed). Introduce **`google-re2`** in a dedicated Linux/Docker PR before enabling custom API regexes.
6. Use single-replica in-memory LRU+TTL rate limiting until Redis enters in Phase 3.

## Alternatives Discarded
- **Fly.io (`iad`) as primary BR region:** unnecessary cross-continent RTT after `gru` removal and static deploy token instead of keyless OIDC.
- **SQLite WAL:** unsuitable for concurrent multi-tenant API writes and Cloud Run horizontal scaling.
- **JWT stateless auth:** breaks instant revocation without Redis/blocklist.
- **`citext` extension:** unnecessary dependency compared to standard `CHECK (email = lower(email))`.
- **`python-multipart`:** avoided by keeping API inputs as bounded JSON bodies.

## Consequences
- **Positive:** Real ACID multi-tenancy with DB-enforced anti-IDOR composite FKs, zero framework bleed in domain core, keyless OIDC deploy readiness, and fast local/CI Postgres testing.
- **Trade-offs accepted:** Adds Postgres runtime deps and CI service container time; rate limiting stays single-replica in-memory until Phase 3; custom regexes over HTTP wait for `google-re2`.

## Review Triggers
- **Redis + `arq` worker:** when eval jobs exceed `5s` or `> 1` API replica runs in staging/prod (Phase 3).
- **`google-re2`:** mandatory before enabling user-supplied regex patterns on `POST /v1/datasets`.
