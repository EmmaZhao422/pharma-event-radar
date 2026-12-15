# CLAUDE.md — conventions for future Claude Code sessions

Owner: Emma Zhao (GitHub `EmmaZhao422`). This file is the short version of how to
work in this repository. Read `README.md` and `docs/methodology.md` before changing
analytics.

## Commands

```bash
make install     # pip install -e ".[dev]"
make test        # pytest (all offline, ~15 s); e2e test runs `radar run-all --offline`
make lint        # ruff check .
make typecheck   # mypy (clean; keep it clean)
make demo        # offline pipeline on tests/fixtures -> build/demo-site (never touches site/dist)
make site        # rebuild derived data + site/dist from data/raw, RADAR_NO_NETWORK=1; keeps the committed event study
radar events --entity retatrutide --from 2026-07-01   # query stored events
radar sources    # list adapters and their verification status
radar <stage> --data-dir <dir> -v   # ingest normalize classify dedup signals eventstudy score brief build-site
radar run-all --from-stage normalize   # rebuild everything from data/raw without fetching
```

## Layout

```
src/event_radar/
  taxonomy.py schema.py market.py   controlled vocabulary, pydantic models, market YAML
  entities.py                       alias linker
  net.py storage.py                 polite HTTP client / replay client, data layout
  sources/                          one module per source family; registry in __init__.py
  classify/                         lfs.py (rules) label_model.py model.py evaluate.py polarity.py pipeline.py
  dedup.py importance.py            story clustering, importance score
  signals/                          disproportionality.py timeslice.py calibration.py (incl. control-list sensitivity)
  robots.py privacy.py              RFC 9309 robots rules; data minimisation at ingest
  eventstudy/                       core.py crosssection.py design.py publish.py (what may be published)
  study.py                          the PRE-REGISTERED event study (sample, tests, spillovers, report)
  pipeline.py cli.py                stages and the `radar` CLI
  brief.py llm.py prompts/          weekly brief, optional LLM hook
  site/builder.py site/static/      JSON contract + front-end
markets/*.yaml   gold/   tests/ (fixtures are real captures)   docs/   data/ (git scraping)
```

## Rules that are not negotiable

1. **Never fabricate data.** Real fixtures have provenance in `tests/fixtures/README.md`.
   Synthetic data is labeled `SYNTHETIC` where it is created and carries
   `synthetic=True` if it can reach the site.
2. **All HTTP goes through `PoliteClient`.** robots.txt is always enforced and there is
   no bypass; do not add one. Rules are parsed by `event_radar/robots.py`, never by
   `urllib.robotparser` (its answer differs between Python versions; that bug fetched a
   disallowed API once — `docs/reviews/2026-12-12-round1.md`, C1). A blocked host is reported as blocked. No browser
   spoofing, no CAPTCHA/challenge workarounds, no credentials in URLs.
3. **No personal data in requests or in the repo** beyond what the owner configured
   (`RADAR_CONTACT`). Do not hard-code e-mail addresses. New adapters inherit
   `privacy.strip_personal`; redact fixtures before committing them
   (`tests/test_hygiene.py` scans fixtures, raw data, events and the built site).
4. **Stages are idempotent**; raw files are append-only; `to_events` is a pure function
   of the raw record and the market config.
5. **Statistics come with a hand-computed test and a reference** in `docs/methodology.md`.
   Do not tune windows, thresholds or weights after looking at results without
   recording it.
6. **Honest status.** `status`/`status_note` on each adapter, the README limitations
   and `docs/sources.md` must match reality. If you could not run something, write
   "untested" where a reader will see it.
7. **The JSON contract** (`docs/data_contract.md`) is an API: additive changes only
   without a version bump; update the doc and `tests/test_e2e.py` together.
8. **No medical or investment advice** in any generated text.
9. **The held-out set is frozen** (`docs/evaluation_protocol.md`). Do not read its
   disagreements to change rules; changing `classify/` before it is scored is a
   protocol deviation that `radar classify` reports.
