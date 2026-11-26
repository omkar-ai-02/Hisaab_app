# ════════════════════════════════════════════════════════════════════════════
# Hisaab — Makefile
# Usage: make <target>
# ════════════════════════════════════════════════════════════════════════════

.PHONY: help setup dev dev-api dev-agent dev-web test test-api test-agent test-unit \
        lint format build push-db ingest-kb clean

PYTHON   ?= python3
PIP      ?= pip
COMPOSE  ?= docker compose

help:          ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*##' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*##"}{printf "  \033[36m%-20s\033[0m %s\n",$$1,$$2}'

setup:         ## Create per-service Python 3.13 venvs and install dependencies
	python -m venv services/api/.venv
	services/api/.venv/bin/python -m pip install -r services/api/requirements.txt || services/api/.venv/Scripts/python.exe -m pip install -r services/api/requirements.txt
	python -m venv services/agent/.venv
	services/agent/.venv/bin/python -m pip install -r services/agent/requirements.txt || services/agent/.venv/Scripts/python.exe -m pip install -r services/agent/requirements.txt

# ── Dev servers ──────────────────────────────────────────────────────────
dev:           ## Start all services via docker-compose
	$(COMPOSE) up --build

dev-api:       ## Run FastAPI locally (reload)
	cd services/api && python -m uvicorn app.main:app --reload --port 8000

dev-agent:     ## Run LiveKit agent locally (dev mode)
	cd services/agent && $(PYTHON) -m agent.worker dev

dev-web:       ## Run Vite dev server
	cd apps/web && pnpm dev

# ── Testing ──────────────────────────────────────────────────────────────
test:          ## Run all tests
	$(MAKE) test-api
	$(MAKE) test-agent

test-api:      ## Run FastAPI tests
	cd services/api && pytest tests/ -v --tb=short

test-agent:    ## Run agent tests
	cd services/agent && pytest tests/ -v --tb=short

test-unit:     ## Run unit tests (number parser, fuzzy match, dues)
	cd services/agent && pytest tests/test_number_parser.py tests/test_fuzzy_match.py -v

test-eval:     ## Run Phase 7 evaluation suite
	cd tests/eval && $(PYTHON) run_eval.py

# ── Code quality ─────────────────────────────────────────────────────────
lint:          ## Lint all Python with ruff
	ruff check services/ packages/ tests/ kb/

format:        ## Format all Python with ruff
	ruff format services/ packages/ tests/ kb/

typecheck:     ## Type-check with mypy
	mypy services/ packages/ --ignore-missing-imports

# ── Database ─────────────────────────────────────────────────────────────
push-db:       ## Apply Supabase migrations (requires supabase CLI)
	supabase db push

reset-db:      ## Reset local Supabase DB
	supabase db reset

seed-db:       ## Load demo seed data
	supabase db seed --db-url $$DATABASE_URL infra/supabase/seed.sql

# ── Knowledge Base ────────────────────────────────────────────────────────
ingest-kb:     ## Ingest KB docs into pgvector
	$(PYTHON) kb/ingest.py

# ── Build ────────────────────────────────────────────────────────────────
build:         ## Build Docker images
	$(COMPOSE) build

build-web:     ## Build Vite PWA
	cd apps/web && pnpm build

# ── Cleanup ──────────────────────────────────────────────────────────────
clean:         ## Remove caches and build artifacts
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null; true
	find . -type d -name .pytest_cache -exec rm -rf {} + 2>/dev/null; true
	find . -type d -name .ruff_cache -exec rm -rf {} + 2>/dev/null; true
	find . -type d -name dist -not -path "*/node_modules/*" -exec rm -rf {} + 2>/dev/null; true
	find . -name "*.pyc" -delete 2>/dev/null; true
