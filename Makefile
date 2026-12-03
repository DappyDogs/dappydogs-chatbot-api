ifeq ($(OS),Windows_NT)
PYTHON ?= .venv/Scripts/python.exe
else
PYTHON ?= .venv/bin/python
endif

PYTHON_PATHS ?= src tests

.PHONY: help install-dev install-rules format format-check lint types test test-rules check run

help:
	@echo "Available targets:"
	@echo "  install-dev   Install the project with development dependencies"
	@echo "  install-rules Install Firebase emulator test dependencies"
	@echo "  format        Format Python sources with Ruff"
	@echo "  format-check  Check Python formatting with Ruff"
	@echo "  lint          Run Ruff lint checks"
	@echo "  types         Run static type checks"
	@echo "  test          Run the pytest suite"
	@echo "  test-rules    Run healthRecords rules against the Firestore emulator"
	@echo "  check         Run formatting, lint, types, and tests"
	@echo "  run           Run the local development server"

install-dev:
	$(PYTHON) -m pip install --editable ".[dev]"

install-rules:
	npm install

format:
	$(PYTHON) -m ruff format $(PYTHON_PATHS)
	$(PYTHON) -m ruff check --fix $(PYTHON_PATHS)

format-check:
	$(PYTHON) -m ruff format --check $(PYTHON_PATHS)

lint:
	$(PYTHON) -m ruff check $(PYTHON_PATHS)

types:
	$(PYTHON) -m mypy

test:
	$(PYTHON) -m pytest

test-rules:
	npm run test:firestore-rules

check: format-check lint types test

run:
	$(PYTHON) -m dappydogs_chatbot_api
