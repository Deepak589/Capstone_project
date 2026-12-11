.PHONY: api embed web images install lint typecheck test test-unit test-integration test-smoke test-live cov check up down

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

api:                  ## FastAPI on :8000 (needs `make up` first)
	uv run uvicorn filingcheck.api.app:app --reload --port 8000

embed:                ## BGE-M3 embedding service on :8001 (then EMBED_URL=http://localhost:8001)
	uv run uvicorn filingcheck.api.embed_service:app --port 8001

images:               ## Docker images for k3s (TAG=0.1); see docs/deploy.md
	docker build --target api -t filingcheck/api:$(or $(TAG),0.1) .
	docker build --target embed -t filingcheck/embed:$(or $(TAG),0.1) .
	docker build -t filingcheck/web:$(or $(TAG),0.1) web

web:                  ## Next.js UI on :3001 (Langfuse owns :3000)
	cd web && npm run dev
