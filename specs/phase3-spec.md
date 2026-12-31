# Specification: Phase 3 — Redis, Outbox Worker, Traces, Webhooks, Judge & CLI (`T3+`)

- **Status:** `Approved`

## Scenarios (`Given / When / Then`)

### 1. Distributed Rate Limit (`Q3-1`)
- **Given** Redis is reachable across two API instances sharing `EVALGATE_REDIS_URL`, **When** combined requests exceed the configured window limit, **Then** the API returns `429 Too Many Requests` (`application/problem+json`) with `Retry-After`.
- **Given** Redis fails during `/v1/auth/register` or `/v1/auth/login`, **When** a request arrives, **Then** the API fails closed with `503 Service Unavailable` (`Retry-After: 5`).
- **Given** Redis fails on a non-auth route, **When** a request arrives, **Then** the API logs a warning and falls back to the local bounded LRU limiter.

### 2. Trace Ingestion (`POST /v1/traces`, `Q3-4`)
- **Given** an authenticated `owner`/`editor` sends spans without `Idempotency-Key`, **When** `POST /v1/traces` executes, **Then** it returns `400` RFC 9457.
- **Given** spans contain raw prompt/completion fields, emails, bearer tokens, or `eg_live_`/`eg_test_` keys, **When** persisted, **Then** disallowed keys are dropped and matched PII/secret substrings are replaced with `[REDACTED]`.
- **Given** the same `(org_id, idempotency_key)` is submitted again with identical canonical SHA-256, **Then** it returns `200` (`replayed=true`) without inserting a duplicate row.
- **Given** the same `(org_id, idempotency_key)` is submitted with a different payload hash, **Then** it returns `409 Conflict`.
- **Given** concurrent requests arrive with the same `(org_id, idempotency_key)` and identical payload, **Then** exactly one returns `201`, the others return `200`, and zero return `500`.

### 3. Transactional Outbox & `arq` Worker (`G3-03`)
- **Given** `POST /v1/runs/async` is called for a valid tenant dataset, **When** committed, **Then** it returns `202 Accepted` with an `outbox_jobs` row in `pending` state.
- **Given** two workers call `claim_next_job` concurrently on one `pending` job, **Then** `FOR UPDATE SKIP LOCKED` ensures exactly one worker claims it and the other receives `None`.
- **Given** a `processing` job has `locked_until < now`, **When** `reclaim_expired_leases` runs, **Then** it returns to `pending` if `attempts < max_attempts`, or transitions to `dead_letter` otherwise.
- **Given** repeated execution failures reach `max_attempts`, **Then** the job transitions to `dead_letter` after exponential backoff scheduling.

### 4. Cross-Family Judge & ZDR Guard (`Q3-5`)
- **Given** deterministic checks already decide a case unambiguously, **When** `CrossFamilyJudgeRouter` evaluates it, **Then** the judge adapter is not invoked.
- **Given** `judge_model_family == candidate_model_family`, **Then** the verdict sets `same_family_warning=True`.
- **Given** `shadow_mode=True`, **Then** judge disagreement is recorded without overriding the deterministic pass/fail decision.
- **Given** `APP_ENV != "local"`, **When** an external provider/judge is invoked without both `allow_external_provider=True` (`EVALGATE_ALLOW_EXTERNAL_PROVIDER=1`) and `zdr_confirmed=True`, **Then** `ExternalProviderBlockedError` is raised before any call.

### 5. GitHub PR Webhook (`Q3-2`)
- **Given** `X-Hub-Signature-256` is missing or invalid against `GITHUB_WEBHOOK_SECRET`, **Then** `POST /v1/webhooks/github` returns `401`.
- **Given** a second org tries to register an existing `repo_full_name`, **Then** `POST /v1/webhooks/endpoints` returns `409` (`UNIQUE(repo_full_name)`).
- **Given** a PR payload originates from a fork (`head.repo.full_name != base.repo.full_name`), **Then** it returns `200` (`ignored_fork`) without enqueuing an outbox job.
- **Given** duplicate `X-GitHub-Delivery` arrives concurrently, **Then** exactly one `webhook_deliveries` row and one outbox job are persisted.

### 6. CLI `--pricing` & `--k`
- **Given** `evalgate run --pricing pricing.json --k 3`, **When** executed, **Then** `cost_report.total_usd` reflects the `Decimal` rates (6dp strings) and retrieval metrics include `recall@3`.
- **Given** `pricing.json` contains floats, booleans, negative values, or extra keys, or `--k < 1`, **Then** CLI exits `1`.
