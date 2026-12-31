# Specification: Phase 5 — Web Dashboard & E2E Accessibility

- **Status:** `Approved`

## Scenarios (`Given / When / Then`)
1. **Contract lock:** **Given** `contracts/openapi.json` is updated with `GET /v1/datasets` and response models, **When** `npm run generate:api` runs in CI, **Then** `git diff --exit-code apps/web/src/api/schema.d.ts` exits `0`.
2. **Auth & onboarding:** **Given** a new visitor, **When** they register a workspace via same-origin `/v1/auth/register`, **Then** they land on Overview showing an empty-state CTA to create their first project.
3. **Projects & API keys:** **Given** an authenticated owner, **When** they create a project and mint an API key, **Then** the plaintext key is displayed once with a copy/dismiss warning and can be revoked immediately.
4. **Datasets & cursor pagination:** **Given** 3 runs exist in the workspace, **When** page size is set to `2`, **Then** clicking `Next page` fetches the remaining run via the cursor with zero duplicates.
5. **No false-green badges:** **Given** a comparison returns `INCONCLUSIVE_WITHIN_NOISE` or `SINGLE_RUN_NO_NOISE_ESTIMATE`, **When** rendered, **Then** its badge uses `data-tone="neutral"` (never positive/green) and Retrieval metrics are separated from Generation & Latency metrics.
6. **LGPD erasure feedback:** **Given** the sole workspace owner confirms `DELETE /v1/me`, **Then** the UI surfaces a clear actionable message explaining why deletion is blocked (`409`).
7. **Accessibility & responsive layout:** **Given** Light theme (`1280×800`), Dark theme (`1280×800`), and Mobile (`390×844`), **When** `axe-core` scans for WCAG 2.2 AA tags, **Then** there are `0` violations and `scrollWidth <= innerWidth`.
8. **Docker isolation:** **Given** `apps/` is listed in `.dockerignore`, **When** the API Docker image builds, **Then** zero Node/Vite files enter the image.
