.PHONY: install test lint loadtest pii-eval serve

install:
	pip install -e ".[dev]"

test:
	pytest

lint:
	ruff check . && ruff format --check .

loadtest:
	python benchmarks/loadtest.py --out docs

pii-eval:
	python benchmarks/pii_eval.py

serve:
	llm-gateway serve
