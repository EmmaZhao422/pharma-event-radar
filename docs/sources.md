# Sources

Status of every adapter as of **2026-12-12**. "Live-tested" means the adapter was run
against the real service from the build sandbox through the project's own polite
client (generic User-Agent, robots.txt honoured) and its output inspected. Run
`radar sources` for the current list; the dashboard's *Source health* page shows the
outcome of the last ingest.

| id | What | Tier | Status | Backfill |
|---|---|---|---|---|
| `openfda_drugsfda` | Drugs@FDA approvals and supplements | regulator | live-tested | full history |
| `openfda_label` | SPL label versions (with "recent major changes") | regulator | live-tested | current versions only |
| `openfda_enforcement` | recall enforcement reports | regulator | live-tested | since 2012 |
| `openfda_shortages` | FDA drug shortage list | regulator | live-tested | current list |
| `faers` | FAERS report counts (dataset for safety signals) | regulator | live-tested | configured window (2018→) |
| `fda_press`, `fda_medwatch`, `fda_recalls` | FDA RSS feeds | regulator | live-tested | ~20 items each, no history |
| `ema_news` | EMA news RSS | regulator | live-tested | ~11 items |
| `federal_register` | Federal Register API | regulator | live-tested | full text since 1994 |
| `ctis` | EU CTIS public trial search, snapshot diffs (trial source since 2026-12-14; EU/EEA trials only) | regulator | live-tested (undocumented endpoint) | baseline of current records; milestone dates from 2024 |
| `ctgov` | ClinicalTrials.gov API v2, snapshot diffs | regulator | **blocked** (robots.txt), fixture-tested, **switched off** 2026-12-14 | — |
| `sec_edgar` | 8-K / 6-K of market companies + filing text | company filing | live-tested | ~1,000 most recent filings per company |
| `sec_fts` | EDGAR full-text search for market drugs, any registrant | company filing | live-tested (undocumented endpoint) | since 2001 |
| `nasdaq_nordic` | Nasdaq Nordic issuer announcements (Novo Nordisk, Zealand) | company PR | live-tested (undocumented endpoint) | date-range queries |
| `company_ir` | IR feeds listed in the market config | company PR | untested-live (Lilly feed answered 403) | feed depth |
| `prnewswire_pharma` | PR Newswire pharmaceuticals RSS | company PR | live-tested | ~15 hours of items |
| `europepmc` | Europe PMC REST API (PubMed-indexed literature) | journal | live-tested | any date range |
| `pubmed` | NCBI E-utilities | journal | **blocked** (robots.txt), fixture-tested, disabled | — |
| `statnews`, `biopharmadive`, `drugscom_approvals` | trade-press RSS | trade press | live-tested | feed depth (days) |
| `google_news` | Google News RSS search | aggregator | **blocked** (robots.txt + feed licence), fixture-tested, disabled | — |
| `gdelt` | GDELT DOC 2.0 API | aggregator | untested-live (HTTP 429), disabled | 3 days per call |
| `prices` | daily prices, pluggable providers | dataset | live-tested with Tiingo since 2026-12-15 (see below) | provider dependent |

## The polite client

`event_radar/net.py` is the only code that opens network connections:

* honest `User-Agent` (`RADAR_USER_AGENT`, or `RADAR_CONTACT` embedded, or the
  repository URL in GitHub Actions);
* per-host minimum interval (0.35–6 s depending on the source);
* retries with exponential backoff on 429/5xx/connection errors only, `Retry-After`
  honoured, never on other 4xx;
* conditional GET with an ETag / Last-Modified disk cache;
* **robots.txt is always enforced** (RFC 9309: 4xx for robots.txt = no restrictions,
  5xx or unreachable = disallow all). There is no parameter to skip the check.

## Sources blocked by robots.txt — a decision for the owner

Four hosts publish a robots.txt that disallows the paths this project would use:

