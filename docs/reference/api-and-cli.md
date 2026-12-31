# Reference: API and CLI

## CLI Commands (`evalgate`)

| Command | Purpose |
| --- | --- |
| `evalgate verify-dataset --root <dir> --dataset <file> --manifest <file>` | Verifies canonical UTF-8/LF `.sha256` sidecars and schema integrity (fail-closed). |
| `evalgate run --provider stub --root <dir> --dataset <file> --manifest <file> --out <dir> --run-id <id> [--repeats N] [--seed S] [--k K] [--pricing pricing.json]` | Executes deterministic evaluation and writes immutable JSON (`6dp Decimal`) + Markdown artifacts. |
| `evalgate compare --baseline <json> --candidate <json> --policy <json> [--allow-dataset-mismatch] [--format markdown\|json]` | Compares champion vs. challenger, applies repeat noise floor + ratchet policy, returns exit code `0`/`1`. |

## HTTP API Endpoints

Authoritative contract: [../../contracts/openapi.json](../../contracts/openapi.json) (locked in CI via `scripts/export_openapi.py` and mirrored to `apps/web/src/api/schema.d.ts`).

| Area | Endpoints |
| --- | --- |
| Ops | `GET /health/live`, `GET /health/ready`, `GET /status`, `GET /metrics` (fail-closed outside `local` via `EVALGATE_METRICS_TOKEN`) |
| Auth & LGPD | `POST /v1/auth/register`, `POST /v1/auth/login`, `POST /v1/auth/logout`, `GET /v1/me`, `DELETE /v1/me` (`409` sole owner / `204` with co-owner) |
| Org & Keys | `POST /v1/projects`, `GET /v1/projects`, `POST /v1/api-keys`, `GET /v1/api-keys`, `DELETE /v1/api-keys/{key_id}` |
| Evaluations | `POST /v1/datasets`, `GET /v1/datasets`, `POST /v1/runs`, `POST /v1/runs/async` (`202`), `GET /v1/runs` (cursor pagination), `POST /v1/compare`, `POST /v1/drift` |
| Traces & Webhooks | `POST /v1/traces` (PII scrubbing + mandatory `Idempotency-Key`), `POST /v1/webhooks/endpoints`, `POST /v1/webhooks/github` (`HMAC-SHA256`, fork guard) |

All error responses use RFC 9457 (`application/problem+json`). Interactive `/docs` is enabled only when `APP_ENV=local`.
