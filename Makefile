.PHONY: install dev dev-api dev-web test lint migrate down

install:
	uv sync --all-packages
	pnpm install

dev:
	docker-compose up -d
	@echo "Starting api on :8000 and web on :3000 in parallel — Ctrl+C to stop"
	( cd apps/api && uv run uvicorn app.main:app --reload --port 8000 ) & \
	( pnpm --filter web dev ) & \
	wait

dev-api:
	cd apps/api && uv run uvicorn app.main:app --reload --port 8000

dev-web:
	pnpm --filter web dev

test:
	uv run pytest
	pnpm --filter web test

lint:
	uvx ruff check .
	pnpm --filter web lint

migrate:
	cd apps/api && uv run alembic upgrade head

down:
	docker-compose down