| Host | robots.txt (2026-12-12) | Consequence here |
|---|---|---|
| `clinicaltrials.gov` | `Disallow: /api/` | `ctgov` fetches nothing live; the adapter (snapshot + diff) is tested on real API responses captured by a GitHub Actions probe |
| `eutils.ncbi.nlm.nih.gov` | `Disallow: /` | `pubmed` disabled; Europe PMC (same PMIDs) is used instead |
| `query1.finance.yahoo.com` | `Disallow: /` | Yahoo chart provider fetches nothing; no keyless price source remains |
| `news.google.com` | `Disallow: /` except a short allow-list that excludes `/rss/` | `google_news` disabled; the feed's own copyright line also limits it to personal feed readers |

ClinicalTrials.gov's API v2 and NCBI's E-utilities are *documented public APIs* whose
operators publish usage policies for programmatic clients; many practitioners read
their robots.txt as aimed at crawlers of the web pages, not at API clients. That is a
reasonable position, but it is a judgment about someone else's server, so this
project does not make it silently: the shipped client refuses, the adapters stay in
the code base with tests, and the owner decides. The build environment that produced
the first version also refused to override robots.txt. Options, in order of
preference: (1) ask NLM (ClinicalTrials.gov help desk) whether API v2 clients are
expected to honour `Disallow: /api/`; (2) use the AACT database (CTTI's daily copy of
ClinicalTrials.gov) or EU CTIS as the trial source; (3) keep Europe PMC for literature.

## Prices

The event study needs daily prices for about a dozen symbols and nothing keyless is
both free and permitted:

* **Stooq**: since 2026 the CSV endpoint returns a JavaScript browser check / API-key
  notice to automated clients (captured in `tests/fixtures/prices/`); marked blocked.
* **Yahoo Finance chart endpoint**: returns data to any client but is unofficial and
  its robots.txt disallows everything; the parser is tested on real payloads, the
  provider does not fetch.
* **Tiingo** (`TIINGO_API_KEY`, free plan): official end-of-day API,
  `api.tiingo.com/tiingo/daily/<ticker>/prices`, token in the `Authorization` header.
  **Run live since 2026-12-15** from the `eventstudy` workflow: all eleven symbols
  resolved (SPY, XBI, LLY, NVO, AMGN, PFE, RHHBY, AZN, VKTX, GPCR, HIMS), 761 daily bars
  each from 2023-12-01, one request per symbol. Substitutions: Novo Nordisk is measured
  on the NYSE ADR **NVO** (the Copenhagen B share `NOVO-B.CO` is not on Tiingo; the ADR
  return includes the DKK/USD move), Roche on the OTC ADR **RHHBY**; AstraZeneca (AZN)
  and Structure (GPCR) are ADRs/ADSs as well. Zealand Pharma (Copenhagen only) has no
  symbol. Only resolution was checked, not that each ticker is the intended security:
  a human should confirm that once.
  *What was checked on 2026-12-15.* `api.tiingo.com/robots.txt` redirects to
  `www.tiingo.com/robots.txt`, which disallows only `/admin`; the API paths are allowed.
  Tiingo's pricing page describes the individual plans as "Internal Use Only" and
  explains that as: the data are for your own use and may not be displayed to or shared
  with another person or organization; redistribution needs a separate agreement. The
  full terms-of-use page (`app.tiingo.com/terms`) answers automated clients with a
  browser check and **was not read**. Consequences here: raw prices are never
  committed, cached or uploaded as an artifact (they exist only on the runner during
  the `eventstudy` job); the repository publishes derived statistics only. The
  per-event abnormal-return paths, which together with the published alpha and betas
  would have let a reader approximate 21 daily returns around each event, are
  **withheld since 2026-12-14 pending a licence check of the provider's terms**, as
  are each event's alpha, betas, residual volatility, day-0 abnormal return and
  robustness-model CARs (`event_radar/eventstudy/publish.py`). Whether they may come
  back is the owner's call (see `docs/eventstudy_results.md`, "Decisions").
* **CSV**: drop files into `data/prices/<SYMBOL>.csv`
  (`date,open,high,low,close,adj_close,volume`).

