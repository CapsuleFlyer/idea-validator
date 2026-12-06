# Short names for the commands you will run all day.
SHA := $(shell git rev-parse --short HEAD 2>/dev/null || echo dev)
SERVICES := gateway orchestrator kb agents scorer verdict critic toolgate agentops scouts
VENV ?= .venv

.PHONY: venv test lint up down images seed-cards kind-up deploy status undo
venv:        ## create a venv with every service's dependencies
	python3 -m venv $(VENV) && $(VENV)/bin/pip install -q -e libs/common pytest pytest-asyncio ruff mypy \
	  uvicorn pydantic-settings PyYAML sqlalchemy alembic redis chromadb-client==1.0.12 posthog==5.4.0
test:        ## all unit + end-to-end tests (no Docker, no network, no model)
	PATH=$(abspath $(VENV))/bin:$$PATH ./scripts/test_all.sh
lint:
	$(VENV)/bin/ruff check libs services jobs scripts
up:          ## local development stack
	docker compose up --build
down:
	docker compose down
images:      ## one image per module, tagged by commit SHA (never only :latest)
	for s in $(SERVICES); do docker build -f services/$$s/Dockerfile -t idea-validator/$$s:$(SHA) . || exit 1; done
	docker build -f services/ui/Dockerfile -t idea-validator/ui:$(SHA) .
	docker build -f jobs/evaluation/Dockerfile -t idea-validator/eval:$(SHA) .
seed-cards:
	python3 scripts/make_seed_cards.py
kind-up:     ## local cluster whose network plugin ENFORCES NetworkPolicy (see docs/RUNBOOK.md)
	kind create cluster --config k8s/kind-config.yaml
deploy:
	kubectl apply -k k8s/overlays/dev
status:
	kubectl get pods,svc -n idea-validator
undo:        ## rollback demo
	kubectl rollout undo deploy/gateway -n idea-validator
