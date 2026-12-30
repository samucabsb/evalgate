# Spec: Phase 1 — Deterministic Evaluation Core & CLI

- **Status:** `Approved` (`[Approved]`) — design decisions `G-01`..`G-08` frozen
- **Tier:** `T1`
- **Python:** `>=3.12,<3.14` (CI matrix: `3.12` and `3.13`)
- **Language:** English (single source of truth for repository artifacts)

## Terminology & Domain Values
- `GateStatus`: `PASS | WARN | BLOCK`
- `ComparisonVerdict`: `IMPROVED | REGRESSED | UNCHANGED | INCONCLUSIVE_WITHIN_NOISE | SINGLE_RUN_NO_NOISE_ESTIMATE | RESOLVED_KNOWN_FAILURE`
- `RatchetRule`: `known_floor` (minimum measured floor to prevent silent drop) and `known_failure` (tracked known limitation that warns instead of blocking unless it drops below `known_floor`).
- Money & serialized metrics (`G-07`): `Decimal` only (never `float`). Always serialize `Decimal` values in JSON as strings with 6 decimal places rounded with `ROUND_HALF_UP` (e.g., `"0.001234"`).
- Datetimes: strictly UTC-aware (`timezone.utc`). Naive datetimes are rejected.
- Canonical text & `.sha256` policy (Windows ↔ Linux CI): all text files written by EvalGate use UTF-8 without BOM and LF (`\n`) line endings. `.sha256` verification computes SHA-256 over canonical LF UTF-8 bytes so checksums match identically across Windows and Ubuntu CI (`.gitattributes` enforces `eol=lf`).

## Frozen Design Decisions (`G-01`..`G-08`, `[Approved]`)
- **G-01 (Noise floor):** For `N >= 2`, compute `half_range = (max(samples) - min(samples)) / Decimal("2")` in `Decimal`. For `N == 1`, set `noise_floor = None` and emit `SINGLE_RUN_NO_NOISE_ESTIMATE` (never pretend noise is `0`).
- **G-02 (Dataset mismatch):** `compare` blocks by default (exit `1`) when `baseline.dataset_sha256 != candidate.dataset_sha256`. Allow override only with explicit `--allow-dataset-mismatch`, emitting `WARN` and both SHA-256 hashes in the output.
- **G-03 (Resolved `known_failure`):** When a case listed in `known_failure` passes in the candidate run, report `RESOLVED_KNOWN_FAILURE` in JSON/Markdown. Never auto-edit the policy file.
- **G-04 (Duplicate retrieved IDs):** Deduplicate `retrieved_doc_ids` preserving first occurrence before scoring retrieval metrics, and record `duplicate_count` as informational metadata.
- **G-05 (`Context Precision`):** Explicitly defined as **`Precision@k`** = `hits_in_top_k / min(k, len(deduped_top_k))` (since `MRR` already captures rank ordering).
- **G-06 (ReDoS guardrails):** Use Python `stdlib` `re` in Phase 1 with strict caps: pattern length `<= 200` chars, input text length `<= 100 KB` (`102_400` bytes). Track `google-re2` as a Phase 2 trigger when accepting external regexes via API.
- **G-07 (`Decimal` JSON format):** Serialize every `Decimal` as a 6-decimal string (`ROUND_HALF_UP`).
- **G-08 (`run` vs `compare`):** `evalgate run` validates integrity/schema and writes an immutable run artifact; `evalgate compare` applies the ratchet gate and decides exit code `0`/`1`.

## Functional Requirements & Acceptance Criteria

### RF-01 — Fail-Closed Integrity Verification (`verify-dataset`)
- **Given** a Golden Dataset JSONL file, a prompt manifest JSON file, and corresponding `.sha256` sidecar files
- **When** the user runs `evalgate verify-dataset --dataset <path> --manifest <path>`
- **Then** it verifies no path traversal/symlink escapes the working root, computes SHA-256 over canonical UTF-8/LF bytes, checks strict equality with `hmac.compare_digest`, and exits `0` only if every checksum matches; otherwise it emits a structured error and exits `1`.

### RF-02 — Separate Retrieval Metrics
- **Given** an `EvalCase` with `relevant_doc_ids: tuple[str, ...]` and retrieved IDs `retrieved_doc_ids: tuple[str, ...]`
- **When** `compute_retrieval_metrics(case, retrieved_doc_ids, k=5)` runs
- **Then** it deduplicates IDs preserving first occurrence (`duplicate_count` recorded), computes `Recall@k`, `MRR`, and `Context Precision` (`Precision@k`), and returns `None` for scores when `relevant_doc_ids` is empty (excluded from averages).

### RF-03 — Deterministic Generation Checks (Schema, Regex/Negation, Citations)
- **Given** a candidate output string, an optional expected JSON key/type contract, optional required/forbidden regex patterns (each `<= 200` chars; input `<= 100 KB`), and an allowlist of `evidence_ids`
- **When** `evaluate_deterministic_checks(...)` runs
- **Then** it returns structured per-check pass/fail results for: (a) JSON parsing and declared key/type conformance, (b) required patterns matching and forbidden patterns not matching (including negation cases), and (c) every emitted `citation_id` existing literally in the evidence allowlist.

