# EvalGate GCP Infrastructure (OpenTofu)

Minimal declarative IaC for Google Cloud Run (`southamerica-east1`) with keyless GitHub Actions Workload Identity Federation (OIDC), Artifact Registry, Secret Manager metadata shells (no secret values stored in state/Git), and Cloud Run resources (`evalgate-api`, `evalgate-migrate`, `evalgate-worker`).

> **Status:** Validated in CI via `tofu fmt -check`, `tofu init -backend=false`, and `tofu validate`. Live `tofu apply` requires a real GCP project and has **not yet been executed**.

## Usage (After Enabling Required GCP APIs)
```bash
cd infra/gcp
tofu init
tofu plan \
  -var="project_id=<YOUR_GCP_PROJECT_ID>" \
  -var="bootstrap_image=southamerica-east1-docker.pkg.dev/<YOUR_GCP_PROJECT_ID>/evalgate/evalgate@sha256:<DIGEST>"
```
Populate the 4 Secret Manager secret versions (`evalgate-database-url`, `evalgate-redis-url`, `evalgate-metrics-token`, `evalgate-github-webhook-secret`) before triggering `.github/workflows/deploy-cloud-run.yml`.
