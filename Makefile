UV ?= uv
ARTIFACT_DIR ?= tests/test_results
export ARTIFACT_DIR

.PHONY: help install lock build test test-unit lint format mypy verify

help: ## Show available targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z_-]+:.*## / {printf "  %-15s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

install: ## Install the package and development dependencies
	$(UV) sync --locked --extra dev

lock: ## Refresh uv.lock from pyproject.toml
	$(UV) lock

build: ## Build the wheel and source distribution
	$(UV) build

test: test-unit ## Run unit tests

test-unit: ## Run core unit tests and write coverage and JUnit reports
	$(UV) run --locked --extra dev python -m pytest tests/unit -v \
		--cov=lightspeed_agent_core --cov-report term-missing \
		--cov-report "xml:$(ARTIFACT_DIR)/coverage_unit.xml" \
		--junit-xml="$(ARTIFACT_DIR)/junit_unit.xml"
	bash scripts/codecov.sh "$(ARTIFACT_DIR)/coverage_unit.xml" unit

lint: ## Run Ruff lint checks
	$(UV) run --locked --extra dev ruff check .

format: ## Auto-format and apply safe Ruff fixes
	$(UV) run --locked --extra dev ruff format .
	$(UV) run --locked --extra dev ruff check . --fix

mypy: ## Type-check the core package
	$(UV) run --locked --extra dev mypy -p lightspeed_agent_core

verify: ## Check formatting, lint, and types without editing source files
	$(UV) run --locked --extra dev ruff format . --check
	$(MAKE) lint mypy
