.PHONY: lint arch test check clean

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy src tests

arch:
	uv run lint-imports

test:
	HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 uv run pytest

check: lint arch test

clean:
	rm -rf .pytest_cache .mypy_cache .ruff_cache dist build .coverage htmlcov
