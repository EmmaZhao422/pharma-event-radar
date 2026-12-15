# Trial sources: what is permitted, what was chosen

Written 2026-12-14/15 by Claude (AI) at the owner's direction. Not reviewed by a human.

**Decision (Emma Zhao, 2026-12-14 22:10 ET).** ClinicalTrials.gov's robots.txt disallows
`/api/`, so the project does not use that API and takes trial-registry changes from
permitted alternatives. This page records what each alternative answered when it was
actually requested, and why EU CTIS was implemented.

## Method

Every host below was asked from a shell on 2026-12-15 between 03:10 and 03:22 UTC, with
the User-Agent `event-radar/0.1 (public-data research pipeline; ...)` (no browser string,
no contact data). For each host `/robots.txt` was requested first, in its own request,
and parsed with `event_radar/robots.py`; the path was requested only if the rules allowed
it, once, with a 2 s pause. Responses were read up to a size cap. "Unverified" marks what
was not observed. 42 page or script requests plus one robots.txt request per host, across 11 hosts.

**One mistake during the probe, disclosed.** `trialsearch.who.int/robots.txt` is
`Disallow: /` behind a UTF-8 byte-order mark and is served without a charset. The HTTP
library decoded it as ISO-8859-1, the mark hid the `User-agent` line, and the parser saw
no rules. Two pages of that host (the start page and one trial page) were fetched before
this was noticed. Nothing from them was kept or used. The same flaw existed in
`PoliteClient` (it reads `response.text`); `robots.py` now strips the mark in both
forms, with the file as a regression fixture (`tests/test_ctis.py`).

## Verdicts

