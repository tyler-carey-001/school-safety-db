# School Safety DB: common tasks. `make help` lists them.
#
# Local targets use the sample DB (data/sample.db, built from
# fixtures/sample.sql), never a production database.

PY        ?= python3
SAMPLE_DB ?= data/sample.db
export DATABASE_URL ?= sqlite:///./$(SAMPLE_DB)

.DEFAULT_GOAL := help
.PHONY: help setup seed dev test lint format build up wait smoke e2e down logs clean

help: ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-8s %s\n", $$1, $$2}'

setup: ## Install Python (editable, with dev extras) and frontend deps
	$(PY) -m pip install -e ".[dev]"
	cd frontend && npm ci

seed: ## (Re)build the sample DB at $(SAMPLE_DB) from fixtures/sample.sql
	rm -f $(SAMPLE_DB) $(SAMPLE_DB)-wal $(SAMPLE_DB)-shm
	$(PY) -m school_safety_db seed-sample

dev: ## Run the API (:8001, reload) and the Vite dev server (:5173) on the sample DB
	@test -f $(SAMPLE_DB) || $(MAKE) seed
	@trap 'kill 0' EXIT; \
	$(PY) -m school_safety_db serve --port 8001 --reload & \
	(cd frontend && npm run dev) & \
	wait

test: ## Run Python (with coverage) and frontend tests
	$(PY) -m pytest tests/ -q --cov=school_safety_db --cov-report=term
	cd frontend && npm test

lint: ## ruff + ESLint + Prettier check + shell syntax
	$(PY) -m ruff check .
	$(PY) -m ruff format --check .
	cd frontend && npm run lint && npm run format:check
	bash -n scripts/deploy.sh scripts/smoke.sh

format: ## Auto-format Python and frontend code
	$(PY) -m ruff check --fix .
	$(PY) -m ruff format .
	cd frontend && npm run format

build: ## Build both Docker images (api, web)
	docker compose build

up: ## Build and start the full stack, then wait until it answers
	docker compose up -d --build
	@$(MAKE) --no-print-directory wait

wait: ## Wait until the running stack answers
	@echo "waiting for http://localhost:8080 ..."
	@for i in $$(seq 1 60); do \
	  curl -fsS -o /dev/null http://localhost:8080/api/stats && \
	  echo "ready: http://localhost:8080  (API docs: http://localhost:8001/docs)" && exit 0; \
	  sleep 1; \
	done; echo "stack did not become ready; try: make logs"; exit 1

smoke: ## Check the running stack (pages, 404s, JSON, API docs)
	bash scripts/smoke.sh http://localhost:8080 http://localhost:8001

e2e: ## Playwright smoke tests against the running stack (make up first)
	cd e2e && npm ci && npx playwright install chromium && npx playwright test

down: ## Stop the stack
	docker compose down

logs: ## Tail stack logs
	docker compose logs -f --tail=100

clean: ## Remove the sample DB and frontend build
	rm -rf $(SAMPLE_DB) $(SAMPLE_DB)-wal $(SAMPLE_DB)-shm frontend/dist
