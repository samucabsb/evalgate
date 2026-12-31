# Proposal: Phase 5 — Minimal Web Dashboard (`apps/web`)

- **Status:** `Approved`

## In Scope (`DOES`)
1. `GET /v1/datasets` (org-scoped, keyset cursor pagination matching `GET /v1/runs`) and explicit Pydantic `response_model` DTOs across auth, orgs, and eval routes.
2. `apps/web/` (React + TypeScript strict + Vite + custom WCAG 2.2 AA light/dark CSS tokens), excluded from the API Docker image via `.dockerignore`.
3. `openapi-typescript` contract generation (`apps/web/src/api/schema.d.ts`) locked in CI.
4. Four screens with all 4 UI states (`loading`, `empty` with CTA, `error`, `success`), mobile-first (`390px`), zero dev-jargon, zero false-green badges:
   - Auth (Sign in, Create workspace)
   - Overview, Projects & API Keys
   - Datasets & Runs (cursor pagination)
   - Champion vs. Challenger Comparator (retrieval vs. generation, noise floor) & Account (`DELETE /v1/me` LGPD)
5. Playwright E2E + `@axe-core/playwright` (`WCAG 2.2 AA`, light, dark, `390px`) in CI with synthetic screenshot artifacts (`retention-days: 7`, zero PNGs in Git).

## Out of Scope (`DOES NOT`)
- `k6` load/spike/soak tests, Cloud Run production deploy, OTLP/outbox collector wiring, and MLflow image pinning (Phase 6 -> `v1.0.0`).
- Lighthouse CI (deferred to Phase 6 if needed).
- Paid LLM calls in E2E tests.
