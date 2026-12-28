SHELL := /bin/bash
.DEFAULT_GOAL := dev

VENV ?= .venv

.PHONY: dev backend frontend help

dev: ## Start both services; Ctrl+C stops both
	@set -m; \
	cleanup() { \
		trap - EXIT INT TERM; \
		for pid in $$backend_pid $$frontend_pid; do \
			kill -TERM -- -$$pid 2>/dev/null || true; \
			kill -CONT -- -$$pid 2>/dev/null || true; \
		done; \
		wait 2>/dev/null || true; \
	}; \
	trap cleanup EXIT; \
	trap 'exit 130' INT; \
	trap 'exit 143' TERM; \
	$(MAKE) --no-print-directory backend </dev/null & backend_pid=$$!; \
	$(MAKE) --no-print-directory frontend </dev/null & frontend_pid=$$!; \
	while kill -0 $$backend_pid 2>/dev/null && kill -0 $$frontend_pid 2>/dev/null; do sleep 1; done; \
	if ! kill -0 $$backend_pid 2>/dev/null; then wait $$backend_pid; else wait $$frontend_pid; fi

backend: ## Start FastAPI on http://127.0.0.1:8000 and load .env
	@test -x "$(VENV)/bin/python" || { echo "Missing virtual environment. Follow the README setup instructions."; exit 1; }
	@set -e; \
	if [ -f .env ]; then set -a; source .env; set +a; fi; \
	exec env PYTHONPATH=backend "$(VENV)/bin/python" -m uvicorn clipper.main:app --host 127.0.0.1 --port 8000 --reload

frontend: ## Start Vite on http://127.0.0.1:5173
	@test -d frontend/node_modules || { echo "Missing frontend dependencies. Run: cd frontend && npm ci"; exit 1; }
	@cd frontend && exec npm run dev -- --host 127.0.0.1 --port 5173 --strictPort

help: ## Show available commands
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z_-]+:.*## / {printf "  make %-10s %s\n", $$1, $$2}' $(MAKEFILE_LIST)
