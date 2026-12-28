.PHONY: help lint test fmt infra-check compose-up compose-down

help: ## Show this help
	python -c "import re,glob; lines=[l for f in glob.glob('Makefile') for l in open(f)]; entries=[(m.group(1),m.group(2)) for l in lines if (m:=re.match(r'^([a-zA-Z_-]+):.*?##\s*(.*)$',l))]; entries.sort(); [print(f'\033[36m{e[0]:<20}\033[0m {e[1]}') for e in entries]"

lint: ## Run ruff + black check on Python code
	python -m ruff check .
	python -m black --check .

fmt: ## Format Python code with ruff + black
	python -m ruff format .
	python -m black .

test: ## Run pytest suites in isolated package processes
	python -m pytest -q mcp/tests
	python -m pytest -q sre-agent-engine/tests
	python -m pytest -q evaluator/tests
	(cd services/api-gateway && python -m pytest -q tests)
	(cd services/orders-service && python -m pytest -q tests)
	(cd services/payments-service && python -m pytest -q tests)

infra-check: ## Validate IaC syntax without applying
	terraform -chdir=infra/terraform init
	terraform -chdir=infra/terraform plan -var-file=environments/dev.tfvars -out=tfplan.binary
	ansible-playbook --syntax-check infra/ansible/playbook_hardening.yml
	docker compose -f docker-compose.local.yml config

compose-up: ## Start local dev stack
	docker compose -f docker-compose.local.yml up -d --build

compose-down: ## Stop local dev stack
	docker compose -f docker-compose.local.yml down -v
