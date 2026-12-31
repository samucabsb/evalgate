# ADR-0005: Phase 5 Minimal Web Dashboard (`apps/web`) — React + TypeScript + OpenAPI Lock

- **Status:** `Accepted`
- **Date:** `2026-12-30`
- **Tier:** `T4`

## Context
Phases 1–4 (`v0.1.0`–`v0.4.0`) delivered the deterministic core, CLI, multi-tenant FastAPI + PostgreSQL 17 API, Redis/`arq` outbox worker, webhooks, judge router, pure-`Decimal` PSI drift, OTel OTLP tracing, Prometheus `/metrics` (`promtool`), and lightweight MLflow REST client. Teams now need a concise visual workflow for workspace onboarding, API key lifecycle, dataset/run management, and *champion vs. challenger* comparison without leaking implementation jargon or showing misleading green badges for noisy measurements.

## Decision
1. **Minimal frontend stack (`Q5-1`):** React 19 + TypeScript strict + Vite + custom CSS design tokens in `apps/web/`. Runtime deps restricted strictly to `react` and `react-dom`. Dev deps restricted to `typescript`, `vite`, `@vitejs/plugin-react`, `@types/react`, `@types/react-dom`, `openapi-typescript`, `@playwright/test`, and `@axe-core/playwright`. Single lockfile: `apps/web/package-lock.json`. Zero Node/Vite files in the API `Dockerfile` (excluded via `.dockerignore`).
2. **Strict end-to-end API contract (`Q5-2`):** Add cursor-paginated `GET /v1/datasets` (`created_at DESC, id DESC`) and explicit Pydantic `response_model` schemas across UI-facing routes, lock `contracts/openapi.json`, and generate `apps/web/src/api/schema.d.ts` via `openapi-typescript` with CI drift check (`git diff --exit-code`).
3. **Same-origin cookie preservation (`Q5-3`):** Proxy `/v1`, `/health`, and `/status` through Vite (`server.proxy` and `preview.proxy`) to FastAPI so `HttpOnly; SameSite=Strict` session cookies work cleanly without weakening cookie attributes or loosening CORS.
4. **Honest visual semantics & accessibility (`Q5-4`):**
   - `INCONCLUSIVE_WITHIN_NOISE` and `SINGLE_RUN_NO_NOISE_ESTIMATE` render exclusively with neutral/non-positive styling (never green).
   - Retrieval metrics (`recall@k`, `mrr`, `context_precision`) are visually separated from Generation & Latency metrics.
   - All 4 UI states (`loading`, `empty` with CTA, `error` RFC 9457 without internal jargon, `success`), light/dark themes, and mobile (`390px`) are verified in CI via Playwright E2E + `@axe-core/playwright` (`WCAG 2.2 AA`). Lighthouse CI is deferred to Phase 6 if needed.

## Alternatives Discarded
- **Heavy UI frameworks / SSR (Next.js, MUI, Redux):** unnecessary complexity and supply-chain bloat for 4 focused screens.
- **Hand-written TypeScript API interfaces:** drifts silently from FastAPI routes.
- **Loosening `SameSite=Strict` to `None`:** weakens CSRF protection unnecessarily.
