# Tasks (TDD: RED -> GREEN -> REFACTOR): Phase 1 — EvalGate Core & CLI

> Execute **one slice at a time**. Every PR stays small (`<= 400-500` useful LOC, `<= 10` code files) and strictly follows `RED -> GREEN -> REFACTOR`. Never weaken or delete a test to make CI pass.

## Slice 0 — Repository Bootstrap (`main` initial commit only)
- [x] **0.1** Initialize Git (`main`), attach `origin`, add `.gitattributes` (LF/UTF-8), `.python-version` (`3.12`), `.gitignore`, `LICENSE` (MIT), `AGENTS.md` (`< 60` lines), `CLAUDE.md`, `.pre-commit-config.yaml`, `pyproject.toml`, `Makefile`, `.github/pull_request_template.md`, `specs/*`, and `README.md` (honest T1 scope).
- [x] **0.2** Configure `.github/workflows/ci.yml` with verified 40-char SHA-pinned Actions (`permissions: contents: read`, Python `3.12`/`3.13`, `HF_HUB_OFFLINE=1`, `uv sync --frozen`, `ruff`, `mypy --strict`, `import-linter`, `pytest --cov-fail-under=85`, SHA-256-verified `gitleaks`, repo hygiene check).

## Slice 1 — Domain Models & Economics (`feat/domain-economics`)
- [x] **1.1** `[RED]` Tests for frozen domain models (UTC datetimes, finite non-negative `Decimal`, `bool`-safe int checks, `cached_tokens <= tokens_in`, regex length cap `<= 200`, SHA-256 hex check, enums) and `Decimal` unit economics (`cost_per_successful_task=None` on 0 successes, `cache_hit_ratio=0` on 0 input tokens, `ROUND_HALF_UP` 6dp string JSON serialization).
- [x] **1.2** `[GREEN]` Implement `src/evalgate/domain/models.py`, `src/evalgate/domain/economics.py`, and re-exports in `src/evalgate/domain/__init__.py` (`stdlib` only).
- [x] **1.3** `[REFACTOR]` Verify `ruff`, `mypy --strict`, `import-linter`, `pytest`, smoke `--no-dev`, `gitleaks`, and LOC budgets; open PR #1.

## Slice 2 — Retrieval & Deterministic Generation Metrics (`feat/domain-metrics`)
- [x] **2.1** `[RED]` Tests for `Recall@k`, `MRR`, `Context Precision` (`Precision@k`), duplicate deduplication + `duplicate_count` (`G-04`), empty `relevant_doc_ids`, JSON schema validation, regex/negation assertions (`<= 200` char pattern, `<= 100 KB` input), and literal citation allowlist checks.
- [x] **2.2** `[GREEN]` Implement `src/evalgate/domain/metrics.py`.
- [x] **2.3** `[REFACTOR]` Confirm edge cases & zero dead code; open PR #2.

## Slice 3 — Noise Floor & Ratchet Gate (`feat/domain-gate`)
- [x] **3.1** `[RED]` Tests for noise floor (`half_range` in `Decimal` for `N >= 2`, `None` + `SINGLE_RUN_NO_NOISE_ESTIMATE` for `N == 1`, delta within noise -> `INCONCLUSIVE_WITHIN_NOISE`) and ratchet policy (`known_floor`, `known_failure`, `RESOLVED_KNOWN_FAILURE`, new regression -> `BLOCK`, `PASS`/`WARN`/`BLOCK`).
- [x] **3.2** `[GREEN]` Implement `src/evalgate/domain/statistics.py` and `src/evalgate/domain/gate.py`.
- [x] **3.3** `[REFACTOR]` Check determinism and branch coverage; open PR #3.

## Slice 4 — Integrity Verification & Stub Provider (`feat/infra-integrity-stub`)
- [x] **4.1** `[RED]` Tests for canonical UTF-8/LF `.sha256` sidecar verification (valid, CRLF-normalized match, tampered byte, missing sidecar, path traversal, symlink escape, oversized file, bad UTF-8, invalid JSONL line) and seeded `StubProvider` determinism (repeatability + latency/error simulation).
- [x] **4.2** `[GREEN]` Implement `application/ports.py`, `infrastructure/integrity.py`, and `infrastructure/stub_provider.py`.
- [x] **4.3** `[REFACTOR]` Verify no `infrastructure` import leaks into `domain/` or `application/`; open PR #4.

## Slice 5 — Use Cases, CLI, Reporting & Synthetic Fixture (`feat/app-use-cases`)
- [x] **5.1** `[RED]` Integration tests for `evalgate verify-dataset`, `evalgate run --provider stub`, and `evalgate compare` (JSON & Markdown output, exit codes `0`/`1`, dataset mismatch blocked unless `--allow-dataset-mismatch`, refuse overwriting existing report, tiny synthetic fixture `< 10 KB`).
- [x] **5.2** `[GREEN]` Implement `application/use_cases.py`, `infrastructure/reporting.py`, thin `cli.py`, add `[project.scripts]` entrypoint, and add `evalgate.cli` to `import-linter` layers.
- [x] **5.3** `[REFACTOR/PERF]` Add smoke timing assertion (`100 cases x N=3 < 500 ms`), run full checks, update `README.md` to match actual CLI `--help` output; open PR #6.

## Verification Gate (End of Phase 1)
- [x] Run full check suite + `gitleaks` after final edit and record real output.
- [x] Document explicitly: (1) what still feels fragile, (2) what could not be verified yet.
- [ ] Human review & approval before proposing Phase 2 (`specs/phase2-spec.md`).
