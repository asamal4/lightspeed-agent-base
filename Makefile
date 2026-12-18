UV ?= uv
ARTIFACT_DIR ?= tests/test_results
export ARTIFACT_DIR

.PHONY: help install lock build check-sdist publish publish-pypi publish-pypi-from-quay test test-unit lint format mypy verify

help: ## Show available targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z_-]+:.*## / {printf "  %-15s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

install: ## Install the package and development dependencies
	$(UV) sync --locked --extra dev

lock: ## Refresh uv.lock from pyproject.toml
	$(UV) lock

build: ## Build the wheel and source distribution
	$(UV) build

check-sdist: ## Build and smoke-test the sdist in clean environments
	bash scripts/check-sdist.sh "$(UV)" dist

publish: export RELEASE_VERSION = $(VERSION)
publish: ## Open a release PR (next patch by default; override with VERSION=x.y.z)
	python3 scripts/prepare-release.py

publish-pypi: export RELEASE_SDIST = $(SDIST)
publish-pypi: ## Upload a verified sdist to PyPI (SDIST=/path/to/file.tar.gz)
	@case "$$RELEASE_SDIST" in *.tar.gz) ;; *) echo 'Usage: make publish-pypi SDIST=/path/to/file.tar.gz' >&2; exit 2;; esac
	@test -f "$$RELEASE_SDIST" || { echo 'Release sdist not found' >&2; exit 2; }
	$(UV) run --locked --group release python scripts/check-release-sdist.py "$$RELEASE_SDIST"
	$(UV) run --locked --group release twine check --strict -- "$$RELEASE_SDIST"
	$(UV) run --locked --group release twine upload --repository-url https://upload.pypi.org/legacy/ --username __token__ -- "$$RELEASE_SDIST"

publish-pypi-from-quay: export RELEASE_OCI_REF = $(OCI_REF)
publish-pypi-from-quay: export RELEASE_SDIST_SHA256 = $(SDIST_SHA256)
publish-pypi-from-quay: export RELEASE_DRY_RUN = $(DRY_RUN)
publish-pypi-from-quay: ## Verify and publish a Konflux sdist (defaults to the latest release on upstream main; DRY_RUN=1 previews)
	@set -eu; \
	expected_archive=; \
	if [ -z "$$RELEASE_OCI_REF$$RELEASE_SDIST_SHA256" ]; then \
	  metadata=$$($(UV) run --locked python scripts/resolve-release.py); \
	  run_ref=$$(printf '%s\n' "$$metadata" | head -n 1); \
	  expected_archive=$$(printf '%s\n' "$$metadata" | tail -n 1); \
	  digest=$$(oras resolve "$$run_ref"); \
	  RELEASE_OCI_REF="$${run_ref%:*}@$$digest"; \
	fi; \
	printf '%s\n' "$$RELEASE_OCI_REF" | grep -Eq '^quay\.io/[a-z0-9._/-]+@sha256:[a-f0-9]{64}$$' || { echo 'Expected OCI_REF=quay.io/<repository>@sha256:<digest>' >&2; exit 2; }; \
	if [ -z "$$expected_archive" ]; then printf '%s\n' "$$RELEASE_SDIST_SHA256" | grep -Eq '^[a-f0-9]{64}$$' || { echo 'Expected SDIST_SHA256=<tested sdist SHA-256>' >&2; exit 2; };  fi; \
	dir=$$(mktemp -d); \
	trap 'rm -rf "$$dir"' EXIT; \
	oras pull -o "$$dir" "$$RELEASE_OCI_REF"; \
	set -- "$$dir"/*.tar.gz; \
	[ "$$#" -eq 1 ] && [ -f "$$1" ] || { echo 'Expected exactly one sdist in the Quay artifact' >&2; exit 1; }; \
	if [ -n "$$expected_archive" ]; then \
	  [ "$${1##*/}" = "$$expected_archive" ] || { echo "Expected $$expected_archive" >&2; exit 2; }; \
	  RELEASE_SDIST_SHA256=$$(shasum -a 256 "$$1" | cut -d ' ' -f 1); \
	else \
	  printf '%s  %s\n' "$$RELEASE_SDIST_SHA256" "$$1" | shasum -a 256 -c -; \
	fi; \
	$(UV) run --locked python scripts/check-release-sdist.py --metadata-only "$$1"; \
	size=$$(wc -c < "$$1" | tr -d '[:space:]'); \
	printf 'Archive: %s (%s bytes)\nOCI_REF=%s\nSDIST_SHA256=%s\n' "$${1##*/}" "$$size" "$$RELEASE_OCI_REF" "$$RELEASE_SDIST_SHA256"; \
	if [ "$$RELEASE_DRY_RUN" = 1 ]; then \
	  echo 'Dry run: nothing uploaded. Rerun without DRY_RUN to review and confirm the upload.'; exit 0; \
	fi; \
	[ -t 0 ] || { echo 'Publishing requires interactive confirmation' >&2; exit 2; }; \
	printf 'Upload this exact archive to PyPI? Type yes to confirm: '; \
	if ! read -r answer || [ "$$answer" != yes ]; then echo 'Upload cancelled.'; exit 1; fi; \
	$(MAKE) publish-pypi SDIST="$$1"

test: test-unit ## Run unit tests

test-unit: ## Run core unit tests and write coverage and JUnit reports (no upload)
	$(UV) run --locked --extra dev python -m pytest tests/unit -v \
		--cov=lightspeed_agent_core --cov-report term-missing \
		--cov-report "xml:$(ARTIFACT_DIR)/coverage_unit.xml" \
		--junit-xml="$(ARTIFACT_DIR)/junit_unit.xml"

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
