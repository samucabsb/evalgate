# Proposal: EvalGate Phase 1 — Deterministic Core & CLI

- **Project Tier:** `T1` (planned progression up to `T4` — see [ADR-0001](adr/0001-progressive-tiering.md))
- **Status:** `Approved` (`[Approved]`)
- **License:** `MIT` (`[Approved]`)

## 1. Problem & Why
Teams shipping RAG, agents, or LLM pipelines tweak prompts, chunking, or models every week without a fast, reproducible gate in CI. Ad-hoc scripts either ignore statistical noise (calling random variance an "improvement") or conflate retrieval failures with generation failures. EvalGate Phase 1 delivers a zero-cost, deterministic CLI and pure-Python evaluation engine that compares a `baseline` run against a `candidate` run with cryptographic dataset/prompt integrity and ratchet-based CI gating.

## 2. Strict Scope
- **DOES (`[Approved]`):**
  - Define immutable (`frozen=True, slots=True`) domain models in Python `stdlib` (`>=3.12,<3.14`) using `Decimal` for all money/cost math.
  - Compute retrieval metrics (`Recall@k`, `MRR`, `Context Precision` as `Precision@k`) separately from generation checks (schema compliance, regex/negation assertions, literal citation allowlist verification).
  - Measure empirical noise floor across `N` repeated runs (`temperature=0`, fixed `seed`) using `half_range = (max - min) / 2` in `Decimal` (`N >= 2`), flagging `SINGLE_RUN_NO_NOISE_ESTIMATE` when `N == 1`.
  - Apply ratchet gating (`known_floor`, `known_failure`) yielding `PASS`, `WARN`, or `BLOCK` without silently overwriting historical reports or mutating policy files.
  - Compute deterministic unit economics (`tokens_in`, `tokens_out`, `cached_tokens`, `cache_hit_ratio`, `usd_per_task`, `cost_per_successful_task`).
  - Enforce fail-closed `.sha256` verification over canonical UTF-8/LF bytes on Golden Datasets and prompt manifests before executing any run.
  - Ship CLI commands `evalgate verify-dataset`, `evalgate run --provider stub`, and `evalgate compare` with JSON and Markdown output and explicit exit codes.
- **STRICTLY DOES NOT DO (in Phase 1):**
  - No HTTP API, FastAPI, PostgreSQL, Alembic, Redis, background workers, or React dashboard.
  - No Docker images, Kubernetes manifests, Airflow DAGs, Kafka, or MLflow tracking server.
  - No live/paid LLM provider calls (only deterministic `--provider stub`).
  - No automatic LLM-as-judge calls (cross-family judge adapters start in Phase 3).
  - No empty placeholder directories or unused SDK dependencies (e.g., OpenTelemetry).

## 3. Dependencies & Anti-Over-Engineering
- **Runtime dependencies:** `None` (Python `stdlib` only — `[Approved]`).
- **Dev-only dependencies:** `pytest`, `pytest-cov`, `ruff`, `mypy`, `import-linter` (pinned via single `uv.lock`).
- **Explicitly deferred:** FastAPI, Postgres/Alembic, Redis/worker (`arq` preferred, ADR in Phase 3), MLflow, Prometheus/`promtool`, React/TS (`Node >=22 LTS` in Phase 5), Playwright/`axe-core`, `k6`. See ADR-0001 for exact promotion triggers.

## 4. Cost & Latency Budget
- **External API cost:** `$0.00` (100% offline, `HF_HUB_OFFLINE=1`, `--provider stub` only).
- **CLI execution target (`[Proposed]`):** `< 500 ms` total wall time on a 100-case synthetic dataset with `N=3` repeats on local CPU.
- **Peak memory target (`[Proposed]`):** `< 64 MB` RSS for 1,000 cases.
