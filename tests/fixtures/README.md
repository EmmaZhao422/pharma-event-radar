# Test fixtures

Real responses captured on **2026-12-12**, replayed by `ReplayClient` through
`manifest.yaml`. Three capture routes:

* **sandbox** — fetched from the build sandbox through the project's polite client
  (generic User-Agent, robots.txt honoured); untruncated unless noted.
* **actions probe** — captured by a GitHub Actions run of the repository owner at
  2026-12-12T09:23Z; payloads were cut at 30 kB by the probe, so they are repaired
  here (cut back to the last complete record) and marked REPAIRED.
* **research** — captured by the project's research pass the same day; some are trimmed
  by hand and carry a `_fixture_note` field saying exactly how.

Nothing in these files is invented, with two labeled exceptions: `prices_synthetic/` (generated)
and the numeric values inside `prices/yahoo_chart_*.json` (replaced by synthetic numbers; see the table).
Personal data found in the first captures was removed in review round 1
(`docs/reviews/2026-12-12-round1.md`); `tests/test_hygiene.py` keeps it out.

| File | Source URL (abridged) | Route | Notes |
|---|---|---|---|
| `openfda/drugsfda_{semaglutide,tirzepatide,orforglipron}.json` | `api.fda.gov/drug/drugsfda.json?search=products.active_ingredients.name:"…"&limit=100` | sandbox | full |
| `openfda/enforcement_semaglutide.json` | `api.fda.gov/drug/enforcement.json?search=product_description:"semaglutide"&sort=report_date:desc&limit=100` | sandbox | full (60 reports) |
| `openfda/shortages_semaglutide.json` | `api.fda.gov/drug/shortages.json?search=generic_name:"semaglutide"` | sandbox | full |
| `openfda/label_tirzepatide.json` | `api.fda.gov/drug/label.json?search=openfda.substance_name:"TIRZEPATIDE"&limit=20` | sandbox | TRIMMED to the fields the adapter reads (original 1.6 MB); values verbatim |
| `faers/faers_all_dates.json`, `faers_bg_reactions.json` | `api.fda.gov/drug/event.json?search=receivedate:[20180101 TO 20991231]&count=…` | sandbox | full |
| `faers/faers_semaglutide_*.json` | same, with `patient.drug.activesubstance.activesubstancename:"SEMAGLUTIDE"` (+ one reaction) | sandbox | full |
| `faers/faers_reaction_*_dates.json` | same, one MedDRA term, any drug | sandbox | full |
| `faers/faers_class_*.json` | same, with `(activesubstancename:"SEMAGLUTIDE" OR …"TIRZEPATIDE" OR …"LIRAGLUTIDE" OR …"ORFORGLIPRON")` (+ one reaction): reports naming any watched drug | sandbox (review round 1) | full |
| `misc/robots_clinicaltrials_gov.txt` | `clinicaltrials.gov/robots.txt` | sandbox (review round 1, curl) | full; regression fixture for the robots parser |
| `sec/sec_submissions_{lilly,viking}.json` | `data.sec.gov/submissions/CIK….json` | sandbox | full |
| `sec/sec_lilly_8k_*.htm`, `sec_viking_8k_20260922.htm`, `sec_fts_exhibit_crbp.htm` | `www.sec.gov/Archives/edgar/data/…` | sandbox | full documents |
| `sec/sec_fts_search.json` | `efts.sec.gov/LATEST/search-index?q="orforglipron" OR "Zepbound"&forms=8-K,6-K&…` | sandbox | full (12 hits) |
| `rss/fda_press.xml`, `fda_medwatch.xml`, `fda_recalls.xml` | `www.fda.gov/…/rss-feeds/…/rss.xml` | sandbox | full |
| `rss/ema_news.xml` | `www.ema.europa.eu/en/news.xml` | sandbox | full |
| `rss/statnews.xml`, `biopharmadive.xml`, `drugscom_approvals.xml`, `prnewswire_pharma.xml` | publisher feeds | sandbox | feed documents (headlines + short excerpts). `statnews.xml` TRIMMED in review round 1: `content:encoded` article bodies, bylines and e-mail addresses removed |
| `rss/google_news_search.xml` | `news.google.com/rss/search?q=Wegovy+OR+Zepbound+when:7d…` | actions probe | REPAIRED: cut after the last complete `<item>` (22 items), closing tags added. Parser test only; the adapter is disabled |
| `misc/federal_register_glp1.json` | `federalregister.gov/api/v1/documents.json?conditions[term]="GLP-1"&…&per_page=3` | sandbox | full (3 documents) |
| `misc/nasdaq_nordic_novo.json` | `api.news.eu.nasdaq.com/news/query.action?…company=Novo Nordisk A/S…&limit=200` | sandbox | TRIMMED to the first 80 items |
| `literature/europepmc_search.json` | `ebi.ac.uk/europepmc/webservices/rest/search?query=…&pageSize=3` | sandbox | full (3 results) |
| `literature/pubmed_esearch_glp1_obesity.json`, `pubmed_esummary_43158394.json` | NCBI E-utilities | research | full; parser test only (adapter disabled) |
| `ctis/ctis_search_retatrutide_orforglipron.json` | `POST euclinicaltrials.eu/ctis-public-api/search` with `containAny: "retatrutide, orforglipron"`, page size 100 (captured 2026-12-15T03:21Z, HTTP 200, 30,491 bytes) | shell probe, robots.txt checked first (404 = no restrictions) | all 23 records; TRIMMED: the free-text `endPoint` and `primaryEndPoint` fields removed. The search record carries no contact persons |
| `misc/robots_trialsearch_who_int.txt` | `trialsearch.who.int/robots.txt` (2026-12-15) | shell probe | the UTF-8 byte-order mark and the two lines as served (`User-agent: *`, `Disallow: /`); line endings not preserved. Regression fixture for the BOM bug |
| `ctgov/ctgov_v2_obesity_page1.json` | `clinicaltrials.gov/api/v2/studies?…&fields=…` | research | 8 studies, field subset requested from the API |
| `ctgov/ctgov_v2_full_study.json` | `clinicaltrials.gov/api/v2/studies?query.cond=obesity&query.intr=semaglutide&pageSize=2` | actions probe | REPAIRED: first complete study object only. REDACTED in review round 1: investigator and contact names, phone numbers, e-mail address removed |
| `prices/yahoo_chart_{lly,gspc,novo_cph}.json` | `query1.finance.yahoo.com/v8/finance/chart/…?range=1mo&interval=1d` | research / actions probe | structure of the real response; **all price and volume values replaced by SYNTHETIC numbers** in review round 1 (vendor prices are not redistributed). Parser test only (provider does not fetch) |
| `prices/stooq_blocked_page.html` | `stooq.com/q/d/l/?s=lly.us&i=d` | actions probe | the browser-check page Stooq returns to automated clients |
| `prices_synthetic/*.csv` | — | generated | **SYNTHETIC** random walks from `scripts/make_synthetic_prices.py`; used only by the offline demo's event study |

Offline behaviour: a URL with no manifest entry gets an HTTP 404 flagged
`from_fixture`, which adapters treat as "nothing for this query". That is why the demo
has FAERS counts for semaglutide only and SEC filings for two companies only.
