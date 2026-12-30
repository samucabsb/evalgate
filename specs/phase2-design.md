# Technical Design: Phase 2 — FastAPI, PostgreSQL & Security Hardening

- **Status:** `Approved` (`[Approved]`)
- **Tier:** `T2 -> T3`

## 1. Relational Schema (ER Diagram)

```mermaid
erDiagram
    organizations ||--o{ memberships : has
    users ||--o{ memberships : holds
    users ||--o{ sessions : owns
    organizations ||--o{ api_keys : issues
    organizations ||--o{ projects : owns
    organizations ||--o{ eval_datasets : stores
    projects ||--o{ eval_datasets : groups_composite_fk
    organizations ||--o{ eval_runs : owns
    projects ||--o{ eval_runs : groups_composite_fk
    eval_datasets ||--o{ eval_runs : evaluated_on_composite_fk
    eval_runs ||--o{ metric_snapshots : records

    organizations {
        uuid id PK
        text slug UK "NOT NULL"
        text name "NOT NULL"
        timestamptz created_at "NOT NULL"
    }
    users {
        uuid id PK
        text email UK "NOT NULL, CHECK (email = lower(email))"
        text password_hash "NOT NULL (Argon2id)"
        timestamptz created_at "NOT NULL"
    }
    memberships {
        uuid org_id PK,FK
        uuid user_id PK,FK
        text role "CHECK IN (owner,editor,viewer)"
    }
    sessions {
        uuid id PK
        uuid user_id FK "ON DELETE CASCADE"
        uuid active_org_id FK
        char_64 token_sha256 UK "NOT NULL"
        timestamptz expires_at "NOT NULL"
        timestamptz revoked_at
    }
    api_keys {
        uuid id PK
        uuid org_id FK "NOT NULL"
        text prefix UK "eg_live_/eg_test_ + short id"
        char_64 key_sha256 UK "NOT NULL"
        text role "CHECK IN (editor,viewer)"
        timestamptz revoked_at
        timestamptz created_at "NOT NULL"
    }
    projects {
        uuid id PK
        uuid org_id FK "NOT NULL"
        text slug "NOT NULL, UNIQUE(org_id, slug)"
        text name "NOT NULL"
        timestamptz created_at "NOT NULL"
    }
    eval_datasets {
        uuid id PK
        uuid org_id FK "NOT NULL"
        uuid project_id FK "composite FK (project_id, org_id)"
        text name "NOT NULL"
        char_64 content_sha256 "NOT NULL"
        jsonb cases_payload "NOT NULL"
        timestamptz created_at "NOT NULL"
    }
    eval_runs {
        uuid id PK
        uuid org_id FK "NOT NULL"
        uuid project_id FK "composite FK (project_id, org_id)"
        uuid dataset_id FK "composite FK (dataset_id, org_id)"
        text run_id "NOT NULL, UNIQUE(org_id, run_id)"
        text provider "NOT NULL"
        char_64 manifest_sha256 "NOT NULL"
        int repeats "CHECK >= 1"
        int seed "NOT NULL"
        int case_count "CHECK >= 1"
        int tokens_in "CHECK >= 0"
        int tokens_out "CHECK >= 0"
        int cached_tokens "CHECK >= 0 AND <= tokens_in"
        numeric_18_6 cache_hit_ratio "CHECK >= 0 AND <= 1"
        numeric_18_6 latency_p50_ms "CHECK >= 0"
        numeric_18_6 latency_p95_ms "CHECK >= 0"
        numeric_18_6 total_usd "CHECK >= 0"
        numeric_18_6 usd_per_task "CHECK >= 0"
        numeric_18_6 cost_per_success_usd "NULL or >= 0"
        jsonb case_outcomes "NOT NULL"
        timestamptz created_at "NOT NULL"
    }
    metric_snapshots {
        uuid id PK
        uuid eval_run_id FK "NOT NULL"
        text metric_name "NOT NULL, UNIQUE(eval_run_id, metric_name)"
        jsonb samples_decimal_str "NOT NULL"
        numeric_18_6 mean_value "NOT NULL"
        numeric_18_6 noise_floor "NULL when N==1"
    }
```

### Reinforced Database Invariants
- **`UNIQUE(id, org_id)`** on `projects` and `eval_datasets`.
- **Composite FKs:**
  - `eval_datasets(project_id, org_id) -> projects(id, org_id)`.
  - `eval_runs(project_id, org_id) -> projects(id, org_id)`.
  - `eval_runs(dataset_id, org_id) -> eval_datasets(id, org_id)`.
- **`UNIQUE(org_id, run_id)`** on `eval_runs`.
- **`CHECK (email = lower(email))`** on `users` (portable standard SQL, no `citext` extension needed).
- **Composite descending indexes:** `(org_id, created_at DESC, id DESC)` on `eval_runs` and `eval_datasets` for deterministic keyset pagination.

## 2. Security & Concurrency Mechanics
- **Membership revalidation:** every authenticated session request verifies `memberships(active_org_id, user_id)` in Postgres so removed users lose tenant access immediately.
- **API key verification:** lookup row by indexed `prefix`, check `revoked_at IS NULL`, verify `hmac.compare_digest(actual_sha256, stored_sha256)`.
- **Cookie policy:** `HttpOnly; SameSite=Strict; Secure`; only `APP_ENV=local` allows non-`Secure` cookies over local HTTP (fail-closed outside `local`).
- **Sole-owner LGPD guard:** `DELETE /v1/me` locks owner rows with `SELECT ... FROM memberships WHERE org_id = ... AND role = 'owner' FOR UPDATE` before checking count and returning `409 Conflict` if the user is the sole owner.
- **CPU-bound isolation:** `Argon2id` hashing/verification and `execute_eval_run` both execute inside `asyncio.to_thread(...)`, with explicit caps on `cases` and `repeats` in `POST /v1/runs`.

## 3. Layer Boundaries (`import-linter`)
- Layer order: `evalgate.api` (and sibling `evalgate.cli`) -> `evalgate.infrastructure` -> `evalgate.application` -> `evalgate.domain`.
- Forbidden contract: `evalgate.domain` and `evalgate.application` MUST NOT import `sqlalchemy`, `psycopg`, `alembic`, `fastapi`, `pydantic`, or `argon2`.

## 4. Alternatives Discarded
- **Fly.io (`iad`) as primary BR region:** unnecessary cross-continent RTT after `gru` removal and static deploy token instead of keyless OIDC.
- **`citext` extension for email uniqueness:** adds extension dependency when `CHECK (email = lower(email))` enforces canonical lowercase portably.
- **Stateless JWT sessions:** prevents instant revocation without Redis/blocklist.

## 5. Rollback & Verification Plan
- **Logs:** structured JSON logs to `stdout` (`request_id`, `method`, `route_template`, `status`, `latency_ms`, `org_id` — zero PII/cookies/keys).
- **Migrations rollback:** *expand-and-contract*; CI verifies `upgrade head -> downgrade base -> upgrade head` on ephemeral Postgres 17 and blocks editing/deleting committed revisions in `migrations/versions/`.
- **Release rollback (< 5 min):** redeploy previous immutable Cloud Run revision digest (`sha-<commit>`).
