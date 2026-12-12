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
| Daily prices in general | nothing in git: `data/prices/` is git-ignored | Most price vendors forbid redistribution. Only derived statistics (abnormal returns, CARs) are published |
| `tests/fixtures/prices_synthetic/` | generated random walks | Synthetic, not market data |

Personal data: the pipeline stores no author e-mail addresses, no recall-firm street
addresses and no reviewer names. PubMed/Europe PMC author names (public bibliographic
data) are kept in raw records only.

If you are a rights holder and want something removed, open an issue.
