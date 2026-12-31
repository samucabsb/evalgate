# Day 2 Validation Report — `2026-12-31`

This report records the first two `[Measured]` Day 2 runs executed against EvalGate `v1.1.0` (`c3f1282`). No Cloud Run deployment or human usability sessions have been executed yet.

---

## 1. `[Measured]` `k6 soak` (15 min) — Deterministic `StubProvider`

- **GitHub Actions Run:** [`52981916185`](https://github.com/samucabsb/evalgate/actions/runs/52981916185) (`perf-soak.yml`, `profile=soak`, `soak_duration=15m`, 5 VUs, total runtime `16m32s`)
- **Stack:** FastAPI (`create_runtime_app`) + PostgreSQL 17 + Redis 7 + `StubProvider` (zero paid LLM calls)
- **Total Requests:** `75,973` (`79.12 req/s`)
- **Completed Iterations:** `18,992` (`19.78/s`)
- **HTTP Error Rate (`http_req_failed`):** `0.00%` (`0 / 75,973`, threshold `< 1%`)
- **Checks (`checks_succeeded`):** `100.00%` (`75,968 / 75,968`)
- **Traffic:** `172 MB` received (`179 kB/s`), `21 MB` sent (`21 kB/s`)

| Metric | Value | Threshold |
| --- | ---: | --- |
| `http_req_duration` `min` | `1.43 ms` | — |
| `http_req_duration` `med` (`P50`) | `7.37 ms` | — |
| `http_req_duration` `avg` | `11.15 ms` | — |
| `http_req_duration` `P90` | `18.04 ms` | — |
| `http_req_duration` `P95` | `27.42 ms` | `< 1500 ms` (PASS) |
| `http_req_duration` `max` | `778.38 ms` | — |

> **Honest omission (`run 52981916185`):** `P99` and container RSS were **not collected** in this run. `perf-results/summary.json` failed to write (`permission denied`) because the non-root `grafana/k6` container lacked write permission to the runner-created directory; metrics above were extracted directly from the full console log. Fixed in `.github/workflows/perf-soak.yml` (`--user "$(id -u):$(id -g)"` and `--summary-trend-stats="avg,min,med,max,p(90),p(95),p(99)"`) for subsequent runs.

---

## 2. `[Measured]` Real Local LLM Dogfooding — Ollama (`qwen2.5vl:3b`)

- **Kit:** [`examples/rag_dogfood/`](../../examples/rag_dogfood/README.md) (`golden.jsonl`, 8 cases, SHA-256 `768b7d0287a098d06b58588a89b826c87c301b1839c46a928b6cbf2db9566a2e`)
- **Model:** `qwen2.5vl:3b` (`3.8B`, `Q4_K_M`, local CPU via `http://127.0.0.1:11434/v1`)
- **Execution:** `48/48` real HTTP completions succeeded (`repeats=3`, `seed=42`, total wall time `25m41s`)
- **Cost:** Actual billed spend on local Ollama = **`$0.00`**; modeled cost using `examples/rag_dogfood/pricing.json` (`$0.15/1M in`, `$0.075/1M cached`, `$0.60/1M out`) moved from `$0.000128/task` to `$0.000131/task`.

### Run Summary

| Run | `tokens_in` | `tokens_out` | `cached_tokens` (`cache_hit_ratio`) | Modeled `total_usd` (`USD/task`) | Global `P50` | Global `P95` | Per-Repeat `P95` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `ollama-v1` | `966` | `4,954` | `488` (`0.505176`) | `$0.003081` (`$0.000128`) | `37,971.31 ms` | `62,912.80 ms` | `[60,649.76, 62,912.80, 70,166.53] ms` |
| `ollama-v2` | `966` | `5,087` | `633` (`0.655280`) | `$0.003150` (`$0.000131`) | `35,723.12 ms` | `60,450.07 ms` | `[61,200.65, 60,450.07, 57,786.94] ms` |

### Ratchet Gate Comparison (`ollama-v1` vs `ollama-v2`)

- **Overall Gate Status:** **`BLOCK`** (`exit_code = 1`)
- **Cost Delta (`USD/task`):** `+$0.000003` (modeled) / `$0.00` (local billed)
- **Global Latency P95 Delta:** `-2,462.734500 ms`

| Metric | Baseline (`v1`) | Candidate (`v2`) | Delta | `noise_floor` | Comparison Verdict | Gate Finding |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| `generation_pass_rate` | `1.000000` | `1.000000` | `0.000000` | `0.000000` | `UNCHANGED` | `PASS` |
| `recall@5` | `0.250000` | `0.250000` | `0.000000` | `0.000000` | `UNCHANGED` | `PASS` |
| `mrr` | `0.250000` | `0.250000` | `0.000000` | `0.000000` | `UNCHANGED` | `PASS` |
| `context_precision` | `0.250000` | `0.250000` | `0.000000` | `0.000000` | `UNCHANGED` | `PASS` |
| `latency_p95_ms` | `64,576.362967` | `59,812.554967` | `-4,763.808000` | `4,758.384700` | `IMPROVED` | **`BLOCK`** (`> known_floor 30,000.000000`) |

### Real-World Findings Surfaced
1. **Retrieval/citation separation worked as designed:** `qwen2.5vl:3b` avoided all forbidden patterns (`generation_pass_rate = 1.000000`) yet only emitted literal `[doc-*]` citations on `2/8` cases (`recall@5 = mrr = context_precision = 0.250000`).
2. **Noise-floor gate realism:** `latency_p95_ms` dipped only `5.4 ms` past the measured repeat noise floor (`4,758.38 ms`) while still breaching `known_floor = 30,000 ms`, so the gate correctly exited `1` (`BLOCK`).
3. **Finding verdict preservation bug caught & fixed:** in `v1.1.0`, `src/evalgate/domain/gate.py` overwrote `GateFinding.verdict` with `REGRESSED` on `known_floor`/`threshold` breaches even when `comparison.verdict` was `IMPROVED`. Fixed in `v1.1.1` to preserve `comparison.verdict` without altering `ComparisonVerdict`.

---

## 3. Still Not `[Measured]`
- **Google Cloud Run (`southamerica-east1`):** OpenTofu `tofu apply`, live deployment, rollback drill, and live OTLP collector (e.g., Grafana Cloud Tempo).
- **Human usability sessions:** 3–5 real external users testing the dashboard and CLI.
- **`k6 soak` `P99` and container RSS.**
