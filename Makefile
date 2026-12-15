# Common tasks. On Windows run them from Git Bash, or use the plain commands in CONTRIBUTING.md.
PY ?= python

.PHONY: install lint format test cov demo figures clean

install:
	$(PY) -m pip install -e ".[dev]"

lint:
	ruff check .
	ruff format --check .

format:
	ruff check --fix .
	ruff format .

test:
	pytest

cov:
	pytest --cov --cov-report=term-missing

demo:
	$(PY) -m capacity_planner demo --out output

figures:
	$(PY) scripts/make_figures.py

clean:
	rm -rf .pytest_cache .ruff_cache .coverage coverage.xml htmlcov build dist output
