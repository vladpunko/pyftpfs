.DEFAULT: help

VENV_DIR := .venv

PYTHON := $(VENV_DIR)/bin/python
PYTHON_VERSION ?= 3.10
PIP := $(VENV_DIR)/bin/pip

.PHONY: help
help:
	@echo 'help            - show help'
	@echo 'build           - build project packages'
	@echo 'install         - install the built wheel package'
	@echo 'hooks           - install all git hooks'
	@echo 'tests           - run project tests'
	@echo 'lint            - inspect project source code for problems and errors'
	@echo 'clean           - clean up project environment and all the build artifacts'

.PHONY:
GET_PIP := /tmp/get-pip.py
$(GET_PIP):
	@python3 -c '__import__("urllib.request", fromlist=["urlretrieve"]).urlretrieve("https://bootstrap.pypa.io/get-pip.py", "$(GET_PIP)")'

venv: $(VENV_DIR)/bin/activate
$(VENV_DIR)/bin/activate: $(GET_PIP)
	@python3 -m venv $(VENV_DIR)
	@$(PIP) install --upgrade pip setuptools uv wheel
	@$(PYTHON) -m uv sync --group dev --group tests
	@touch $(VENV_DIR)/bin/activate

build: venv
	@$(PYTHON) -m build

install: build
	@$(PYTHON) -m pip install --force-reinstall dist/*.whl

hooks: venv
	@$(PYTHON) -m pre_commit install --config .githooks.yml

tests: venv
	@$(PYTHON) -m tox -e $(PYTHON_VERSION)

lint: venv
	@$(PYTHON) -m tox -e lint

.PHONY: clean
clean:
	git clean -X -d --force
