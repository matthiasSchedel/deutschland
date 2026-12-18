.PHONY: install run test lint clean debug

# Python settings
PYTHON := python3
VENV := venv
PIP := $(VENV)/bin/pip
PYTEST := $(VENV)/bin/pytest
PYLINT := $(VENV)/bin/pylint

# Project settings
REPORTS_DIR := reports
DEBUG_DIR := $(REPORTS_DIR)/debug
LOGS_DIR := $(DEBUG_DIR)/logs

install:
	$(PYTHON) -m venv $(VENV)
	$(PIP) install -r requirements.txt

run:
	$(PYTHON) test/download_reports.py

debug:
	DEBUG=1 $(PYTHON) test/download_reports.py

test:
	$(PYTEST) test/

lint:
	$(PYLINT) test/*.py

clean:
	rm -rf $(REPORTS_DIR)/*
	rm -rf $(VENV)
	find . -type f -name "*.pyc" -delete
	find . -type d -name "__pycache__" -delete 