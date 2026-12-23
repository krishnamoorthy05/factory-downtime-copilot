.PHONY: install check test demo evaluate

install:
	python -m pip install -e ".[dev]"

check:
	ruff check .
	ruff format --check .
	mypy

test:
	pytest -n auto --cov --cov-fail-under=90

demo:
	downtime report samples/plant --at 2026-06-05T02:00 --html out/shift.html --dry-run

evaluate:
	downtime evaluate
