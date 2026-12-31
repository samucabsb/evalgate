# Tutorial: Quickstart

Run EvalGate offline first, then launch the full local API, worker, PostgreSQL 17, Redis 7, and web dashboard.

## 1. Offline CLI Evaluation (Zero Cost)

```bash
uv sync --frozen --group dev

uv run evalgate verify-dataset \
  --root tests/fixtures/minimal_golden \
  --dataset golden.jsonl \
  --manifest manifest.json

uv run evalgate run --provider stub \
  --root tests/fixtures/minimal_golden \
  --dataset golden.jsonl \
  --manifest manifest.json \
  --out ./out \
  --run-id baseline \
  --repeats 3 \
  --seed 42 \
  --k 5

uv run evalgate compare \
  --baseline ./out/baseline.json \
  --candidate ./out/baseline.json \
  --policy tests/fixtures/minimal_golden/policy.json \
  --format markdown
```

## 2. Full Local Stack (API + Worker + Web Dashboard)

```bash
docker compose up -d postgres redis
export EVALGATE_DATABASE_URL="postgresql+psycopg://evalgate:evalgate@127.0.0.1:5432/evalgate"
export EVALGATE_REDIS_URL="redis://127.0.0.1:6379/0"
export APP_ENV=local

uv run alembic upgrade head
uv run uvicorn evalgate.api:create_runtime_app --factory --host 127.0.0.1 --port 8080
```

In a second terminal, start the async outbox worker:

```bash
uv run arq evalgate.worker.WorkerSettings
```

In a third terminal, launch the React/TypeScript dashboard:

```bash
cd apps/web
npm ci
npm run dev
```

Open the local Vite URL, create a workspace, add a project, create a golden dataset, run two evaluations, and open **Compare** to inspect retrieval vs. generation metrics and noise-floor badges.
