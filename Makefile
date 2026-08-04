.PHONY: install test check-licenses

install:
	pip install -e ".[dev]"

test:
	pytest

check-licenses:
	python scripts/check_licenses.py
