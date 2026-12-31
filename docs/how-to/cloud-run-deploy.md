# How-To: Deploy EvalGate to Google Cloud Run (`southamerica-east1`)

> **Status:** Workflow `.github/workflows/deploy-cloud-run.yml` is implemented and pinned by SHA-40. Live deployment is **ready for manual dispatch after GCP/WIF setup** — not yet claimed as `[Measured]`.

## Prerequisites
1. Provision base GCP resources (Artifact Registry, WIF OIDC pool/provider, deployer & runtime Service Accounts, Secret Manager metadata shells, and Cloud Run services/jobs) via [../../infra/gcp/README.md](../../infra/gcp/README.md) (`OpenTofu`).
2. Populate the 4 Secret Manager secret versions:
   - `evalgate-database-url` (PostgreSQL 17 connection URI using `postgresql+psycopg://...`)
   - `evalgate-redis-url` (Redis 7 connection URI)
   - `evalgate-metrics-token` (high-entropy bearer token for `/metrics`)
   - `evalgate-github-webhook-secret` (HMAC-SHA256 secret for GitHub PR webhooks)
4. Cloud Run resources created once in `southamerica-east1`:
   - `evalgate-migrate` (Cloud Run Job — runs `alembic upgrade head`)
   - `evalgate-api` (Cloud Run Service — serves FastAPI)
   - `evalgate-worker` (Cloud Run Job or dedicated Service — runs `arq evalgate.worker.WorkerSettings` draining `outbox_jobs`)
5. GitHub Environment (`staging` / `production`) configured with:
   - Repository/Environment var: `GCP_PROJECT_ID`
   - Secrets: `GCP_WORKLOAD_IDENTITY_PROVIDER`, `GCP_DEPLOY_SERVICE_ACCOUNT`

## Triggering a Deployment
1. Go to **Actions → Deploy Cloud Run (OIDC Keyless) → Run workflow** (or publish a GitHub Release).
2. Choose `staging` first. The workflow builds and pushes the immutable image, updates and executes `evalgate-migrate`, deploys `evalgate-api`, updates `evalgate-worker` with the matching image digest, and runs post-deploy smoke checks (`/health/ready == 200`, `/status` matching `COMMIT_SHA`, `/docs == 404` RFC 9457).
3. Verify telemetry and logs before promoting the same workflow to `production`.

## Rollback
Follow [../runbooks/rollback.md](../runbooks/rollback.md) to shift traffic back to the previous healthy Cloud Run revision and avoid rolling back append-only Alembic migrations destructively.
