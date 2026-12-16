.PHONY: test quick lint typecheck trace check

test:
	python -m pytest -q

quick:
	python -m pytest -q -m 'not slow'

lint:
	ruff check .

typecheck:
	python -m mypy agentflow

trace:
	python -m agentflow trace


check: lint typecheck test trace
