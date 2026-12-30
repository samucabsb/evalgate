# EvalGate

Deterministic CI/CD and observability gate for AI/LLM changes.

> **Current stage:** `T1` (Phase 1 deterministic core and CLI complete on `feat/app-use-cases`, pending PR review).
> Runtime dependencies: **none** (Python `stdlib` only, `>=3.12,<3.14`).

## Why EvalGate

Teams shipping RAG, agents, or LLM pipelines tweak prompts, chunking, or models every week.
EvalGate compares a `baseline` (`champion`) against a `candidate` (`challenger`) using
versioned datasets verified by canonical UTF-8/LF SHA-256, separates retrieval from generation
checks, tracks unit economics (`Decimal`), accounts for repeat noise floors (`half_range`), and
applies ratchet gates (`known_floor` / `known_failure`) with immutable historical evidence.

## Implemented Today (`T1`)

- Pure-`stdlib` domain core (`evalgate.domain`): frozen models, `Decimal` unit economics, retrieval metrics (`Recall@k`, `MRR`, `Precision@k`), deterministic generation checks (RFC 8259 JSON schema, compiled regex/negation with 200-char / 100 KB caps, literal citation allowlist), repeat noise floor, and ratchet gate.
- Integrity verifier & offline stub (`evalgate.infrastructure`): canonical UTF-8/LF `.sha256` sidecar checks (Windows CRLF <-> Linux LF), path/symlink containment, size caps, and seeded `StubProvider`.
- Application orchestration & reporting (`evalgate.application`, `evalgate.infrastructure.reporting`): immutable JSON (`6dp` `Decimal` strings) and Markdown outputs.
- CLI (`evalgate`): `verify-dataset`, `run --provider stub`, and `compare`.
- CI (`ci.yml`): Python `3.12`/`3.13`, `ruff`, `mypy --strict`, `import-linter`, offline `pytest` (`>= 85%`), SHA-256-verified `gitleaks`, and repo hygiene checks.

## Planned Roadmap (`[Proposed]` — Not Yet Implemented)

- **Phase 2 (`T2 -> T3`):** Multi-tenant FastAPI service, PostgreSQL + Alembic, RBAC, SHA-256 API keys, non-root Docker image.
- **Phase 3 (`T3+`):** Redis + async worker (`arq` preferred, pending ADR), Transactional Outbox, OTel trace ingestion, GitHub PR webhook, cross-family judge adapters.
- **Phase 4 (`T4`):** MLflow tracking/registry, aggregated drift (`PSI`), Prometheus + `promtool test rules`.
- **Phase 5 (`T3/T4`):** Minimal React + TypeScript dashboard (`Node >=22 LTS`, `WCAG 2.2 AA`, `Playwright` + `axe-core`).
- **Phase 6 (`T4`):** `k6` load/spike/soak tests against stub provider, backup/restore and rollback drills, `v1.0.0`.

## Quickstart (Offline CLI)

```bash
uv sync --frozen --group dev

# Verify canonical UTF-8/LF SHA-256 sidecars
uv run evalgate verify-dataset \
  --root tests/fixtures/minimal_golden \
  --dataset golden.jsonl \
  --manifest manifest.json

# Run deterministic stub baseline and candidate (immutable outputs, never overwrites)
uv run evalgate run --provider stub \
  --root tests/fixtures/minimal_golden \
  --dataset golden.jsonl \
  --manifest manifest.json \
  --out ./out \
  --run-id baseline \
  --repeats 3 \
  --seed 42

uv run evalgate run --provider stub \
  --root tests/fixtures/minimal_golden \
  --dataset golden.jsonl \
  --manifest manifest.json \
  --out ./out \
  --run-id candidate \
  --repeats 3 \
  --seed 43

# Compare with ratchet gate (exits 0 on PASS/WARN, 1 on BLOCK or --strict-warn)
uv run evalgate compare \
  --baseline ./out/baseline.json \
  --candidate ./out/candidate.json \
  --policy tests/fixtures/minimal_golden/policy.json \
  --format markdown
```

## Checks

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests
uv run lint-imports
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 uv run pytest
gitleaks git --redact --verbose
```

## License

MIT — see [LICENSE](LICENSE).
