VENV_PATH ?= .venv
SOURCE_PATH ?= cognition adversarial-review/scripts adversarial-plan-review/scripts ticket-pickup/scripts epic-pickup/scripts backlog/scripts
TEST_PATH ?= cognition/scripts/tests adversarial-review/scripts/tests adversarial-plan-review/scripts/tests ticket-pickup/scripts/tests epic-pickup/scripts/tests backlog/scripts/tests tests

.PHONY: help install lint lint-python lint-ruff-check lint-ruff-format lint-spellcheck lint-yaml lint-security type-checking format test test-unit coverage

help: ## Show this help message
	@echo "Available commands:"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'

install: ## Create uv environment and install dependencies
	uv sync --dev --locked

lint: lint-python lint-spellcheck lint-yaml lint-security type-checking ## Run all linting checks

lint-python: lint-ruff-check lint-ruff-format ## Run ruff linting and formatting checks (passive)

lint-spellcheck: ## Run typos spellchecker
	uv run typos . --exclude "docs/plans"

lint-yaml: ## Run YAML linting
	uv run yamllint -d "{extends: relaxed, rules: {line-length: {max: 120}}}" .github

lint-ruff-check: ## Run ruff linting check only
	uv run ruff check $(SOURCE_PATH) $(TEST_PATH)

lint-ruff-format: ## Run ruff formatting check only
	uv run ruff format --check $(SOURCE_PATH) $(TEST_PATH)

lint-security: ## Run bandit security linting
	uv run bandit -c pyproject.toml -r $(SOURCE_PATH)

type-checking: ## Run pyright type checking
	uv run pyright $(SOURCE_PATH) $(TEST_PATH)

format: ## Run ruff linting and formatting (active fixes)
	uv run ruff check --fix $(SOURCE_PATH) $(TEST_PATH)
	uv run ruff check --select I --fix $(SOURCE_PATH) $(TEST_PATH)
	uv run ruff format $(SOURCE_PATH) $(TEST_PATH)

test: ## Run all tests
	uv run pytest $(TEST_PATH)

test-unit: ## Run unit tests (excludes integration tests)
	uv run pytest $(TEST_PATH) -m 'not integration'

coverage: ## Run tests with coverage report
	uv run pytest $(patsubst %,--cov=%,$(SOURCE_PATH)) --cov-report=term-missing $(TEST_PATH)
