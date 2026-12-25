# KnowledgeOS developer commands. Requires: docker, uv (python -m uv), node 22+.
UV ?= python -m uv
API := apps/api
WEB := apps/web

.PHONY: help up down logs build infra migrate api worker test-api lint-api test-web lint-web e2e eval smoke fmt clean

help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  %-12s %s\n", $$1, $$2}'

build: ## Build all images
	docker compose build

up: build ## Start the full stack (http://localhost:3000, API :8000)
	docker compose up -d

down: ## Stop the stack (keeps volumes)
	docker compose down

logs: ## Tail logs
	docker compose logs -f --tail=100

infra: ## Start only postgres/redis/s3 (for host-side development)
	docker compose up -d postgres redis s3

migrate: ## Apply migrations (host)
	cd $(API) && $(UV) run alembic upgrade head

api: ## Run the API on the host with reload
	cd $(API) && $(UV) run uvicorn app.main:app --reload --port 8000

worker: ## Run a Celery worker on the host
	cd $(API) && $(UV) run celery -A app.worker.celery_app worker -Q default,ingestion,agents,evals --loglevel=INFO --pool=solo

test-api: ## Backend tests (needs `make infra`; uses the knowledgeos_test DB)
	cd $(API) && MIGRATION_DATABASE_URL=postgresql+asyncpg://knowledgeos:knowledgeos@127.0.0.1:5433/knowledgeos_test $(UV) run alembic upgrade head
	cd $(API) && $(UV) run pytest --cov=app --cov-report=term-missing

lint-api: ## ruff + mypy + import contracts
	cd $(API) && $(UV) run ruff check . && $(UV) run ruff format --check . && $(UV) run mypy app && $(UV) run lint-imports

test-web: ## Frontend unit tests, type check, lint, build
	cd $(WEB) && npm run lint && npm run typecheck && npm test && npm run build

e2e: ## Playwright end-to-end tests against the running stack (AI_PROVIDER=fake)
	cd $(WEB) && npx playwright test

eval: ## Retrieval/answer regression gate (fake provider unless OPENAI_API_KEY is set)
	cd $(API) && $(UV) run python -m app.evals run --dataset evals/datasets/retrieval_eval.json --corpus evals/datasets/corpus --out eval-report.json

smoke: ## End-to-end smoke test against the running stack
	cd $(API) && $(UV) run python ../../scripts/smoke.py

fmt: ## Format code
	cd $(API) && $(UV) run ruff format . && $(UV) run ruff check --fix .
	cd $(WEB) && npx prettier --write src

clean: ## Remove containers AND volumes (destroys data)
	docker compose down -v
