# Pharma Event Radar

Market-event intelligence for one configurable drug market. First market:
**obesity / GLP-1 & incretins** (Wegovy, Zepbound, Foundayo, the late-stage pipeline
and their sponsors).

Every day the pipeline pulls free public sources, turns everything into one event
schema, links drugs and companies, labels event type and entity-relative polarity,
groups duplicate reports into stories, scores importance, screens FAERS for
drug-safety reporting signals, runs an event study on share prices, and publishes a
static dashboard, a weekly brief and feeds.

> **Status (2026-12-12).** Research prototype. The first version of the code was
> written by an AI assistant in one day and has not been reviewed line by line by a
> human. Real data are in `data/` (714 events, 24 months); the safety-signal table is
> real; **the event study has not yet been run on real prices**; ClinicalTrials.gov
> is not ingested. See [Honest limitations](#honest-limitations) and
> [`docs/first_results.md`](docs/first_results.md).
>
> Not medical advice. Not investment advice.

## Why, and for whom

Analysts, students and researchers who follow a drug class need to know *what
changed, for whom it matters, and how sure we are* without reading forty feeds. Most
market-moving facts in pharma are state changes in official records: a new Drugs@FDA
row, a recall, a shortage entry, a Federal Register rule, an 8-K. Those can be
detected deterministically with exact dates. This project does that first
("registries first, news second") and then adds the statistics that a serious reader
would ask for:

* **Is this reaction reported disproportionately for this drug?** PRR, ROR, the
  Information Component with shrinkage, a Gamma–Poisson shrinker, FDR control,
  quarterly trends and change points, with the caveats attached to the numbers.
* **Did the market care?** Market-model abnormal returns, Patell / BMP /
  Kolari–Pynnönen / sign / rank tests, bootstrap intervals, confound flags and rival
  spillovers.
* **Can I trust the label?** Every event shows how its type was decided (source
  structure, named rules, or a calibrated text model), why each entity got its
  polarity, and how its importance score decomposes.

## Architecture

```mermaid
flowchart LR
  subgraph Sources["Sources (polite client: rate limit, retries, ETag cache, robots.txt)"]
    A1[openFDA: Drugs@FDA, labels,<br/>recalls, shortages]
    A2[FDA / EMA RSS,<br/>Federal Register]
    A3[SEC EDGAR 8-K / 6-K,<br/>full-text search]
    A4[Nasdaq Nordic, PR Newswire,<br/>trade-press RSS]
    A5[Europe PMC]
    A6[FAERS counts]
    A7[Prices: pluggable provider]
  end
  A1 & A2 & A3 & A4 & A5 --> RAW[(data/raw<br/>append-only JSONL.gz<br/>+ provenance)]
  A6 --> RAW
  RAW --> N[normalize<br/>one event schema<br/>+ entity linking]
  N --> C[classify<br/>structure → rules → text model<br/>+ polarity per entity]
  C --> D[dedup<br/>MinHash/LSH + registry links<br/>→ story clusters]
  RAW --> S[signals<br/>PRR · ROR · IC · EBGM · BH<br/>quarterly trend]
  A7 --> E[event study<br/>market model, CAR, tests,<br/>spillovers]
  D --> E
  D --> I[importance score]
  E --> I
  I --> O[brief · site JSON · feeds · SQLite]
  S --> O
  O --> P[[gh-pages dashboard]]
```

Stages are separate CLI commands, each idempotent: it reads from `data/`, recomputes
its output in full, and overwrites it. Raw files are never rewritten.

## Quickstart

```bash
git clone https://github.com/EmmaZhao422/pharma-event-radar && cd pharma-event-radar
python -m venv .venv && source .venv/bin/activate      # Python 3.11+
pip install -e ".[dev]"

make test        # 184 tests, all offline
make demo        # whole pipeline on saved real fixtures -> site/dist (no network)
make serve       # http://127.0.0.1:8000
```

The demo replays real captured responses (`tests/fixtures/`), so its events and
FAERS counts are real; only its prices are synthetic, and the site says so in a
banner. `make demo` writes its data to `build/demo-data/` but its site to
`site/dist/`, replacing the committed real build; `make site` rebuilds the real one
from `data/` without any network access.

Live run (writes `data/` and `site/dist/`):

```bash
export RADAR_CONTACT="you@example.org"   # sent in the User-Agent; SEC asks for a contact
radar run-all -v                          # last 30 days
radar run-all -v --since 2024-12-01       # backfill
radar run-all --from-stage normalize      # rebuild everything from data/raw, no fetching
radar sources                             # adapters and how each was verified
```

Optional environment variables (none is required):

| Variable | Effect |
|---|---|
| `RADAR_CONTACT` / `RADAR_USER_AGENT` | contact or full User-Agent string |
| `OPENFDA_API_KEY` | lifts openFDA's 1,000 requests/day-per-IP limit |
| `TIINGO_API_KEY` | enables the price provider and therefore the event study |
| `ANTHROPIC_API_KEY` + `--llm` | optional LLM adjudication of low-confidence labels and a drafted brief summary, with a call/spend cap (`RADAR_LLM_MAX_CALLS`, `RADAR_LLM_MAX_USD`). Off by default; the pipeline is complete without it |

### GitHub Actions

* `.github/workflows/ci.yml` — ruff, pytest on Python 3.11–3.13, offline demo build.
* `.github/workflows/ingest.yml` — twice a day, on manual dispatch (with an optional
  backfill date) and on pushes to `main`: run the pipeline, commit `data/` and
  `site/dist/` back to `main`, publish `site/dist` to the `gh-pages` branch with the
  built-in `GITHUB_TOKEN`. No secrets needed. Enable Pages for the `gh-pages` branch
  once in the repository settings.

## What is in the box

| Component | Where | Notes |
|---|---|---|
| Market config | `markets/obesity.yaml`, `markets/alzheimers.yaml` | drugs (INN, brands, code names, sponsor, stage), companies (aliases, listings, CIK), keywords, exclusions, safety watch-list |
| Entity linker | `src/event_radar/entities.py` | word boundaries, separator-tolerant code names, ambiguous aliases ("Lilly"), exclusion phrases, sponsor inference |
| Source adapters | `src/event_radar/sources/` | 24 adapters behind one interface; status of each in [`docs/sources.md`](docs/sources.md) |
| Event schema & taxonomy | `schema.py`, `taxonomy.py` | 17 event types; polarity per entity |
| Classifier | `classify/` | labeling functions + label model (EM) + TF-IDF/logistic regression with Platt calibration; CV, Brier, reliability, confusion matrix, Cohen's κ against `gold/` |
| Story clustering | `dedup.py` | MinHash + LSH, exact verification, registry-to-announcement linking, union-find, canonical item by authority |
| Importance | `importance.py` | six documented components, weights in one place, breakdown stored per event |
| Safety signals | `signals/` | PRR, ROR, χ², IC/IC025, EBGM/EB05, BH FDR, quarterly IC, change point |
| Event study | `eventstudy/` | market model, CARs, Patell, BMP, Kolari–Pynnönen, sign, rank, bootstrap, SQ test, thin trading, confound flags, spillovers |
| Outputs | `brief.py`, `site/` | static dashboard, weekly brief (Markdown/HTML), RSS + JSON Feed, SQLite |
| Methods | [`docs/methodology.md`](docs/methodology.md) | formulas and references |
| Data contract | [`docs/data_contract.md`](docs/data_contract.md) | JSON files the front-end reads |

## How to add a source

Short version (details in [`docs/sources.md`](docs/sources.md#how-to-add-a-source)):
save a real response under `tests/fixtures/`, subclass `SourceAdapter` (or
`RssAdapter`), implement `fetch()` and `to_events()`, register it in
`sources/__init__.py`, add a replay test, document its status.

## How to add a market

1. Copy `markets/alzheimers.yaml` to `markets/<id>.yaml`.
2. Fill in companies (id, name, aliases, `ambiguous_aliases`, listings, `sec_cik`,
   `role`, `pure_play`) and drugs (`inn`, `brands`, `code_names`, `sponsor`, `stage`,
   `in_faers`). Add `keywords`, `context_terms`, `exclusion_terms`, the query strings
   and the FAERS `watchlist_reactions` (MedDRA preferred terms, upper case).
3. `radar run-all --market <id> --data-dir data-<id> --site-out site/dist-<id>`.
   One data directory per market.
4. Add a few alias tests to `tests/test_entities.py` and start a gold file under
   `gold/<id>/`.

No Python changes are needed; `tests/test_e2e.py` runs the second market to prove it.

## Honest limitations

* **Event study not yet run on real prices.** Stooq serves a browser check to
  automated clients and Yahoo's chart host disallows all robots; the client honours
  robots.txt and has no bypass. A Tiingo provider exists but is untested (no key).
  All event-study numbers so far come from synthetic series.
* **ClinicalTrials.gov is not ingested.** Its robots.txt disallows `/api/`. The
  snapshot-diff adapter is tested on real API responses but fetches nothing live. So
  trial milestones only appear when a company announces them.
* **Thin news.** Only free sources that permit automated access: FDA/EMA feeds, two
  trade-press feeds, PR Newswire's pharma feed, Drugs.com. Google News is disabled
  (robots.txt and feed licence), GDELT rate-limits shared IPs, most company newsrooms
  block non-browser clients — including Lilly's investor feed (HTTP 403), so **Lilly's
  own announcements are largely missing** while Novo's (via Nasdaq Nordic) are present.
  That asymmetry biases anything that compares the two.
* **Feeds cannot be backfilled.** RSS history starts on the day ingestion starts.
* **Quality numbers are development-set numbers.** The gold set is AI-labeled and was
  used to revise the rules; κ = 0.84 is an upper bound on what a clean test would show.
  Polarity agreement is 0.63.
* **Polarity is a prior, not a surprise measure.** A "positive" readout that
  disappoints expectations is labeled positive.
* **Safety signals are reporting statistics.** No denominators, notoriety and
  litigation effects, duplicates, any-role drug matching, an all-of-FAERS background.
  They are screens, never risk estimates. The shrinker is a single-gamma
  simplification of MGPS.
* **Scope leaks.** Novo Nordisk and Zealand are treated as pure-play, so their
  non-obesity news (insulin, haemophilia) enters the stream. Literature is restricted
  to RCTs/meta-analyses/phase II–III by query. China is essentially invisible.
* **The weights and thresholds are judgments** (importance weights, rule thresholds,
  dedup thresholds, type priors). They are in one place each and documented, not
  estimated.
* **Single-author, single-day code.** Tests cover the core logic (184 tests) but not
  every path; two endpoints used are undocumented (EDGAR full-text search, Nasdaq
  Nordic) and can change without notice.

## Who did what

* **Emma Zhao** conceived the project, chose the market and the requirements
  (methods, sources, outputs, the no-secrets constraint), and owns the repository.
* **Claude (an AI model by Anthropic)** wrote the initial code, tests, market configs,
  documentation and this README on **2026-12-12**, at Emma's direction, working from
  real payloads captured the same day. A separate AI research pass collected the
  source notes and the 37 dated seed events. Claude also ran the first live ingest
  and produced the numbers in `docs/first_results.md`.
* **Not yet verified by a human — Emma's checklist:**
  1. `markets/obesity.yaml`: every alias, code name, CIK, ticker and stage (several
     code names came from memory).
  2. `gold/obesity/*.csv`: relabel by hand; then freeze a held-out set before
     touching the rules again.
  3. The statistics: re-derive one PRR/ROR/IC row from `data/derived/signals.csv` by
     hand; read `signals/disproportionality.py` and `eventstudy/core.py` against
     `docs/methodology.md`; check the references (written from memory).
  4. The Tiingo provider against real data, then the first real event-study table.
  5. Decide the robots.txt question for ClinicalTrials.gov and the contact address
     for SEC (`docs/sources.md`, `docs/roadmap.md`).
  6. Licences in `DATA_LICENSE.md`, in particular the Nasdaq Nordic endpoint and the
     trade-press excerpts.
  7. Read ten random events on the dashboard and follow their links.

## Repository layout

```
src/event_radar/     package (see CLAUDE.md for a module map)
markets/             market definitions (YAML)
gold/                AI-labeled seed labels + labeling guide
tests/               tests; tests/fixtures = real captured payloads with provenance
data/raw/            append-only raw records, one gzip JSONL per source and day
data/derived/        events, signals, event study, reports, briefs
data/state/          seen-indexes, source health, adapter state
site/dist/           last built site (also published to gh-pages)
docs/                methodology, sources, data contract, roadmap, first results
scripts/             synthetic demo price generator
```

## Licence

Code: MIT (`LICENSE`). Data: see `DATA_LICENSE.md` — third-party data keep their own
terms.