`data/prices/` is git-ignored and is not cached between runs. Only the `eventstudy`
workflow holds the key (manual dispatch and a weekly run); `ingest` and `site` have no
prices and keep the committed event-study results as they are. The offline demo uses
clearly labeled synthetic prices.

## Notes per source

* **openFDA.** Query Drugs@FDA by `products.active_ingredients.name`, not by
  `openfda.generic_name`: the harmonized `openfda.*` fields found 1 of 6 semaglutide
  applications on 2026-12-12 (a test pins three known application numbers). FAERS is
  queried by `patient.drug.activesubstance.activesubstancename`. Count queries accept
  `limit` up to 999 without a key. Limits without a key: 240 requests/minute and
  1,000/day **per IP** — shared GitHub runners can exhaust this; set
  `OPENFDA_API_KEY`. The FAERS adapter makes one request and stops when the quarterly
  data version is unchanged.
* **Drugs@FDA lags.** Approval letters post days after the action; company
  announcements are faster. Events keep the action date; `fetched_at` shows when we saw it.
* **SEC EDGAR.** `data.sec.gov/submissions` is the documented API. For each new 8-K/6-K
  the primary document is fetched once (≤ 3 requests/second) and the text after the
  first "Item x.xx" (or after the 6-K cover page) is stored as an excerpt of at most
  1,200 characters. Filings of diversified companies are kept only if the excerpt
  mentions a market drug or keyword; earnings releases (Item 2.02) of incumbents are
  always kept because they confound event windows. 6-Ks of issuers covered by Nasdaq
  Nordic are skipped (same news, better headlines there). SEC asks for a contact in
  the User-Agent: set the repository secret `RADAR_CONTACT` (a secret, because a
  variable's value is printed in the public run log).
* **Nasdaq Nordic.** Undocumented JSON service behind Nasdaq's public news pages, terms
  not reviewed. Housekeeping categories (buy-backs, managers' transactions, AGM
  notices) are dropped; "Inside information" items are always kept.
* **RSS feeds** hold hours to days of items. Run at least daily; nothing can be
  backfilled. PR Newswire carries translated duplicates, removed by a small language screen.
* **Europe PMC.** The market config restricts the query to RCTs, meta-analyses and
  phase II/III trials so the stream is not flooded; widen `europepmc_query` if you
  want commentary and reviews.
* **Company IR.** Most corporate newsrooms sit behind bot protection (Lilly, Pfizer,
  Viking, AstraZeneca, Zealand, GlobeNewswire, Business Wire answered 403 or a
  challenge page). Not worked around; SEC filings and Nasdaq Nordic cover the issuers.
* **Not covered:** China (NMPA/CDE are not machine-readable), court dockets (PACER),
  payer formularies, conference abstracts.

## How to add a source

1. Capture a real response and save it under `tests/fixtures/<area>/`; add a line to
   `tests/fixtures/README.md` (URL, date, trimmed or not) and a pattern to
   `tests/fixtures/manifest.yaml`.
2. Subclass `SourceAdapter` (`sources/base.py`) — or `RssAdapter` for a feed — and set
   `id`, `name`, `tier`, `status`, `license_note`, `docs_url`.
3. `fetch(ctx)` yields `self.record(ctx, resp, record_id, kind, payload)`;
   `to_events(rec, ctx)` returns `self.event(...)` objects. Keep `to_events` a pure
   function of the record.
4. Register the class in `sources/__init__.py::ALL_SOURCES`.
5. Add a test in `tests/test_sources.py` that runs the adapter through `ReplayClient`.
6. Document it in the table above. If you could not run it live, say so in
   `status_note` — the dashboard prints it.

## Addendum 2026-12-12 (review round 1): robots.txt enforcement, corrected

*Appended, not rewritten; the sections above describe the first build.*

* **What went wrong.** The first scheduled-style run on GitHub Actions (Python 3.12,
  2026-12-12T14:53Z) fetched `clinicaltrials.gov/api/v2/studies` (5 requests, 327
  studies) although that host's robots.txt says `Disallow: /api/`. Cause:
  `urllib.robotparser` in Python 3.11/3.12 drops a group when a blank line follows
  `User-agent:`, which is how ClinicalTrials.gov writes its file; Python 3.13 (the
  build sandbox) parses it correctly, so the adapter looked "blocked" there.
* **What changed.** robots.txt is now parsed by `event_radar/robots.py` (RFC 9309:
  groups, longest match, `*` and `$`), with the real ClinicalTrials.gov file as a
  regression fixture; CI runs it on 3.11, 3.12 and 3.13. In addition a 429 for
  robots.txt, and an HTML page served in its place, now mean "do not fetch".
  There is still no bypass.
* **Data.** The 327 raw records, the snapshot state and the 386 derived events were
  removed from `main`, and from git history on 2026-12-14/15 (the ingest commit, formerly
  `6b435bd`, is now `92bcda7` and no longer carries them).
  ClinicalTrials.gov data are public-domain; the issue was the access path, not the
  content. Whether to exempt the documented API is still the owner's decision
  (see "Sources blocked by robots.txt" above).
* **Lilly IR feed.** `investor.lilly.com` answers 403 to this client for both
  robots.txt and the feed; the URL was removed from `markets/obesity.yaml` so the
  pipeline stops asking twice a day.
* **SEC on GitHub Actions.** `data.sec.gov` and `efts.sec.gov` answered 403 to the
  Actions runner (they answered 200 to the build sandbox). SEC asks for a User-Agent
  with a contact address; the workflow sends the repository URL unless the repository
  variable `RADAR_CONTACT` is set. Until the owner sets it, SEC filings are not
  refreshed by the scheduled run (the Source health page shows the failure).
  *2026-12-14:* the owner set a contact and both SEC sources answer 200 from the
  runner, so the 403 was the User-Agent, not the runner's address range. The repository
  URL alone as contact is still refused (checked from the review sandbox). The workflow
  now prefers a **secret** of the same name; see review round 2, H3.
* **Back-off.** A source that refuses this client three runs in a row (HTTP 401, 403,
  451 or a robots.txt disallow) is asked again only every seven days, at once when a
  contact is newly configured, or on `radar ingest --only <id>`. Transient failures
  (5xx, timeouts) are retried on every run. `pipeline.BACKOFF_AFTER`, `BACKOFF_DAYS`.
* **Data minimisation.** `event_radar/privacy.py` drops personal fields (reviewer and
  contact names, phone numbers, bylines) and e-mail addresses before a raw record is
  stored, and removes e-mail addresses from event titles and summaries. A future
  adapter for the openFDA Complete Response Letter archive inherits this.

## Addendum 2026-12-14: trial source changed to EU CTIS

*Appended, not rewritten. Written by Claude (AI) at the owner's direction.*

* **Decision.** On 2026-12-14 the owner decided not to exempt the ClinicalTrials.gov API
  from its robots.txt and to use permitted alternatives. This settles "Sources blocked by
  robots.txt" above for that host: option (2). `ctgov` is switched off
  (`enabled_by_default = False`); its host is no longer asked for robots.txt twice a day.
* **What replaced it.** `ctis` reads the public search of the EU Clinical Trials
  Information System: no robots.txt on the host (HTTP 404), no account, 4 requests per
  run. First run 2026-12-15T03:22Z: 132 trials, 258 dated events. Evidence for this and
  for the eight other candidates (AACT now needs an account; WHO ICTRP's portal disallows
  robots; ChiCTR, China's CDE registry and Lilly's pipeline page refuse automated clients)
  is in [`trial_sources.md`](trial_sources.md).
* **Limits a reader must know.** EU/EEA trials only, so United States-only and China-only
  trials are missing; no primary completion date; no reason-stopped field; the endpoint is
  undocumented. The first run is a baseline, so every trial event so far is a registry
  date (registered, started, ended), not an observed change.
* **Client.** `PoliteClient.post_json` (the search accepts only POST) enforces robots.txt
  exactly as `get` does. A robots.txt that starts with a byte-order mark and is served
  without a charset used to be read as "no rules"; fixed in `robots.py` after it let a
  probe fetch two pages of `trialsearch.who.int` (`Disallow: /`). No data was kept.
