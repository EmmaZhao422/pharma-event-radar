# Pharma Event Radar: research report

Date: 2026-12-12. Times are US Eastern (ET).

**Who did what.** The topic came from a mentor's brief of 2026-11-29. Emma Zhao set the requirements: difficulty at the level a PhD student could reach, research across several directions first, feasibility backed by data, and a written report. The research, code, data and this report were produced by AI assistants (Claude) on 2026-12-12. No human has reviewed the code or the numbers yet.

**How to read the numbers.** `[re-checked]` means the AI that wrote this report re-opened the committed data, the live service or the run log on 2026-12-12 between about 10:00 and 10:25 ET. Everything else is as reported by the AI research and build passes and has not been re-opened. The report reflects the repository as of 10:30 ET; work on it was still in progress.

## 1. Problem

The brief: watch one drug market; any news about it, positive (a new approval) or negative (a safety scandal), is business intelligence; the data barrier is low. The first market is obesity / GLP-1 and incretins: 15 drugs and 11 companies in `markets/obesity.yaml` `[re-checked]`.

The research pass tested the "low barrier" claim with live requests and found it half true. Access is free. Correct use is not: two commonly used openFDA search fields silently miss most of this market, the price source named in the brief no longer serves automated clients, and most company newsrooms refuse non-browser clients.

## 2. Landscape

A single-market event tracker is not new. Prices below were read from vendor pages by the research AI; products were not tested hands-on.

| Segment | Examples | Public price found | What it does not give |
|---|---|---|---|
| Curated pipeline databases | Citeline, Evaluate, Cortellis, GlobalData | not captured (pages answered 403 or 404); sold by quote | open data, published methods |
| Research search | AlphaSense | no list price; a marketplace page reports a median of $18,750 per year | pharma event schema, safety data |
| Investor catalyst calendars | BiopharmaWatch, RTTNews | $29 to $99 per month | primary-source trail, impact estimates |
| Trade newsrooms | STAT+ | $399 per year | structured event history |
| Free GitHub calendars | five small 2026 repositories | free | evidence that "a free FDA calendar" is crowded |

The low end sells dates; the high end sells curation and forecasts. A free tool cannot win on coverage, speed or analyst judgement. The research notes identify four things none of the products above publish: an auditable link from every event to its primary record; a measured extraction pipeline; impact estimated with named methods; and the lag between sources for the same event. That gap claim rests on seven keyword searches and is an absence in a small sample, not proof.

## 3. Source feasibility

28 sources were requested from a sandbox shell with an honest non-browser User-Agent (04:29 to 04:52 ET, after a first pass in a cloud browser). The first full ingest ran at 05:23 ET `[re-checked]`.

| Source | Status after the build | Note |
|---|---|---|
| openFDA Drugs@FDA, recalls, shortages, labels | working `[re-checked]` | query by `products.active_ingredients.name`; `openfda.generic_name` found 1 of 6 semaglutide applications and no tirzepatide application |
| openFDA FAERS counts | working `[re-checked]` | quarterly; data version 2026-10-28 |
| FDA RSS (3 feeds), EMA news RSS | working `[re-checked]` | hours to weeks of depth; cannot be backfilled |
| Federal Register API | working `[re-checked]` | clean source for US policy events |
| SEC EDGAR submissions and full-text search | working from the sandbox `[re-checked]`; HTTP 403 from GitHub Actions at 09:53 ET `[re-checked]` | see section 6 |
| Nasdaq Nordic announcements (Novo Nordisk, Zealand) | working `[re-checked]` | undocumented endpoint; terms not reviewed |
| Europe PMC | working `[re-checked]` | replaces PubMed |
| PR Newswire, STAT, BioPharma Dive, Drugs.com RSS | working `[re-checked]` | days of depth; 6 events in total |
| ClinicalTrials.gov API v2 | not fetched by design; 327 records were fetched by mistake on GitHub Actions and later removed `[re-checked]` | robots.txt has `Disallow: /api/` `[re-checked]`; see section 6 |
| PubMed E-utilities | disabled | robots.txt disallows everything `[re-checked]` |
| Lilly investor RSS | HTTP 403 on both runs `[re-checked]`; no longer requested | answered once during research |
| Tiingo prices | written from documentation, never run | needs a free key |
| Yahoo chart endpoint | not fetched | unofficial; robots.txt disallows everything `[re-checked]` |
| Stooq | dropped | API key required since March 2026; browser-check page |
| Google News RSS | disabled | robots.txt `[re-checked]`; feed copyright line allows personal feed readers only |
| GDELT, GlobeNewswire, Business Wire, most company newsrooms, Nasdaq.com quotes | dropped | 429, 403 or dropped connections |
| China NMPA / CDE | dropped | 412 / 403, no API |

