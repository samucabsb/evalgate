# EvalGate

Deterministic CI/CD and observability gate for AI/LLM changes.

> **Current stage:** `T1` bootstrap (`Phase 1` in progress).
> Runtime dependencies: **none** (Python `stdlib` only, `>=3.12,<3.14`).

## Why EvalGate

Teams shipping RAG, agents, or LLM pipelines tweak prompts, chunking, or models every week.
EvalGate aims to compare a `baseline` (`champion`) against a `candidate` (`challenger`) using
versioned datasets verified by SHA-256, separate retrieval from generation checks, track unit
economics (`Decimal`), account for repeat noise floors, and apply ratchet gates (`known_floor` /
`known_failure`) with immutable historical evidence.

## Implemented Today

- Repository governance, CI (`ruff`, `mypy --strict`, `import-linter`, offline `pytest`, `gitleaks`).
- Phase 1 specifications and ADR (`specs/`).
- Minimal package skeleton (`src/evalgate/`) with Clean Architecture layer boundaries.

## Planned Roadmap (`[Proposed]` — Not Yet Implemented)

- **Phase 1 (`T1`):** Pure-Python domain models, retrieval/generation metrics, noise floor, ratchet gate, SHA-256 integrity verifier, seeded `--provider stub`, and CLI (`verify-dataset`, `run`, `compare`).
- **Phase 2 (`T2 -> T3`):** Multi-tenant FastAPI service, PostgreSQL + Alembic, RBAC, SHA-256 API keys, non-root Docker image.
- **Phase 3 (`T3+`):** Redis + async worker (`arq` preferred, pending ADR), Transactional Outbox, OTel trace ingestion, GitHub PR webhook, cross-family judge adapters.
- **Phase 4 (`T4`):** MLflow tracking/registry, aggregated drift (`PSI`), Prometheus + `promtool test rules`.
- **Phase 5 (`T3/T4`):** Minimal React + TypeScript dashboard (`WCAG 2.2 AA`, `Playwright` + `axe-core`).
- **Phase 6 (`T4`):** `k6` load/spike/soak tests against stub provider, backup/restore and rollback drills, `v1.0.0`.

## Quickstart (Current Bootstrap)

```bash
uv sync --frozen --group dev
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests
uv run lint-imports
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 uv run pytest
```

## License

MIT — see [LICENSE](LICENSE).
