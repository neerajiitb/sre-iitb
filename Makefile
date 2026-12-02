# One-word commands for the capstone demo.
PY := .venv/bin/python
COMPOSE := docker compose -f demo/docker-compose.yml

.PHONY: setup demo agent fault reset test eval lint down

setup:            ## create venv + install agent deps
	python3.12 -m venv .venv
	.venv/bin/pip install -q -r requirements.txt
	@test -f properties.env || (cp properties.env.example properties.env && echo "Created properties.env - paste your keys into it")

demo:             ## start the demo shop + observability stack
	$(COMPOSE) up -d --build
	@echo "Shop http://localhost:8080  Grafana http://localhost:3000  Prometheus :9090  Jaeger :16686  Alertmanager :9093"

agent:            ## run the agent webhook server (self-check first)
	$(PY) -m agent.app --serve

fault:            ## inject a fault: make fault F=payment-5xx
	bash demo/inject_fault.sh $(F)

reset:            ## revert all injected faults
	bash demo/reset.sh

test:
	$(PY) -m pytest -q

lint:
	.venv/bin/ruff check agent tests eval

eval:             ## offline eval on recorded fixtures (no Docker, no keys)
	$(PY) -m eval.run_eval

down:
	$(COMPOSE) down
