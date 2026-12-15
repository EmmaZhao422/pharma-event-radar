.PHONY: help install test lint typecheck check demo serve-demo run backfill site serve heldout-sheet clean
PY ?= python
RADAR = $(PY) -m event_radar

help:             ## list the targets
	@grep -E '^[a-z-]+: .*##' Makefile | sed -E 's/:.*## /\t/' | expand -t 16

install:          ## editable install with dev tools
	$(PY) -m pip install -e ".[dev]"

test:             ## unit + end-to-end tests (offline, well under a minute)
	$(PY) -m pytest

lint:             ## ruff
	$(PY) -m ruff check .

typecheck:        ## mypy
	$(PY) -m mypy

check: lint typecheck test   ## everything CI runs

demo:             ## whole pipeline on tests/fixtures -> build/demo-site (no network, ~15 s)
	$(RADAR) run-all --offline

serve-demo:       ## preview the demo at http://127.0.0.1:8000
	$(PY) -m http.server 8000 --bind 127.0.0.1 --directory build/demo-site

run:              ## live run, last 30 days -> data/ and site/dist (fetches the sources)
	$(RADAR) run-all -v

backfill:         ## live run from a start date: make backfill SINCE=2024-12-01
	$(RADAR) run-all -v --since $(SINCE)

site:             ## rebuild derived data, brief and site/dist from data/raw; never fetches; keeps the committed event study
	RADAR_NO_NETWORK=1 $(RADAR) run-all --from-stage normalize --skip eventstudy -v

serve:            ## preview the real build (site/dist) at http://127.0.0.1:8000
	$(PY) -m http.server 8000 --bind 127.0.0.1 --directory site/dist

heldout-sheet:    ## draw the blind held-out labeling sheet (see docs/evaluation_protocol.md)
	$(PY) scripts/make_heldout_sheet.py

clean:
	rm -rf build .pytest_cache .ruff_cache .mypy_cache htmlcov .coverage
