# Convenience targets for local development.
.DEFAULT_GOAL := help
PY := python3

.PHONY: help install db-up db-down db-reset migrate migration seed api ui test lint fmt cov sonar clean

help:              ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

install:           ## Create a venv and install dependencies
	$(PY) -m venv .venv
	./.venv/bin/pip install --upgrade pip
	./.venv/bin/pip install -r requirements.txt

db-up:             ## Start PostgreSQL in Docker
	docker compose up -d
	@echo "Waiting for PostgreSQL to accept connections..."
	@until docker compose exec -T postgres pg_isready -U financial -d financialsystem >/dev/null 2>&1; do sleep 1; done
	@echo "financialsystem is ready on localhost:5432"

db-down:           ## Stop PostgreSQL (keeps data)
	docker compose down

db-reset:          ## Destroy and recreate the database volume
	docker compose down -v
	$(MAKE) db-up
	$(MAKE) migrate
	$(MAKE) seed

migrate:           ## Apply all pending migrations
	alembic upgrade head

migration:         ## Autogenerate a migration: make migration m="add x"
	alembic revision --autogenerate -m "$(m)"

seed:              ## Load baseline users and transaction history
	$(PY) -m scripts.seed_data

api:               ## Run the FastAPI backend with reload
	uvicorn app.main:app --reload --port 8000

ui:                ## Run the Streamlit dashboard
	streamlit run frontend/app.py

test:              ## Run the test suite
	pytest

cov:               ## Run tests with a coverage report (writes coverage.xml for Sonar)
	pytest --cov=app --cov-report=term-missing --cov-report=xml

lint:              ## Static analysis
	ruff check app frontend tests scripts

fmt:               ## Auto-fix lint issues and format
	ruff check --fix app frontend tests scripts
	ruff format app frontend tests scripts

sonar:             ## Run SonarQube locally (starts it if needed) and wait on the gate
	docker compose --profile quality up -d
	@echo "Waiting for SonarQube..."
	@until curl -sf http://localhost:9000/api/system/status | grep -q '"status":"UP"'; do sleep 3; done
	$(PY) -m pytest --cov --cov-report=xml
	docker run --rm --network financialmonitoring_default \
	  -e SONAR_HOST_URL=http://financialsystem-sonarqube:9000 \
	  -e SONAR_TOKEN=$${SONAR_TOKEN:?set SONAR_TOKEN (see docs/SONARQUBE.md)} \
	  -v "$(PWD):/usr/src" sonarsource/sonar-scanner-cli:latest \
	  -Dsonar.qualitygate.wait=true

db-ui:             ## Open database browsers (PostgreSQL :8080, DynamoDB :8001)
	docker compose --profile tools up -d
	@echo ""
	@echo "  PostgreSQL  http://localhost:8080   (pgweb - connects itself, no login)"
	@echo "  DynamoDB    http://localhost:8001"
	@echo ""

db-shell:          ## psql shell into the financialsystem database
	docker compose exec postgres psql -U financial -d financialsystem

db-tables:         ## Quick row counts for every table
	@docker compose exec -T postgres psql -U financial -d financialsystem -c "\
	  SELECT 'users' AS table, count(*) FROM users \
	  UNION ALL SELECT 'transactions', count(*) FROM transactions \
	  UNION ALL SELECT 'audit_logs', count(*) FROM audit_logs;"

dynamo-up:         ## Start DynamoDB Local and create the table
	docker compose --profile aws up -d
	@until curl -s http://localhost:8002 >/dev/null 2>&1; do sleep 1; done
	@AWS_ACCESS_KEY_ID=local AWS_SECRET_ACCESS_KEY=local AWS_REGION=ap-south-1 \
	 aws dynamodb create-table --endpoint-url http://localhost:8002 \
	  --table-name FraudTransactions \
	  --attribute-definitions AttributeName=user_id,AttributeType=S \
	     AttributeName=timestamp,AttributeType=S AttributeName=transaction_id,AttributeType=S \
	  --key-schema AttributeName=user_id,KeyType=HASH AttributeName=timestamp,KeyType=RANGE \
	  --global-secondary-indexes '[{"IndexName":"transaction_id-index","KeySchema":[{"AttributeName":"transaction_id","KeyType":"HASH"}],"Projection":{"ProjectionType":"ALL"}}]' \
	  --billing-mode PAY_PER_REQUEST >/dev/null 2>&1 || echo "table already exists"
	@echo "DynamoDB Local ready on :8002"

package:           ## Build and verify the Lambda zip (no AWS calls)
	./scripts/deploy_aws.sh --package

deploy:            ## Deploy to AWS Lambda + DynamoDB (needs aws configure)
	./scripts/deploy_aws.sh

teardown:          ## Delete all AWS resources created by deploy
	./scripts/teardown_aws.sh

clean:             ## Remove caches and build artefacts
	rm -rf .pytest_cache .ruff_cache .coverage coverage.xml htmlcov lambda_build lambda_package.zip
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
