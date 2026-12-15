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
> real; **the event study first ran on real prices on 2026-12-15 under a pre-registered
> design and found nothing statistically significant**
> ([`docs/eventstudy_results.md`](docs/eventstudy_results.md)); ClinicalTrials.gov
> is not ingested. See [Honest limitations](#honest-limitations) and
> [`docs/first_results.md`](docs/first_results.md).
>
> An independent review the same day (also by an AI) found and fixed two critical
> problems and corrected one headline reading:
> [`docs/reviews/2026-12-12-round1.md`](docs/reviews/2026-12-12-round1.md).
> All quality numbers are **development-set numbers on AI-assigned labels**; a frozen
> held-out sheet is waiting for a human ([`gold/heldout/`](gold/heldout/README.md)).
>
> A second independent review (2026-12-14, also by an AI) checked two days of scheduled
> runs, closed most of round 1's open items and tested the live site with three kinds
> of reader: [`docs/reviews/2026-12-14-round2.md`](docs/reviews/2026-12-14-round2.md).
> It found that the label model over-rates two duplicated rules and that the safety
> screen's calibration is robust to the choice of control reactions for 27 of 28
> watch-list pairs.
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

## Quickstart (about two minutes, no network needed after the install)

```bash
git clone https://github.com/EmmaZhao422/pharma-event-radar && cd pharma-event-radar
python -m venv .venv && source .venv/bin/activate      # Python 3.11+; Windows: .venv\Scripts\activate
pip install -e ".[dev]"                                # ~15 s with a warm cache

make demo          # whole pipeline on saved real fixtures -> build/demo-site   (~15 s)
make serve-demo    # open http://127.0.0.1:8000
make test          # all offline, under a minute
```

No `make`? The same three steps are `python -m event_radar run-all --offline`,
`python -m http.server 8000 --directory build/demo-site` and `python -m pytest`.

What you should see: nine `[radar] <stage>: …` lines ending with
`DEMO site … written to build/demo-site/`, then a dashboard with a banner saying it
is a demo. The demo replays real captured responses (`tests/fixtures/`), so its
events and FAERS counts are real; only its prices are synthetic, and the site says so.
The demo writes only under `build/`; the committed real build in `site/dist/` and the
data in `data/` are not touched.

Work with the real data that is already in the repository (no fetching):

```bash
make site && make serve                                   # rebuild site/dist from data/raw and preview it
radar events --entity retatrutide --from 2026-07-01 --to 2026-09-30
radar events --entity "Eli Lilly" --type regulatory_approval --format md
```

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
| `TIINGO_API_KEY` | enables the price provider and therefore the event study (in Actions: the `eventstudy` workflow only) |
| `RADAR_NO_NETWORK=1` | every live request becomes an error (used by `make site` and the `site` workflow) |
| `ANTHROPIC_API_KEY` + `--llm` | optional LLM adjudication of low-confidence labels and a drafted brief summary, with a call/spend cap (`RADAR_LLM_MAX_CALLS`, `RADAR_LLM_MAX_USD`). Off by default; the pipeline is complete without it |

### GitHub Actions

* `.github/workflows/ci.yml` — ruff, pytest on Python 3.11–3.13, offline demo build.
* `.github/workflows/ingest.yml` — twice a day and on manual dispatch (with an optional
  backfill date): fetch the sources, commit `data/` and `site/dist/` back to `main`,
  publish `site/dist` to the `gh-pages` branch with the built-in `GITHUB_TOKEN`. It is
  the only workflow that contacts an event source (prices: `eventstudy`, below), and it has no push trigger.
* `.github/workflows/site.yml` — on pushes that change code, market config, gold
  labels or raw data: rebuild everything after ingest from the committed data with
  `RADAR_NO_NETWORK=1` and publish to `gh-pages`. It cannot fetch a source.
* `.github/workflows/eventstudy.yml` — manual dispatch and once a week: fetch daily
  prices from Tiingo with the secret `TIINGO_API_KEY`, run the pre-registered event
  study, commit derived statistics only, publish the site. It is the only workflow
  with the price key; `ingest` and `site` keep the committed event-study results.
  To run it: Actions → eventstudy → Run workflow.
* One setting is needed in practice: a contact for the User-Agent, stored as the
  repository **secret** `RADAR_CONTACT`. Without a contact that looks like an address SEC
  EDGAR answers 403 and SEC filings are not refreshed. Store it as a secret, not as a
  variable: GitHub prints variables in clear text in the public run log (the workflow
  reads the secret first and falls back to a variable of the same name). Everything else
  runs without secrets.
* A source that refuses the client three runs in a row (HTTP 401/403/451 or robots.txt)
  is asked again only once a week; the Sources page says so.

## What is in the box

| Component | Where | Notes |
|---|---|---|
| Market config | `markets/obesity.yaml`, `markets/alzheimers.yaml`, `markets/migraine.yaml` | drugs (INN, brands, code names, sponsor, stage), companies (aliases, listings, CIK), keywords, exclusions, safety watch-list |
| Entity linker | `src/event_radar/entities.py` | word boundaries, separator-tolerant code names, ambiguous aliases ("Lilly"), exclusion phrases, sponsor inference |
| Source adapters | `src/event_radar/sources/` | 24 adapters behind one interface; status of each in [`docs/sources.md`](docs/sources.md) |
| Event schema & taxonomy | `schema.py`, `taxonomy.py` | 17 event types; polarity per entity |
| Classifier | `classify/` | labeling functions + label model (EM) + TF-IDF/logistic regression with Platt calibration; CV, Brier, reliability, confusion matrix, Cohen's κ against `gold/` |
| Story clustering | `dedup.py` | MinHash + LSH, exact verification, registry-to-announcement linking, union-find, canonical item by authority |
| Importance | `importance.py` | six documented components, weights in one place, breakdown stored per event |
| Safety signals | `signals/` | PRR, ROR, χ², IC/IC025, EBGM/EB05, BH FDR, quarterly IC, change point; negative-control calibration and a class-excluded background (`calibration.py`) |
| Held-out evaluation | `classify/heldout.py`, `gold/heldout/`, [`docs/evaluation_protocol.md`](docs/evaluation_protocol.md) | seeded blind sample, classifier fingerprint, scoring with bootstrap intervals |
| Politeness and privacy | `net.py`, `robots.py`, `privacy.py` | RFC 9309 robots rules (no bypass), rate limits, personal data dropped at ingest |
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

`markets/migraine.yaml` (CGRP medicines) was added this way in the second review, in one
sitting and without touching Python; use it or `markets/alzheimers.yaml` as the template.

1. Copy `markets/migraine.yaml` to `markets/<id>.yaml` and set `id`, `name`, `description`.
2. Fill in companies (id, name, aliases, `ambiguous_aliases`, listings, `sec_cik`,
   `role`, `pure_play`) and drugs (`inn`, `brands`, `code_names`, `sponsor`, `stage`,
   `in_faers`, `faers_names`). Add `keywords`, `context_terms`, `exclusion_terms`, the query
   strings and the FAERS `watchlist_reactions` (MedDRA preferred terms, upper case).
   Three things that bite:
   * **`context_terms` must be specific to the disease.** A company name plus one context
     term makes an item relevant; "acute treatment" in the migraine file pulled in a
     schizophrenia approval by one of its companies.
   * **A short company name that is also a word or a surname belongs in
     `ambiguous_aliases`** ("Lilly"), which only counts next to a context term.
   * **`faers_names` is FDA's active-substance spelling**, suffix included for biologics
     (`ERENUMAB-AOOE`). A wrong spelling gives an empty safety table, and the Safety
     signals page says so.
3. Dry run, offline, in seconds:
   `radar run-all --market <id> --offline --data-dir build/data-<id> --site-out build/site-<id>`.
   This replays the saved captures, which were taken for the obesity market, so expect
   few events or none (general feeds only; another market's search results are not
   replayed). It proves that the file loads, every stage runs and the site builds.
4. Real run (fetches the sources; set `RADAR_CONTACT` first):
   `radar run-all --market <id> --data-dir data-<id> --site-out site/dist-<id> --since 2024-12-01`.
   One data directory per market. The GitHub workflows run the obesity market only.
5. Add a few alias tests to `tests/test_entities.py`, add the market to the parametrised
   test in `tests/test_e2e.py`, and start a gold file under `gold/<id>/`.

No Python changes are needed; `tests/test_e2e.py` runs two further markets to prove it.
Identifiers in the two example files (CIKs, tickers, code names) were written from
memory by an AI and are marked unverified in the files.

## Honest limitations

* **The event study is real since 2026-12-15, and it is a null result.** Daily adjusted
  closes come from Tiingo (key held only by the `eventstudy` workflow; raw prices are
  never committed). Under the pre-registered design, 82 of 251 analysable events remain
  after the confounding rule and no event type, polarity-signed group or rival
  spillover set is significant. The largest moves are real but mostly mislabeled or
  flagged as confounded, the registered cross-correlation adjustment turned out far
  too conservative, and an unregistered run was public for about ten minutes before the
  registered one. All of this is in `docs/eventstudy_results.md` and the deviations log
  of `docs/eventstudy_preregistration.md`. Event dates and types are AI-assigned.
* **Trial registry coverage is EU/EEA only.** ClinicalTrials.gov's robots.txt disallows
  `/api/`; since 2026-12-14 (owner's decision) trial events come from the EU CTIS public
  search instead (`ctis`). Trials with no EU/EEA site (much US phase 1 work, all
  China-only trials) are missing, CTIS has no primary completion date, and so far every
  trial event is a registry date from the first baseline, not an observed change. See
  [`docs/trial_sources.md`](docs/trial_sources.md).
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
* **Single-author, single-day code.** Tests cover the core logic but not
  every path; two endpoints used are undocumented (EDGAR full-text search, Nasdaq
  Nordic) and can change without notice.

### Added by the review of 2026-12-14

* **The label model's accuracy estimates are not accuracies.** Two approval rules are
  near-duplicates; the model counts them as independent, rates them 0.97 and the
  label-change rule they outvote 0.16. Against the types that source structure fixes it
  is 0.39 / 0.40 and 1.00. Labels of registry records are unaffected (structure decides
  first); a news headline saying "FDA approves" about a label supplement would be
  mislabelled. The rules stay frozen until the held-out sheet is scored. Quality page,
  `docs/methodology.md` addendum H.
* **The calibrated safety ratios depend on an AI-chosen control list.** Leaving out any
  one control or using a random half of the list changes the verdict for 1 of the 28
  watch-list pairs that sit above the null. That tests the choice among the listed
  controls, not whether the list is right.
* **Event study: per-event paths withheld pending a licence check of the price
  provider's terms (2026-12-14).** Aggregates and each event's CAR are published; daily
  series, model parameters and day-0 returns are not. Their earlier versions were removed
  from git history on 2026-12-14/15 (`docs/reviews/2026-12-14-round2.md`, "History rewrite").
  Not removed from history: three day-0 values in `docs/eventstudy_results.md` and 16
  robustness-model summary cells of a single event, which were taken out of the current
  files only afterwards (deviations log, item 7); a further rewrite is the owner's decision.
* **The SEC contact address is printed in public run logs** while it is stored as a
  repository variable; the workflow already prefers a secret of the same name.
* **A follow-up report is a second story**: the same approval can appear twice in a
  week's brief. Round-ups still reach the stream.
* **Coverage is still thin.** "What happened to CagriSema in six months" returns three
  papers and one trial registration; the pages now say that a short list is a coverage
  gap, not a quiet period.

### Added by the review of 2026-12-12

* **The safety screen flags things that should show nothing.** 13 of 79 pairs of a
  watched drug with a reaction that has no known link to it (colds, sprains,
  toothache) meet the screening rule. The "no effect" level of the ROR is not 1 and
  differs up to fivefold between drugs (0.23 to 1.21), so a raw ratio below 1 is not
  reassurance. Calibrated and class-excluded ratios are in `signals.json`; the
  negative-control list was chosen by an AI and needs a clinician.
* **SEC filings are not refreshed by the scheduled run** until `RADAR_CONTACT` is set
  (HTTP 403 from the runner). *Update 2026-12-14: set by the owner; the SEC sources
  answer 200 since the run of 2026-12-15 03:17 UTC (review round 2).*
* **robots.txt was once not honoured**: a standard-library parser bug on Python 3.12
  let the first Actions run fetch ClinicalTrials.gov's API. Fixed, data removed, see
  the review (C1).
* **One set of numbers in the first results could not be reproduced** (weak-label
  cross-validation); the addendum in `docs/first_results.md` has the reproducible ones.
* **The event study is still not real.** It is verified against textbook formulas on
  synthetic data and has never seen a market price; more tests do not change that.
  *(Superseded on 2026-12-15: see the first limitation above.)*

## Who did what

* **Emma Zhao** conceived the project, chose the market and the requirements
  (methods, sources, outputs, the no-secrets constraint), and owns the repository.
* **Claude (an AI model by Anthropic)** wrote the initial code, tests, market configs,
  documentation and this README on **2026-12-12**, at Emma's direction, working from
  real payloads captured the same day. A separate AI research pass collected the
  source notes and the 37 dated seed events. Claude also ran the first live ingest
  and produced the numbers in `docs/first_results.md`.
* **A second AI session (Claude) reviewed the result the same day** without having
  written it: re-derived the statistics independently, fixed what
  `docs/reviews/2026-12-12-round1.md` lists as fixed, added the calibration analyses,
  the held-out protocol and the documentation addenda. A separate AI session
  redesigned the front-end. None of this is a human review.
* **Not yet verified by a human — Emma's checklist:**
  1. `markets/obesity.yaml`: every alias, code name, CIK, ticker and stage (several
     code names came from memory).
  2. `gold/obesity/*.csv`: relabel by hand; then freeze a held-out set before
     touching the rules again.
  3. The statistics: re-derive one PRR/ROR/IC row from `data/derived/signals.csv` by
     hand; read `signals/disproportionality.py` and `eventstudy/core.py` against
     `docs/methodology.md`; check the references (written from memory).
  4. The first real event-study table (`docs/eventstudy_results.md`, AI-run on
     2026-12-15): its "Decisions that are the owner's", and that each ticker is the
     intended security.
  5. Decide the robots.txt question for ClinicalTrials.gov and the contact address
     for SEC (`docs/sources.md`, `docs/roadmap.md`).
  6. Licences in `DATA_LICENSE.md`, in particular the Nasdaq Nordic endpoint and the
     trade-press excerpts.
  7. Read ten random events on the dashboard and follow their links.
  8. Label the held-out sheet blind (`gold/heldout/README.md`, about 2–3 hours) and
     find a second person for 40 rows.
  9. Read "Decisions that are the owner's" at the end of the review; set
     `RADAR_CONTACT`; have a clinician look at `negative_control_reactions` in
     `markets/obesity.yaml`.

## Repository layout

```
src/event_radar/     package (see CLAUDE.md for a module map)
markets/             market definitions (YAML)
gold/                AI-labeled development labels + labeling guide; gold/heldout = frozen blind sheet
tests/               tests; tests/fixtures = real captured payloads with provenance
data/raw/            append-only raw records, one gzip JSONL per source and day
data/derived/        events, signals, event study, reports, briefs
data/state/          seen-indexes, source health, adapter state
site/dist/           last built site (also published to gh-pages)
docs/                methodology, sources, data contract, roadmap, first results, evaluation protocol, reviews/
scripts/             synthetic demo price generator, held-out sheet drawer
build/               demo output (git-ignored)
```

## Licence

Code: MIT (`LICENSE`). Data: see `DATA_LICENSE.md` — third-party data keep their own
terms.
