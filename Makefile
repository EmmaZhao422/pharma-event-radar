.PHONY: install test lint typecheck demo run backfill site serve clean
PY ?= python

install:          ## editable install with dev tools
	$(PY) -m pip install -e ".[dev]"

test:             ## unit + end-to-end tests (offline)
	$(PY) -m pytest

lint:
	ruff check .

typecheck:
	mypy

demo:             ## whole pipeline on tests/fixtures -> site/dist (no network)
	radar run-all --offline -v

run:              ## live run, last 30 days -> data/ and site/dist
	radar run-all -v

backfill:         ## live run from a start date: make backfill SINCE=2024-12-01
	radar run-all -v --since $(SINCE)

site:             ## rebuild brief + site from data/ without fetching
	radar run-all --from-stage normalize -v

serve:            ## preview the built site at http://127.0.0.1:8000
	$(PY) -m http.server 8000 --bind 127.0.0.1 --directory site/dist

clean:
	rm -rf build .pytest_cache .ruff_cache .mypy_cache htmlcov .coverage
