# Proposal: Phase 3 — Async Outbox, Redis Rate Limit, OTel Traces, Webhooks & Judge (`T3+`)

- **Status:** `Approved`
- **Tier:** `T3+`

## In Scope (`DOES`)
1. **Distributed rate limiting (`redis>=5.2,<6`):** shared Redis Lua fixed-window limiter with `Q3-1` fail-closed `503` on `/v1/auth/*` and LRU fallback + warning log elsewhere.
2. **OTel-compatible trace ingestion (`POST /v1/traces`):** allowlist + PII/secret scrubbing before persistence, mandatory `Idempotency-Key` (`201` / `200` replay / `409` conflict), composite FK anti-IDOR.
3. **Transactional Outbox + `arq` worker (`arq>=0.28,<0.29`):** append-only migration `0002`, `FOR UPDATE SKIP LOCKED` claim, `locked_until` lease reclaim (`G3-03`), exponential backoff retries, `dead_letter`, per-target circuit breaker, and `POST /v1/runs/async` (`202`).
4. **Cross-family judge & provider adapters:** deterministic-first routing, `same_family_warning`, `shadow` mode, fail-closed ZDR (`Q3-5`), and `max_input_tokens` / `max_output_tokens` caps.
5. **GitHub PR webhook & reporter (`httpx>=0.28`):** `GITHUB_WEBHOOK_SECRET` HMAC-SHA256 verification, `UNIQUE(repo_full_name)` hijacking guard, `X-GitHub-Delivery` idempotency, fork PR guard (`ignored_fork`), and safe PR comment formatter/reporter.
6. **CLI `--pricing` & `--k`:** strict JSON `Decimal` pricing loader (`PricingTable`) and configurable retrieval cutoff `k`.

## Out of Scope (`DOES NOT`)
- MLflow tracking/registry, aggregated drift (`PSI`), OTLP exporter SDK, Prometheus/`promtool` (Phase 4).
- React + TypeScript dashboard `apps/web` (Phase 5).
- `k6` load/spike/soak tests, Cloud Run production deploy, and backup/rollback drills (Phase 6).
- Storing raw prompts, completions, emails, bearer tokens, or API keys in trace rows.
- Running paid LLM API calls in CI.
