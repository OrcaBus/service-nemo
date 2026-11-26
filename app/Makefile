.PHONY: install test check fix

install:
	pip install -r requirements-dev.txt

test:
	pytest tests/ --cov=nemo --cov-report=term-missing

check:
	ruff check nemo tests

fix:
	ruff check --fix nemo tests
	ruff format nemo tests
