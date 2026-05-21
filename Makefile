SHELL := /usr/bin/env bash

COMPOSE_BIN ?= $(shell docker compose version >/dev/null 2>&1 && echo "docker compose" || echo "docker-compose")
COMPOSE ?= $(COMPOSE_BIN) -f infra/docker-compose.app.yml

.PHONY: infra-up infra-down api-dev web-dev worker test backend-test frontend-test lint backend-lint frontend-lint typecheck backend-typecheck frontend-typecheck format-check smoke doctor storage-audit openai-demo-env e2e-openai-demo demo-seed demo-analyze demo-status demo-report demo-bundle-build demo-bundle-restore

infra-up:
	./scripts/infra_up.sh

infra-down:
	$(COMPOSE) down

api-dev:
	./scripts/dev_api.sh

web-dev:
	./scripts/dev_web.sh

worker:
	./scripts/run_worker.sh

test:
	uv run --extra test pytest
	pnpm test

backend-test:
	uv run --extra test pytest

frontend-test:
	pnpm test

lint: backend-lint frontend-lint

backend-lint:
	uv run --extra dev ruff check src apps/api tests scripts

frontend-lint:
	pnpm lint

typecheck: backend-typecheck frontend-typecheck

backend-typecheck:
	uv run --extra dev mypy

frontend-typecheck:
	pnpm typecheck

format-check:
	pnpm format:check

smoke:
	./scripts/smoke.sh

doctor:
	./scripts/doctor.sh

storage-audit:
	set -a; [ ! -f .harnessgraph-dev.env ] || . ./.harnessgraph-dev.env; set +a; uv run harnessgraph storage audit

openai-demo-env:
	./scripts/use_openai_models.sh

e2e-openai-demo:
	./scripts/e2e_openai_demo.sh

demo-seed:
	./scripts/seed_demo_repos.sh

demo-analyze:
	./scripts/demo_analyze.sh

demo-status:
	./scripts/demo_status.sh

demo-report:
	./scripts/demo_report.sh

demo-bundle-build:
	./scripts/demo_bundle_build.sh

demo-bundle-restore:
	@test -n "$(BUNDLE)" || (echo "Usage: make demo-bundle-restore BUNDLE=dist/demo-bundle.tar.gz" >&2; exit 2)
	./scripts/demo_bundle_restore.sh --confirm "$(BUNDLE)"
