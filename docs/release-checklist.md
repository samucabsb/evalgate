# Release Checklist (`v1.0.0`)

## Automated CI Gates (Required Green Before Tagging)
- [x] `Quality (Python 3.12)` & `Quality (Python 3.13)`: `ruff`, `mypy --strict`, `lint-imports`, `contracts/openapi.json` drift check, offline `pytest` (`>= 85%` coverage), `--no-dev` smoke import, `bandit`, `pip-audit --strict`.
- [x] `PostgreSQL 17 Integration`: Alembic upgrade/downgrade/upgrade, full PG17 + Redis 7 suite including `P1–P6` acceptance battery, Schemathesis fuzzing, and automated `scripts/drill_backup_restore.sh`.
- [x] `Security & Repo Hygiene`: `gitleaks` (SHA-256 verified binary), append-only migrations guard, file size `<= 1 MB`, SHA-40 Actions, pinned `Dockerfile` digests.
- [x] `Docker Smoke & Trivy`: UID `10001`, Alembic inside container, `/health/ready` (`200`), `/status` (`200`), `/docs` (`404` RFC 9457), pinned `trivy` (`CRITICAL`, `--ignore-unfixed`).
- [x] `Prometheus Alert Rules (promtool)`: pinned `promtool test rules`.
- [x] `Web Dashboard E2E & WCAG 2.2 AA`: `npm ci`, `schema.d.ts` drift check, `tsc --noEmit`, `vite build`, `npm audit --audit-level=high`, Playwright E2E + `axe-core` (light/dark/`390px`), authenticated Lighthouse (`>= 0.90` Performance, Accessibility, Best Practices).
- [x] `k6 Smoke (Deterministic Stub)`: pinned `grafana/k6:2.4.0` against real FastAPI + Postgres 17 + Redis 7.

## Post-Setup Manual Triggers (Not Yet `[Measured]`)
- [ ] Configure GCP project, Artifact Registry (`southamerica-east1`), Secret Manager entries, and Workload Identity Federation (WIF) pool in GitHub Environments (`staging`, `production`).
- [ ] Run `.github/workflows/deploy-cloud-run.yml` manually on `staging`, verify smoke endpoints, then promote to `production`.
- [ ] Run `.github/workflows/perf-soak.yml` manually with `profile=soak` (`soak_duration=15m` or `30m`) and archive measured latency/memory summary before claiming soak metrics.
- [ ] Confirm rollback drill from [docs/runbooks/rollback.md](runbooks/rollback.md) on live staging revision.
