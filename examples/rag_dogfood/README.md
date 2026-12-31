# RAG Dogfooding Example (`examples/rag_dogfood`)

This MIT-licensed 8-case kit lets you verify EvalGate both **offline in CI** (`--provider stub`) and against a **real local LLM** via Ollama (`--provider openai-compat`, loopback `http://127.0.0.1:11434/v1`).

## 1. Verify Canonical Checksums (UTF-8 / LF)
```bash
uv run evalgate verify-dataset \
  --root examples/rag_dogfood \
  --dataset golden.jsonl \
  --manifest manifest_v1.json
```

## 2. Offline CI Smoke (`stub`, Zero Cost)
```bash
uv run evalgate run --provider stub \
  --root examples/rag_dogfood \
  --dataset golden.jsonl \
  --manifest manifest_v1.json \
  --out ./out-dogfood \
  --run-id stub-base \
  --repeats 2 \
  --seed 42
```

## 3. Real Local LLM Evaluation (Ollama, `repeats=3` Noise Floor)
```bash
# Ensure Ollama is running locally with e.g. `ollama pull llama3.2:3b`
uv run evalgate run --provider openai-compat \
  --base-url http://127.0.0.1:11434/v1 \
  --model llama3.2:3b \
  --root examples/rag_dogfood \
  --dataset golden.jsonl \
  --manifest manifest_v1.json \
  --out ./out-dogfood \
  --run-id ollama-v1 \
  --repeats 3 \
  --seed 42 \
  --pricing examples/rag_dogfood/pricing.json

uv run evalgate run --provider openai-compat \
  --base-url http://127.0.0.1:11434/v1 \
  --model llama3.2:3b \
  --root examples/rag_dogfood \
  --dataset golden.jsonl \
  --manifest manifest_v2.json \
  --out ./out-dogfood \
  --run-id ollama-v2 \
  --repeats 3 \
  --seed 42 \
  --pricing examples/rag_dogfood/pricing.json

uv run evalgate compare \
  --baseline ./out-dogfood/ollama-v1.json \
  --candidate ./out-dogfood/ollama-v2.json \
  --policy examples/rag_dogfood/policy.json \
  --format markdown
```

> **Note on external providers:** any non-loopback `--base-url` requires `https://`, `EVALGATE_ALLOW_EXTERNAL_PROVIDER=1`, and `--zdr-confirmed` outside `APP_ENV=local`.
