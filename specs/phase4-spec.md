# Specification: Phase 4 — Drift, OTel, Prometheus, MLflow REST & Runbooks (`T4`)

- **Status:** `Approved`

## Scenarios (`Given / When / Then`)

### 1. PR #11 Micro-Fixes
- **Given** a GitHub PR payload with missing or null `head.repo`, **When** `POST /v1/webhooks/github` evaluates `is_fork`, **Then** it fails closed (`is_fork=True`, `200 ignored_fork`, zero outbox job).
- **Given** a payload containing `float("nan")`, **When** `canonical_json_sha256` executes, **Then** it raises `ValueError` (`allow_nan=False`).

### 2. Pure-`Decimal` PSI Drift (`POST /v1/drift`)
- **Given** identical expected and actual bin counts above `min_sample_size`, **Then** `psi == Decimal("0.000000")` and `status == OK`.
- **Given** total counts below `min_sample_size`, **Then** `psi is None` and `status == INSUFFICIENT_SAMPLE`.
- **Given** a zero bin, **Then** smoothing applies `epsilon = Decimal("0.0001")` using `Decimal.ln()` (zero `float`/`math.log`).
- **Given** `len(expected) != len(actual)`, `len < 2`, `bool`, or negative counts, **Then** `DomainValidationError` (`422` via API).

### 3. OpenTelemetry OTLP HTTP Exporter
- **Given** `OTEL_EXPORTER_OTLP_ENDPOINT` is empty, **Then** no `BatchSpanProcessor` or network exporter is attached (`otlp_enabled is False`).
- **Given** `OTEL_EXPORTER_OTLP_ENDPOINT` is set, **Then** `BatchSpanProcessor(OTLPSpanExporter(...))` is attached and `force_flush()` runs on app lifespan shutdown without global `shutdown()`.

### 4. Prometheus `/metrics` (`Q4-3`) & Alert Rules
- **Given** `APP_ENV != "local"` and `EVALGATE_METRICS_TOKEN` is empty, **Then** `GET /metrics` returns `404` RFC 9457.
- **Given** `EVALGATE_METRICS_TOKEN` is set, **When** bearer token is missing or invalid, **Then** `GET /metrics` returns `401` RFC 9457; when valid (`hmac.compare_digest`), it returns `200` with `Cache-Control: no-store`.
- **Given** unmatched `404` requests occur, **Then** metric label `route` is `"__unmatched__"` (never raw URL path).
- **Given** `monitoring/prometheus/alerts_test.yml`, **When** `promtool test rules` runs in CI, **Then** all 4 alert rules pass firing and non-firing assertions.

### 5. Lightweight MLflow REST Client (`Q4-1`)
- **Given** `MLFLOW_TRACKING_URI` is unset, **Then** `MLflowRegistryClient.from_env()` returns `None` (zero test pollution).
- **Given** a run is logged, **Then** `prompt_sha256`, `dataset_sha256`, `model_id`, `usd_per_task`, `latency_p95_ms`, and `faithfulness` are sent via `/api/2.0/mlflow/*`.
- **Given** `set_alias` receives an alias outside `{"candidate", "staging", "production", "archived"}`, **Then** it raises `ValueError`.