10. **Only the `ingest` workflow fetches sources.** `site.yml` rebuilds from committed
    data with `RADAR_NO_NETWORK=1`; do not add a push trigger that fetches.
11. **The event study is pre-registered** (`docs/eventstudy_preregistration.md`). Prices
    are fetched and the study is run only by the `eventstudy` workflow (the only holder
    of `TIINGO_API_KEY`); raw prices are never committed, cached or uploaded. Do not
    change `StudyDesign` defaults, windows or tests without appending to the
    registration's deviations log, and never give another workflow the price key.

12. **Nothing that approximates a daily return of a real price series is committed or
    published** (`eventstudy/publish.py`, since 2026-12-14, pending a licence check):
    no per-event paths, alpha/betas, sigma, day-0 abnormal return or robustness-model
    CARs, and no robustness-model (M2/M3) summary cell of fewer than three events (shown
    as N and "withheld (n<3)"). Hand-written docs follow the same rule.
    `tests/test_eventstudy_publish.py` enforces it. Do not relax it without the
    owner's word.
13. **Secrets and contacts never reach a committed file or a log.** URLs are stored
    through `privacy.redact_url`; `RADAR_CONTACT` belongs in a repository *secret* (a
    variable is printed in the run log). Never print its value.
14. **Generated files are never merged.** `scripts/commit_ingest.sh` rebuilds them on
    top of `main`; locally, on a conflict in `data/derived` or `site/dist`, take
    `main`'s version and run `make site`. `make site` and `site.yml` skip the
    event-study stage (no prices there) and keep its committed output.

## Style

Python ≥ 3.11, type hints everywhere, pydantic models at I/O boundaries, dataclasses
inside analytics, numpy/pandas/scipy/scikit-learn only (no new heavy dependencies
without a reason). Line length 100, ruff rules in `pyproject.toml`. Docstrings explain
*why* and state formulas; comments are for non-obvious choices. Tests use real
fixtures or seeded synthetic generators (`tests/synth.py`, `tests/helpers.py`).

## Common tasks

* **New labeling rule**: add a `_kw(...)` to `classify/lfs.py`, an illustrative
  headline to `tests/test_classify.py`, rerun the gold evaluation (`radar classify`)
  and look at `data/derived/gold_eval.json`.
* **New source**: see "How to add a source" in `docs/sources.md`.
* **New market**: copy `markets/migraine.yaml`, fill it in, dry-run it offline
  (`radar run-all --market <id> --offline --data-dir build/data-<id> --site-out build/site-<id>`),
  then `radar run-all --market <id> --data-dir data-<id> --site-out site/dist-<id>`.
  Data of two markets must not share one `--data-dir`. README "How to add a market"
  lists the three config mistakes that bite. Fixtures that answer one market's keyword
  query carry `market: <id>` in `tests/fixtures/manifest.yaml`.
* **Changing the taxonomy**: add members, never rename (stored data and the site use
  the string values).

## History

The initial code base was written by Claude (AI) at Emma's direction on 2026-12-12 in
one session. See "Who did what" in the README for what has and has not been verified
by a human.

An independent review on the same day (also by an AI) is in
`docs/reviews/2026-12-12-round1.md`; read its "Decisions that are the owner's".

A second review (2026-12-14) is in `docs/reviews/2026-12-14-round2.md`. It added the
event, entity and pair pages (`#event/<id>`, `#entity/<id>`, `#signal/<drug>/<REACTION>`),
`data/rules.json`, the back-off for refused sources, the control-list sensitivity
analysis and the weak-label diagnostics (`classify/diagnostics.py`, a new file that is
deliberately outside the held-out fingerprint). After a front-end change run
`python scripts/site_walkthrough.py <url>` (needs playwright and Chrome): thirteen
reader tasks that must keep working. Several sessions may push at once: always
`git pull --rebase` before pushing.

