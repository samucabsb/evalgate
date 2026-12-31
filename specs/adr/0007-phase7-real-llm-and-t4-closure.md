# ADR-0007: Phase 7 Real LLM Adapter, Multi-Tenant Webhooks & `T4` Closure (`v1.1.0`)

- **Status:** Accepted
- **Date:** 2026-12-31
- **Tier:** `T4` (complete core controls; `T5` triggers still unmet)

## Context
After `v1.0.1` restored green `main` CI (fixing the UI pagination race condition, adding Dependabot, and hardening `deploy-cloud-run.yml`), the remaining gaps against the `T4` scorecard were:
1. Trusted proxy client IP extraction (`X-Forwarded-For`) for rate limiting behind Cloud Run Load Balancer.
2. Per-tenant webhook secrets instead of a single global `GITHUB_WEBHOOK_SECRET`.
3. A real HTTP LLM provider adapter and small dogfooding kit (still zero paid calls in CI).
4. STRIDE threat model, versioned Grafana dashboard + Tempo/Prometheus local profile, and minimal OpenTofu IaC for `infra/gcp/`.

## Decisions
1. **Per-endpoint `secret_env_key` (`Q7-1(a)`):** add nullable `secret_env_key` to `webhook_endpoints` (migration `0003`) constrained by `^EVALGATE_WH_SECRET_[A-Z0-9_]{1,40}$` in both PostgreSQL `CHECK` and Pydantic. Zero new crypto dependencies and zero plaintext secrets in Postgres; fails closed (`401`) if configured env var is unset and falls back to `GITHUB_WEBHOOK_SECRET` strictly when `secret_env_key IS NULL`.
2. **`OpenAICompatibleProvider` over `httpx` (`Q7-2`):** zero new runtime dependencies; `httpx` stays forbidden in `domain`/`application`. `http://` is permitted strictly on loopback (`127.0.0.1`, `localhost`, `::1`); non-loopback hosts require `https://` AND `ExternalProviderPolicy` (`EVALGATE_ALLOW_EXTERNAL_PROVIDER=1` + `zdr_confirmed=True` outside `local`).
3. **OpenTofu `infra/gcp/` (`Q7-3`):** concise declarative IaC for Artifact Registry (`southamerica-east1`), WIF OIDC, deploy Service Account, Secret Manager metadata shells, and Cloud Run (`evalgate-api`, `evalgate-migrate`, `evalgate-worker`). Validated in CI via pinned `ghcr.io/opentofu/opentofu:1.13.14@sha256:ed9dfb73fcce0b08e68c94c1584287b7b8a089c8a29be2d6330c4f6e2bee4ce8` (`fmt -check`, `init -backend=false`, `validate`).
4. **Grafana/Tempo optional profile (`Q7-4`):** version `monitoring/grafana/evalgate-overview.json` (unit-tested to ensure 100% of referenced `evalgate_*` metrics exist in `EvalGateMetrics`) and add digest-pinned Prometheus, Grafana, and Tempo services under `compose.yaml` profile `observability`.

## Honest Status
Live GCP `tofu apply` / Cloud Run deployment, 15–30 min `k6 soak`, and live Ollama run against `examples/rag_dogfood/` remain manual operator actions — never claimed as `[Measured]` until actually executed.
