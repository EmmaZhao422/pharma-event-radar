# Data licence note

The MIT licence in `LICENSE` covers the **code** only. Everything under `data/`,
`site/dist/data/` and `tests/fixtures/` is third-party data or derived from it, and
keeps the terms of its source. This file is a good-faith summary written on
2026-12-12, not legal advice; re-read the linked terms before redistributing anything.

| Source | What is stored here | Terms as understood |
|---|---|---|
| openFDA (Drugs@FDA, labels, enforcement, shortages, FAERS counts) | selected fields, counts | Public domain / CC0 "unless otherwise noted"; carry FDA's disclaimer: do not rely on openFDA to make decisions regarding medical care. https://open.fda.gov/license/ |
| FDA RSS feeds, Federal Register | headline, link, short description | US government works, public domain |
| EMA news feed | headline, link, short description | Reuse allowed with acknowledgement of the source (EMA copyright notice) |
| SEC EDGAR | filing index fields and an excerpt of each 8-K/6-K (max 1,200 characters) | Public filings, free to reuse; fair-access policy applies to fetching |
| ClinicalTrials.gov (fixtures only) | registry fields | Public; NLM asks for attribution |
| Europe PMC / PubMed | bibliographic metadata (no abstracts) | Europe PMC metadata is free to reuse |
| Nasdaq Nordic company announcements | headline, category, timestamp, link | Issuer disclosures; **terms of the endpoint were not reviewed** |
| STAT, BioPharma Dive, Drugs.com, PR Newswire feeds | headline, link, excerpt of at most 1,200 characters | © the publishers / issuers. Kept as short quotations with a link for research use; no article text is stored. Remove on request |
| Google News RSS (one test fixture) | headline, publisher, link | The feed's copyright line limits it to personal feed readers; the adapter is disabled and the fixture exists only to test the parser |
| Yahoo Finance chart (three small test fixtures) | 21 daily bars per symbol | Unofficial endpoint, no licence. Not fetched by the pipeline (robots.txt disallows); fixtures exist only to test the parser |
| Daily prices (Tiingo end-of-day API, from 2026-12-15) | nothing in git, in a cache or in an artifact: `data/prices/` is git-ignored and exists only on the workflow runner | Tiingo's individual plans are for internal use: no display or sharing of the data, redistribution by separate agreement (pricing page read 2026-12-15; the full terms page could not be read by an automated client). Only derived statistics are published: for each event the CAR of the registered model over the two windows with its standard error, t and p; aggregated means, test statistics and intervals; and which symbols resolved over which dates. **Per-event paths withheld pending a licence check of the price provider's terms; 2026-12-14**: the daily abnormal-return and CAR series around each event, each event's market-model alpha, betas and residual volatility, its day-0 abnormal return and its robustness-model CARs are no longer written to any committed or published file (`event_radar/eventstudy/publish.py`), because daily returns could be approximated from them. They were public from 2026-12-15 03:32 UTC until the commit that added this sentence; the earlier versions were removed from git history on 2026-12-14/15 (`docs/reviews/2026-12-14-round2.md`, "History rewrite") |
| `tests/fixtures/prices_synthetic/` | generated random walks | Synthetic, not market data |

Personal data: the pipeline stores no author e-mail addresses, no recall-firm street
addresses and no reviewer names. PubMed/Europe PMC author names (public bibliographic
data) are kept in raw records only.

If you are a rights holder and want something removed, open an issue.

## Addendum 2026-12-12 (review round 1)

* The sentence above, "the pipeline stores no author e-mail addresses … and no
  reviewer names", was true of the pipeline's output but not of the test fixtures:
  one ClinicalTrials.gov fixture held investigator names, phone numbers and an e-mail
  address, and the STAT feed fixture held bylines, e-mail addresses and article
  bodies. They were removed (`docs/reviews/2026-12-12-round1.md`, H2/H3) and
  `tests/test_hygiene.py` now fails the build if such data returns. The earlier
  versions remained in git history until the history rewrite of 2026-12-14/15
  (`docs/reviews/2026-12-14-round2.md`, "History rewrite").
* Trade-press, wire and company feeds (STAT, BioPharma Dive, Drugs.com, PR Newswire):
  from this date only items relevant to the market are stored, with an excerpt of at
  most **300** characters (not 1,200). Raw files of 2026-12-12 still contain 89
  off-topic headline-plus-teaser records from the first runs.
* The three Yahoo chart fixtures now contain synthetic values in the real response
  structure; no vendor price is in the repository.
* ClinicalTrials.gov records fetched on 2026-12-12 by a robots-parser bug were
  removed from `main` (finding C1). The fixture files from the research probe remain,
  redacted.
* FAERS: class-level count responses (reports naming any watched drug) were added as
  fixtures; public domain like the other openFDA counts.

