# ADR-0004: Phase 4 — OpenTelemetry OTLP, Prometheus `/metrics`, Lightweight MLflow REST & PSI Drift

- **Status:** `Accepted`
- **Date:** `2026-12-30`
- **Tier:** `T4`

## Context
Phase 3 (`v0.3.0`) delivered distributed Redis rate limiting, Transactional Outbox + `arq` workers, trace redaction, GitHub PR webhooks, cross-family judge routing, and CLI `--pricing`/`--k`. Operating EvalGate safely in production now requires vendor-neutral tracing (OTLP HTTP), scrapeable Prometheus metrics with tested alert rules, pure-deterministic drift detection (`PSI`), and experiment tracking (`MLflow`) without pulling heavy ML runtime dependencies into the API container.

## Decision
1. **Observability runtime dependencies (`Q4-2`):** Adopt `prometheus-client>=0.27,<0.28`, `opentelemetry-api>=1.46,<2`, `opentelemetry-sdk>=1.46,<2`, and `opentelemetry-exporter-otlp-proto-http>=1.46,<2`. Keep `opentelemetry` and `prometheus_client` forbidden in `evalgate.domain` and `evalgate.application` via `import-linter`.
2. **MLflow isolation (`Q4-1`):** Implement a lightweight REST client (`evalgate.infrastructure.mlflow_registry`) on top of the existing runtime `httpx` dependency targeting `/api/2.0/mlflow/*`. Zero `mlflow`, `pandas`, `scipy`, or `scikit-learn` packages enter the API runtime or `Dockerfile`. Optional MLflow Server (Postgres backend) lives under `profiles: ["observability"]` in `compose.yaml`.
3. **Fail-closed `/metrics` (`Q4-3`):** Enforce `Authorization: Bearer <EVALGATE_METRICS_TOKEN>` with `hmac.compare_digest` and `Cache-Control: no-store`. Outside `APP_ENV=local`, return `404` RFC 9457 whenever `EVALGATE_METRICS_TOKEN` is empty (preventing accidental public scrape exposure on Cloud Run). Use strictly route template labels (`route.path`, fallback `"__unmatched__"`) — zero `url.path`, `org_id`, `run_id`, or PII labels.
4. **Offline-safe OTLP lifecycle:** Attach `BatchSpanProcessor(OTLPSpanExporter(...))` only when `OTEL_EXPORTER_OTLP_ENDPOINT` is non-empty (zero background network threads offline/CI). Call `force_flush()` inside the `lifespan` `finally:` block without invoking global `shutdown()`.
5. **Pure-`Decimal` PSI drift (`domain/drift.py`):** Implement Population Stability Index using `Decimal.ln()` (zero `float`, zero `math.log`), epsilon `Decimal("0.0001")`, explicit `min_sample_size` (`INSUFFICIENT_SAMPLE`), and strict input validation (`len >= 2`, equal lengths, non-negative non-`bool` integers).
6. **Pinned `promtool` CI gate (`Q4-4`):** Run `promtool test rules` in CI using `prom/prometheus:v3.17.0@sha256:a6f2ddb4d32d78318cb4b13444db5bc15121785be19b74599ae1067a9a20761c`.

## Alternatives Discarded
- **Bundle `mlflow` / `mlflow-skinny` inside the API Docker image:** bloats image size and supply-chain surface with unnecessary data-science packages.
- **Unauthenticated `/metrics` in production:** risks leaking operational traffic/cost signals on public Cloud Run ingress.
- **`numpy`/`scipy` for PSI:** breaks pure-`stdlib` `domain/` boundary and introduces floating-point drift.

## Consequences
- **Positive:** Lean non-root container, zero telemetry traffic in CI/offline mode, deterministic drift math, tested Prometheus alert rules, and clean MLflow separation.
- **Trade-offs accepted:** MLflow REST client covers the exact endpoints EvalGate uses (`/api/2.0/mlflow/*`) rather than the entire MLflow SDK surface.