### RF-04 — Unit Economics (`Decimal` Precision)
- **Given** per-case token counts (`tokens_in`, `tokens_out`, `cached_tokens`), `PricingTable` (non-negative finite `Decimal` rates per 1M tokens), and task success boolean
- **When** `compute_cost_report(tasks, pricing)` runs
- **Then** it computes exact unrounded per-task costs (`uncached_in = tokens_in - cached_tokens`), sums them cleanly, and returns quantized `Decimal` values (`ROUND_HALF_UP`, 6dp) for `total_usd`, `usd_per_task`, `cache_hit_ratio` (`0` if `tokens_in == 0`), and `cost_per_successful_task` (`None` when `succeeded_tasks == 0` — never `ZeroDivisionError` or fake `0`).

### RF-05 — Noise Floor & Repeat Variance
- **Given** `baseline` and `candidate` runs executed `N >= 1` times with `temperature=0` and fixed `seed`
- **When** `compute_noise_floor(samples)` and `compare_metric(baseline_samples, candidate_samples, higher_is_better)` run
- **Then** for `N == 1`, verdict includes `SINGLE_RUN_NO_NOISE_ESTIMATE` with `noise_floor = None`; for `N >= 2`, `noise_floor = (max - min) / 2` in `Decimal`, and if `abs(delta) <= noise_floor`, verdict is `INCONCLUSIVE_WITHIN_NOISE` (never `IMPROVED`).

### RF-06 — Ratchet Gate (`known_floor` / `known_failure`)
- **Given** a `RatchetPolicy` with `thresholds`, `known_floor`, and `known_failure` entries
- **When** `evaluate_gate(comparison, policy)` runs
- **Then**:
  - Any new regression below threshold or below `known_floor` yields `BLOCK` (exit `1`).
  - A case in `known_failure` that still fails but remains `>= known_floor` yields `WARN` (exit `0`, or `1` with `--strict-warn`).
  - A case in `known_failure` that now passes yields `RESOLVED_KNOWN_FAILURE` (policy file is untouched).
  - A metric delta within the noise floor yields `INCONCLUSIVE_WITHIN_NOISE`.
  - All checks passing with no violations yields `PASS` (exit `0`).

### RF-07 — Deterministic Stub Execution (`evalgate run --provider stub`)
- **Given** a verified dataset, manifest, output directory, and `--repeats N` (`N >= 1`)
- **When** `evalgate run --provider stub --dataset <p> --manifest <m> --out <dir> --repeats N` runs
- **Then** it executes offline using a seeded stub provider, writes immutable UTF-8/LF JSON + Markdown reports, refuses to overwrite existing files, and exits `0` on successful generation or `1` on validation/integrity error.

### RF-08 — Run Comparison & Reporting (`evalgate compare`)
- **Given** `--baseline`, `--candidate`, optional `--policy`, optional `--allow-dataset-mismatch`, optional `--strict-warn`, and `--format json|markdown`
- **When** `evalgate compare` runs
- **Then** it checks dataset SHA-256 equality (fail-closed unless `--allow-dataset-mismatch`), outputs JSON (6dp `Decimal` strings) or PR-ready Markdown with retrieval vs. generation breakdown, cost/latency deltas, noise floor status, and ratchet verdict, and exits `0` (`PASS`/`WARN`) or `1` (`BLOCK`).

### Edge Cases & Failure Modes (Mandatory)
- **Empty dataset / empty `tasks`:** raise `DomainValidationError` / exit `1`.
- **Missing or corrupted `.sha256` sidecar:** exit `1` (fail-closed).
- **Path traversal / symlink escaping root:** reject with explicit error, exit `1`.
- **File size limit (anti-OOM):** reject dataset/manifest files exceeding configurable cap (default `10 MB`).
- **Invalid JSONL line:** report exact 1-based line number and exit `1`.
- **Negative tokens, `bool` passed as `int`, or `cached_tokens > tokens_in`:** raise `DomainValidationError`.
- **Zero successful tasks:** `cost_per_successful_task` is `None` (`"N/A"` in Markdown).
- **Empty `relevant_doc_ids`:** retrieval metrics return `None`.
- **Existing report file at `--out`:** refuse to overwrite (`FileExistsError` -> exit `1`).
- **Pattern > 200 chars or input > 100 KB (`G-06`):** reject with explicit validation error.
- **Non-UTF-8 files:** fail cleanly on `UnicodeDecodeError`.
- **Silent exceptions:** forbidden (`ruff S110`/`BLE001`).

## Non-Functional Requirements
- **Architecture:** `import-linter` enforces `cli -> infrastructure -> application -> domain` (`domain` = `stdlib` only).
- **Type safety:** `mypy --strict` across `src/` and `tests/`.
- **Coverage floor:** `pytest --cov-fail-under=85` (meaningful regression coverage, no gaming).
- **Performance (`[Proposed]`):** 100 cases x `N=3` repeats `< 500 ms` locally.
- **Security & Supply Chain:** single `uv.lock`, `gitleaks` (pre-commit + SHA-256-verified binary in CI), Actions pinned to verified 40-hex SHAs, `permissions: contents: read`, zero files `> 1 MB`, offline CI (`HF_HUB_OFFLINE=1`).
- **File size discipline:** target `<= 300-350` LOC per module, `__init__.py <= 50` LOC.