Planned but not wired in: the openFDA Complete Response Letter archive, EMA's JSON tables, RxNav.

Regulators and exchanges are dependable. Company news and prices are the weak points.

## 4. Method choices and why

**Registries first, news second.** Most high-value events are state changes in official records (a new Drugs@FDA row, a recall, a Federal Register rule, an 8-K). These are detected deterministically with exact dates and no language model. Text classification handles only the remainder.

**Event type in three tiers.** Source structure decides when it can; otherwise labeling functions vote and a Dawid-Skene-style label model combines them; a calibrated TF-IDF logistic model decides only when very confident. This keeps every label explainable. In the first run the tiers decided 568, 81 and 3 events; 62 stayed "other" `[re-checked]`. In practice the classifier is structure plus rules.

**Story clustering.** MinHash with LSH proposes near-duplicate pairs (Broder 1997), verified exactly. A registry row and a sponsor's press release share no wording, so a structural rule also links them: same drug, same event type, dates within a day.

**Safety signals.** PRR (Evans et al. 2001), ROR (Rothman et al. 2004), the Information Component with shrinkage (Norén et al. 2013), a single-gamma simplification of MGPS (DuMouchel 1999), Benjamini-Hochberg control, quarterly trends and a change point with a bootstrap p-value. Several measures are shown side by side because they disagree at low counts, and the bias literature (notoriety: Pariente et al. 2007; Weber effect: Hoffman et al. 2014) is cited next to the numbers, following READUS-PV (Fusaroli et al. 2024).

**Event study.** Market-model abnormal returns (Brown and Warner 1985) over windows fixed in code, with the BMP test for event-induced variance (Boehmer et al. 1991) and the Kolari-Pynnönen correction for cross-sectional correlation (2010), which matters because one readout can move Lilly and Novo on the same day. Rank and sign tests are included because there are few events per type.

Formulas are covered by hand-computed unit tests. The reference list in `docs/methodology.md` was written from memory and needs checking before it is cited.

## 5. First results, with caveats

Sandbox ingest, 2026-12-12 05:23 ET, 24-month backfill.

| Measure | Value |
|---|---|
| Sources that succeeded | 18 of 21 enabled `[re-checked]` |
| Raw records | 4,060 `[re-checked]` |
| Events / stories | 714 / 623, of which 33 stories have more than one source `[re-checked]` |
| Largest event types | scientific publication 329, financial guidance 78, other 78, recall 77, approval 41, label change 41 `[re-checked]` |
| Gold set (37 events, AI-labeled) | accuracy 0.865, Cohen's kappa 0.843, polarity agreement 0.63 `[re-checked]` |

The gold-set figures are development-set numbers. The first pass scored 0.51 accuracy and 0.45 kappa; the rules were then revised after reading the errors. Six of the 37 gold events had only their date and document verified. No held-out, human-labeled set exists.

**FAERS screen.** Reports received since 2018-01-01: 12,437,931; reports mentioning semaglutide in any role: 111,174 (both re-queried from openFDA) `[re-checked]`. 418 drug-reaction pairs were analysed and 257 meet the screening rule `[re-checked]`.

| Drug | Reaction | Reports | ROR (95% CI) |
|---|---|---|---|
| semaglutide | optic ischaemic neuropathy | 1,136 | 105.7 (97.4 to 114.6) |
| semaglutide | impaired gastric emptying | 4,548 | 91.9 (88.3 to 95.6) |
| semaglutide | pancreatitis | 1,733 | 9.1 (8.6 to 9.5) |
| tirzepatide | pancreatitis | 1,455 | 4.6 (4.3 to 4.8) |
| tirzepatide | suicidal ideation | 508 | 0.81 (0.74 to 0.89) |

All five rows were recomputed from the committed 2x2 counts `[re-checked]`.

