.DEFAULT_GOAL := help
BACKEND := backend
UV := cd $(BACKEND) && uv run --project .

.PHONY: help db-up db-down install migrate migration seed remind api worker web test test-unit lint format typecheck fe-check e2e check backup restore-check load-test ai-eval

help: ## Show available commands
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-12s %s\n", $$1, $$2}'

db-up: ## Start Postgres 16 (Docker Compose) and wait until healthy
	docker compose up -d --wait postgres

db-down: ## Stop Postgres (data volume is kept)
	docker compose stop postgres

install: ## Install backend and frontend dependencies
	cd $(BACKEND) && uv sync
	cd frontend && pnpm install

migrate: ## Apply migrations to the development database
	$(UV) alembic upgrade head

seed: ## Load fictional demo data (safe to rerun; dev/test only)
	$(UV) python -m app.seed.demo

remind: ## Send due approval reminders / escalations now (the worker also does this every 15 min)
	$(UV) python -m app.modules.approvals.reminders

migration: ## Create a migration: make migration m="describe change"
	$(UV) alembic revision --autogenerate -m "$(m)"

api: ## Run the API with auto-reload on http://localhost:8000
	$(UV) uvicorn app.main:app --reload --port 8000

worker: ## Run the background worker (document extraction jobs)
	$(UV) python -m app.workers.runner

web: ## Run the frontend dev server on http://localhost:5173 (proxies /api to :8000)
	cd frontend && pnpm dev

test: ## Run all backend tests (requires db-up)
	$(UV) pytest

test-unit: ## Run tests that do not need the database
	$(UV) pytest -m "not db"

lint: ## Lint and check formatting
	$(UV) ruff check .
	$(UV) ruff format --check .

format: ## Auto-format and fix lint issues
	$(UV) ruff check --fix .
	$(UV) ruff format .

typecheck: ## Static type check
	$(UV) mypy

fe-check: ## Frontend typecheck, lint, unit tests, build
	cd frontend && pnpm typecheck && pnpm lint && pnpm test && pnpm build

e2e: ## Browser tests on a fresh construction_ops_e2e database (never the dev database)
	$(UV) python -m app.seed.e2e_reset
	cd frontend && pnpm e2e

ai-eval: ## Side-by-side: today's matching rules vs new rules tier vs rules + AI (no DB)
	$(UV) python -m app.ai.evaluation.side_by_side

check: lint typecheck test fe-check ## Everything CI runs

backup: ## Back up the dev database and local documents into backups/ (gitignored)
	./scripts/backup.sh

restore-check: ## Restore the newest backup into a scratch database and compare row counts
	./scripts/restore_check.sh