| Candidate | robots.txt for the path used | Auth | Observed | Fields for our events | Terms | Verdict |
|---|---|---|---|---|---|---|
| **EU CTIS** public search, `POST euclinicaltrials.eu/ctis-public-api/search` | no robots.txt (404) → no restrictions | none | 200 JSON; 100 records per page honoured; "semaglutide" 112 trials, 237,796 bytes for 100; all 15 market terms in one query: 3 pages | status (12 public codes), phase, decision / EU start / EU end / global end dates, enrollment, sponsor + sponsor type, products, countries with per-country status, results flag, last-updated date. **No** primary completion date, **no** reason stopped | EMA public registry (Regulation 536/2014). The JSON search is the portal's own backend, **not a documented API**; no terms page was found for it (unverified) | **USE** (implemented: `ctis`) |
| EU CTIS per-trial record, `GET /ctis-public-api/retrieve/{number}` | as above | none | 200 JSON, 316,887 bytes for one trial; 227 document entries | everything, including trial events and contact persons | as above | **SKIP for now**: large, and carries personal contact data we have no use for |
| **AACT** (CTTI's daily copy of ClinicalTrials.gov), `aact.ctti-clinicaltrials.org` | robots.txt 200 with a comment only → no restrictions | **account required**: `/snapshots` → 302 to `/session/new`; sign-up asks first name, last name, e-mail, password | `/landing` 200; `/downloads`, `/pipe_files`, `/download`, `/static/exported_files/daily`, `/data_dictionary` all 404 (the pre-2026 static download pages are gone) | by its own description: all protocol and results data, 40+ tables, refreshed daily, "530K+ registered studies" | terms not visible without an account (unverified); dump size not observable without an account (unverified; the reviewer recalls gigabyte-scale archives from earlier years, from memory only) | **MAYBE**: the only route with full ClinicalTrials.gov content (US trials, primary completion dates, why-stopped). Needs the owner to create an account and read the terms. See "If AACT is added" |
| **WHO ICTRP** search portal, `trialsearch.who.int` | **`Disallow: /`** | none | (fetched by mistake, see above; discarded) | 20-item WHO data set, weekly | WHO terms on `www.who.int/.../downloading-records-from-the-ictrp-database` (200): free download "from the Search Portal", attribution, keep current, no commercial use | **SKIP**: the only download route is the host that disallows robots |
| **EU Clinical Trials Register** (EudraCT), `www.clinicaltrialsregister.eu/ctr-search/search?query=` and `/ctr-search/rest/download/summary` | no robots.txt (404) → no restrictions | none | 200 HTML, 95 trials for "semaglutide"; text download 200, 18,560 bytes for one page of 20 | status per country, sponsor, start date, results link | EMA public register | **SKIP**: legacy. The page itself says trials under Regulation 536/2014 are in CTIS; records read "Trial now transitioned". Useful only for history before 2023 |
| **ISRCTN** API, `www.isrctn.com/api/query/format/default?q=` | `Disallow: /search` only → `/api/` allowed | none | 200 XML, 18 trials for "semaglutide", 57,733 bytes for 3 | recruitment dates, end date, target and final enrolment, sponsor, phase; includes contact names and e-mail addresses (would need redaction) | not reviewed (unverified) | **MAYBE, low value**: 18 trials, mostly academic UK studies |
| **ChiCTR**, `www.chictr.org.cn` | no robots.txt (404) | search needs a browser | start page 200; `/searchproj.html` → **405** block page from the site's web application firewall | n/a | n/a | **SKIP (gated)**: a refusal is not worked around |
| China CDE registry, `www.chinadrugtrials.org.cn` (not on the list; checked because of the China interest) | http: robots.txt 301; https: 404 | — | `/index.html` → **202** with a script challenge page, no content | n/a | n/a | **SKIP (gated)** |
| Company pipeline pages | `www.novonordisk.com`: sitemap line only; `www.lilly.com`: allowed for this path | none | Novo `/science-and-technology/r-d-pipeline.html` 200, 78,915 bytes, but phase lists are rendered by script and carry no trial identifiers; Lilly `/science/research-development/pipeline` → **403** "Just a moment..." challenge | phase per asset at best, no dates | site terms not reviewed | **SKIP**: one page is not machine-readable, the other refuses |
| **Europe PMC** trial-ID mentions, `www.ebi.ac.uk/europepmc/webservices/rest/search?query=ACCESSION_TYPE:nct ...` | allowed (already used by `europepmc`) | none | 200 JSON; 72 papers citing an NCT number for retatrutide or orforglipron; 21 papers for one NCT number | links paper ↔ registry number; no registry state | Europe PMC metadata, free to reuse | **MAYBE as a complement**: tells when a trial is *published*, not when its record changes |

## What was implemented

`src/event_radar/sources/ctis.py` (`ctis`), wired into the normal scheduled ingest:

* one "contains any of" search for the terms in `markets/obesity.yaml: ctis_query.terms`,
  paged by 100: **4 requests per run** (robots.txt + 3 pages), 3 s apart, twice a day;
* keeps a trial if its sponsor is a market company, or a commercial sponsor tests a
  market drug (the rule of the old `ctgov` adapter);
* stores a small snapshot per trial in `data/state/ctis/<market>.json` and emits
  `ctis_baseline` / `ctis_change` raw records; events are `trial_status_change` with
  `extra.registry = "EU CTIS"`, `extra.trial_id`, `extra.kind`;
* size guard: free-text endpoint fields are dropped, product lists capped at 12, a query
  over 15 pages or 1,000 relevant trials raises. First run: 132 trials, 26,990 bytes of
  raw records (gzip), 164 kB of state;
* the per-trial retrieve endpoint is not called, so no contact person ever reaches the
  repository;
* `PoliteClient.post_json` was added because the search only accepts POST. It applies
  the same robots.txt check, `RADAR_NO_NETWORK`, rate limit and retry rules as `get`.

The `ctgov` adapter stays in the code base with its tests, is switched off by default, and
its host is no longer contacted.

### First real run (2026-12-15T03:22Z, from the build shell)

4 requests, HTTP 200. 132 relevant trials stored (Novo Nordisk 49, Lilly 33, Boehringer
Ingelheim 17, Amgen 11, Zealand 6, Roche 5, Pfizer 3, others 8). Status: 60 ended, 32
ongoing with recruitment ended, 27 ongoing and recruiting, 13 authorised (8 with recruitment pending, 5 recruiting).
Phase 3: 76, phase 1: 34, phase 2: 18, phase 4: 3, phase 3/4: 1. They give **258 dated events**
(109 registrations, 92 EU starts, 57 EU ends), dated 2024-01-02 to 2026-12-07. All are
baseline milestones: **no change event exists yet**; the first can appear at the second run.

### What is lost against ClinicalTrials.gov

* Trials without an EU/EEA site: most phase 1 work done in the United States, and every
  China-only trial. The 327 studies the blocked API returned on 2026-12-12 compare with
  132 here (different queries, so only a rough guide).
* Primary completion dates and their slips, which analysts watch most.
* The reason a trial stopped; results-posted dates (only a yes/no flag).
* Dates of transitioned trials are their CTIS decision dates (2024–2025), not the original
  authorisation, so the stream holds nothing before 2024.
* Whether CTIS's `totalNumberEnrolled` counts EEA or all participants is unverified.

## If AACT is added later (design, not built)

A full snapshot is too large to download in every scheduled run and must never be
committed. The incremental design: a `workflow_dispatch`-only job (not the schedule)
that (1) authenticates with a repository secret created by the owner, (2) streams the
daily flat-file archive to the runner's disk, (3) reads only `studies`, `sponsors`,
`interventions`, `conditions`, keeps rows whose intervention or sponsor links to the
market, (4) feeds the same snapshot/diff code and commits only the filtered records.
`PoliteClient` reads whole responses into memory with a 30 s timeout, so this needs a
streaming download method first. None of this was built or tested, because no account
exists and an agent does not create accounts or handle passwords.

## Open questions for the owner

1. CTIS: is using the portal's undocumented JSON search acceptable, as it was for Nasdaq
   Nordic? Nobody has read EMA's legal notice for it.
2. AACT: create an account and read its terms? That is the only way back to US trials
   and primary completion dates.
3. China: both registries refuse automated clients. The remaining route is asking ChiCTR
   or WHO for a data file.
4. `classify/pipeline.py` lists `ctgov` among template-titled sources that are kept out of
   the text model's training set. `ctis` was **not** added there, because that file is part
   of the frozen classifier fingerprint (evaluation protocol). Until it is, CTIS headlines
   are training examples for the text model (it now decides 7 events instead of 3).