These are reporting ratios, not risks. They are not incidence, not relative risk and not evidence of causation. FAERS has no denominator; publicity and litigation generate reports; counts include reports where the drug was only concomitant; duplicates are not removed; the comparator is every other FAERS report. The change-point scan places the largest upward shift in 2024Q3 for many pairs at once, which points to a common reporting cause rather than a drug-specific change.

**Event study.** Not run on real prices. Every event-study number so far comes from synthetic series.

**Live site and `main`.** Both show the 714-event build `[re-checked]`. The first GitHub Actions ingest (09:53 ET; 17 of 21 sources succeeded) briefly added 327 ClinicalTrials.gov records, which were removed again at 10:23 ET `[re-checked]`.

**Tests.** 184 at the end of the build; 206 after the 10:23 ET fix, passing on GitHub Actions under Python 3.11, 3.12 and 3.13 `[re-checked]`.

## 6. Limitations

1. **No human review.** One day of AI-written code; the gold labels are AI-assigned and were used for tuning.
2. **No real event study.** No keyless price source both works and permits automated access.
3. **A robots.txt rule was missed once.** ClinicalTrials.gov is not fetched by design, yet the GitHub runner (Python 3.12) fetched 327 records `[re-checked]`. Python's built-in robots parser drops that site's `Disallow: /api/` on 3.11 and 3.12 but not on 3.13, which the build sandbox used; reproduced with the real file `[re-checked]`. A fix at 10:23 ET replaced the parser, added regression tests and removed the records `[re-checked]`. Trial milestones remain a gap until the owner chooses a permitted route.
4. **SEC needs a declared contact.** A probe that sent a contact in the User-Agent got HTTP 200 at 04:23 ET; runs without one got HTTP 403 at 09:53 and 09:55 ET `[re-checked]`. The contact address is the owner's decision.
5. **Coverage asymmetry.** Novo Nordisk's announcements are complete through Nasdaq Nordic; Lilly's are mostly missing. Any Lilly-versus-Novo comparison from this data is biased. China is essentially invisible.
6. **Thin news.** No safety-communication, litigation or mixed-readout event appeared in the first run; that is a source gap. Literature is 46% of all events.
7. **Polarity is a prior about direction**, not a measure of surprise.
8. **The safety module is a screen.** Any-role matching, an all-of-FAERS background, no case-level de-duplication, a single-gamma shrinker.

## 7. Next steps

1. Owner decisions: SEC contact; a permitted long-term route for trial data and PubMed (ask NLM, or use AACT / EU CTIS / Europe PMC); a free Tiingo key.
2. Write down the event-study windows, tests and exclusions in a dated file before the first real price run.
3. Relabel the 37 gold events by hand, add a second annotator, and freeze a held-out set before the rules change again.
4. Verify `markets/obesity.yaml` line by line; several code names came from memory.
5. Re-derive one row of `data/derived/signals.csv` by hand and read the statistics code against the methodology.
6. Safety module: suspect-only counts from the quarterly FAERS files, case-level de-duplication, an active-comparator background.
7. Treat disappearing records (a resolved shortage) as events; add EMA's structured tables.

## References (links as given in the research notes)

- Brown and Warner (1985): https://doi.org/10.1016/0304-405X(85)90042-X
- Boehmer, Musumeci and Poulsen (1991): https://doi.org/10.1016/0304-405X(91)90032-F
- Kolari and Pynnönen (2010): https://doi.org/10.1093/rfs/hhq072
- Evans, Waller and Davis (2001): https://pubmed.ncbi.nlm.nih.gov/11828828/
- Rothman, Lanes and Sacks (2004): https://pubmed.ncbi.nlm.nih.gov/15317031/
- Norén, Hopstadius and Bate (2013): https://pubmed.ncbi.nlm.nih.gov/21705438/
- DuMouchel (1999): https://doi.org/10.1080/00031305.1999.10474456
- Pariente et al. (2007): https://pubmed.ncbi.nlm.nih.gov/17867726/
- Hoffman et al. (2014): https://pubmed.ncbi.nlm.nih.gov/24643967/
- Fusaroli et al. (2024), READUS-PV: https://pubmed.ncbi.nlm.nih.gov/38713346/
- Broder (1997): https://doi.org/10.1109/SEQUEN.1997.666900

Not medical advice. Not investment advice.
