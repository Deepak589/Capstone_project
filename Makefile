.PHONY: install lint typecheck test test-unit test-integration test-smoke test-live cov check up down

install:
	uv sync

lint:
	uv run ruff check . && uv run ruff format --check .

typecheck:
	uv run mypy filingcheck

test-unit:
	uv run pytest -m "unit and not live"

test-integration:
	uv run pytest -m "integration and not live"

test-smoke:
	uv run pytest -m "smoke and not live"

test-live:            ## real SEC / Anthropic calls; costs money, run by hand
	uv run pytest -m live

test: test-unit test-integration test-smoke

cov:
	uv run pytest --cov=filingcheck --cov-report=term-missing --cov-fail-under=85

check: lint typecheck cov   ## run before every commit; same as CI

up:
	docker compose up -d

down:
	docker compose down
