.DEFAULT_GOAL := help

UV ?= uv
PYTHON_VERSION ?= 3.10

.PHONY: help lock bootstrap build install upload hooks tests lint coverage clean

# Show the available development commands.
help:
	@echo 'help      - show help'
	@echo 'lock      - lock the project dependencies'
	@echo 'bootstrap - install the project dependencies into the project environment'
	@echo 'build     - build source and wheel packages'
	@echo 'install   - install the built wheel into the project environment'
	@echo 'upload    - validate and upload built packages'
	@echo 'hooks     - install all git hooks'
	@echo 'tests     - run tests in the current Python environment'
	@echo 'lint      - inspect project source code for problems and errors'
	@echo 'coverage  - run tests and generate coverage reports'
	@echo 'clean     - remove generated reports and build artifacts'

# Lock project dependencies.
lock:
	@$(UV) lock

# Install project dependencies into the project environment.
bootstrap:
	@$(UV) sync --python $(PYTHON_VERSION) --all-groups

# Build source and wheel packages.
build:
	@$(UV) build --clear

# Install the built wheel into the project environment.
install: build bootstrap
	@$(UV) pip install --python .venv/bin/python --reinstall dist/*.whl

# Validate and upload built packages.
upload: build bootstrap
	@$(UV) run twine check --strict dist/*
	@$(UV) run twine upload --non-interactive --skip-existing dist/*

# Install all configured git hooks.
hooks: bootstrap
	@$(UV) run pre-commit install --config .githooks.yml

# Run the project test suite.
tests: bootstrap
	@$(UV) run pytest

# Inspect the project with all configured lint and type checks.
lint: bootstrap
	@$(UV) run pre-commit run --all-files --show-diff-on-failure --config .githooks.yml

# Run tests and generate coverage reports.
coverage: bootstrap
	@$(UV) run pytest --cov-report=term-missing --cov-report=html

# Remove generated reports, build artifacts, and the project environment.
clean:
	@git clean -X -d --force
