# Contributing

This is a student research project; issues and pull requests are welcome.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
make install          # pip install -e ".[dev]"
pre-commit install    # optional: ruff on commit
make test             # everything runs offline in a few seconds
make demo             # whole pipeline on fixtures -> site/dist
```

## Ground rules

1. **No fabricated data.** Fixtures under `tests/fixtures/` are real captures with
   provenance in `tests/fixtures/README.md`. Anything generated must say `SYNTHETIC`
   in the file, the test name or docstring, and (if it can reach the site) set
   `synthetic=True` so the dashboard shows a banner.
2. **Be a polite client.** All HTTP goes through `event_radar.net.PoliteClient`.
   robots.txt is always honoured and there is no switch to skip it. If a host blocks
   automated clients, mark the adapter `blocked`, record what you saw in
   `docs/sources.md`, and move on. Never spoof a browser.
3. **Every stage stays idempotent.** A stage reads from `data/`, recomputes its output
   in full, and overwrites it. Raw files are append-only.
4. **Statistics need a hand-checked test.** New estimators come with a worked example
   in the test docstring and a reference in `docs/methodology.md`.
5. **Tests, lint, types.** `make test lint typecheck` must pass. New adapters need a
   fixture-based test; new rules need an illustrative headline in `tests/test_classify.py`.
6. **Honest docs.** If something is untested live, approximate or a judgment call, say
   so where a reader will see it.

## How to add a source / a market

See the two how-to sections in `README.md`.

## Commit messages

Imperative mood, one logical change per commit, e.g. `Add EMA shortages adapter`.
Data commits made by the workflow are prefixed `data:`.
