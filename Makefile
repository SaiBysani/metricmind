.PHONY: setup seed index dev test smoke benchmark reset

PYTHON := backend/.venv/bin/python
PYTEST := backend/.venv/bin/pytest

setup:
	cd backend && uv venv .venv && uv pip install --python .venv/bin/python -e ".[dev]"
	cd frontend && npm install

seed:
	$(PYTHON) -m metricmind.generate_data

index:
	$(PYTHON) -m metricmind.sync

dev:
	cd backend && .venv/bin/uvicorn metricmind.main:app --host 127.0.0.1 --port 8000 --reload

test:
	$(PYTEST) tests/ -v

smoke:
	$(PYTHON) -m metricmind.evaluation --mode smoke

benchmark:
	$(PYTHON) -m metricmind.evaluation --mode full

reset:
	$(PYTHON) -m metricmind.sync --restore-demo
	$(PYTHON) -m metricmind.generate_data
	$(PYTHON) -m metricmind.sync --recreate
