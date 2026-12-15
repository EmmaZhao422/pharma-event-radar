# Event study: pre-registration

**Written 2026-12-14 (US Eastern) / 2026-12-15 UTC by Claude (an AI model), at Emma Zhao's
direction, before any real price was fetched.** Not reviewed by a human.

This file fixes the analysis of the first event study on real daily prices. It is
committed on its own, before the first workflow run that downloads prices. The results
(`docs/eventstudy_results.md`, the site's Event study page,
`data/derived/eventstudy_status.json`) cite the hash of the commit that added this file.
Anything done differently afterwards is listed under "Deviations" at the end, with a date
and a reason; the text above that heading is not edited after results exist.

## What was known when this was written

* No real price had been seen by any session or workflow of this project. The Tiingo
  provider had never run (no key until 2026-12-14 22:13 ET); every earlier event-study
  number came from labelled synthetic series (`docs/first_results.md`).
* The committed events were known, including how many there are of each type (counts
  below). Titles, dates and types were read; no return was.
* The author does have general public knowledge of how some of these events were
  received (see "Sanity checks"). That knowledge was not used to choose windows, groups
  or tests: the windows and tests are the ones already fixed in `docs/methodology.md`
  section 7 on 2026-12-12, with the changes listed in the next section.

Event counts at the time of writing (events file `data/derived/events.jsonl.gz`,
SHA-256 prefix `ff025ee587b73008`, repository commit `1709b20`): 627 canonical stories, of which 180
(story, firm) observations have a listed firm as a linked subject. By type:
financial_guidance 58, regulatory_approval 33, label_change 31, deal_licensing_mna 18,
recall 16, trial_readout_positive 13, trial_status_change 4, trial_readout_negative 3,
regulatory_rejection_crl 1, manufacturing_capacity 1, pricing_access_policy 1,
shortage_supply 1. By firm: NVO 114, LLY 36, VKTX 12, GPCR 11, RHHBY 3, AZN 2, PFE 2.
The sample is whatever events are committed when the workflow runs; each results build
records the hash of the events file it used. New sources or relabelling change the
sample, not the rules.

## Changes to the design of 2026-12-12, made before seeing prices

1. Confounding rule widened from ±1 to **±2 trading days**, and confounded events are
   **dropped from the primary sample** (they were only flagged before).
2. Event date is the **first public timestamp of the story** (earliest member of the
   story cluster), not the date of the cluster's canonical item.
3. The confidence interval is a **calendar-clustered** bootstrap (it resampled single
   events before).
4. Benjamini–Hochberg correction across event types, placebo dates and two alternative
   normal-return models are added.

## Data

* Daily bars from Tiingo's end-of-day API, adjusted close (`adjClose`: splits and
  dividends), 2023-12-01 to the run date. Log returns.
* Symbols, from `markets/obesity.yaml`: benchmark **SPY**, sector factor **XBI**;
  Eli Lilly **LLY**; Novo Nordisk **NVO** (the NYSE ADR, in USD, in place of the
  Copenhagen B share: its return includes the DKK/USD move, and Copenhagen-morning
  disclosures reach it at the US open of the same date); Amgen **AMGN**; Pfizer **PFE**;
  Roche **RHHBY** (OTC ADR, in place of the Swiss listing); AstraZeneca **AZN** (ADR);
  Viking **VKTX**; Structure **GPCR** (ADS); Hims & Hers **HIMS**. Zealand Pharma
  (Copenhagen only) and Boehringer Ingelheim (private) have no usable listing and
  contribute no observation.
* A symbol that Tiingo does not serve is reported as unresolved and its firm's events
  are dropped and counted. No replacement ticker is chosen after results are seen.
* The trading calendar is the set of days on which both factors have a price.
* Raw prices are not committed and not published (vendor terms); only derived
  statistics are.

## Inclusion rules

An observation is one (story, firm) pair.

1. The story is the canonical item of a story cluster, of any type except `other` and
   `scientific_publication`.
2. **The firm is a linked entity of the story with the role subject or comparator**: named
   in the text, or the sponsor of a named drug. A firm that is only mentioned is not a
   subject. The firm has one of the symbols above with prices.
3. **Event date = first public timestamp**: the earliest member of the story cluster,
   by publication timestamp where the source gives one, else by the source's action date.
   Day 0 is the first trading day on or after that date; strictly after if the
   timestamp is at or after 16:00 New York. If the earliest member has a date only and
   another member has a timestamp on the same calendar date, the timestamp decides.
   Stories whose members' dates span more than 5 calendar days are flagged
   `date_ambiguous` and excluded from the primary sample.
4. Estimation needs at least 100 observations in trading days [−250, −11]; the event
   window must be complete. Events failing this are dropped and counted.
5. **Confounding**: an event is `confounded` if another story with the same firm as
   subject has its day 0 within ±2 trading days. Confounded events are **dropped from
   the primary sample**; the number dropped is reported, and every table is repeated
   with them included. Several documents of one story on one day count once.

## Normal returns and windows

* **Primary model (M1)**: market model `R_it = α_i + β_i R_SPY,t + γ_i R_XBI,t + e_it`,
  least squares on trading days [−250, −11], days of other study events of the same
  firm removed from the estimation window. If XBI is unresolved, SPY alone.
* **Windows**: CAR[−1,+1] is primary; CAR[0,+5] is secondary.
* Thin trading: trade-to-trade returns as in `docs/methodology.md` section 7.
* **Robustness models**: M2, one-factor market model on SPY; M3, market-adjusted
  returns `AR_it = R_it − R_SPY,t` (no estimated parameters; variance from the same
  estimation window).

## Event-type groups

Each taxonomy type is its own group. A group enters inference only if it has
**N ≥ 5** events in the sample being tested; smaller groups are shown with N and mean
only. `ALL` (every included event) is reported beside the groups and is not part of the
multiple-testing family. Two versions of every group:

* **raw**: mean CAR. For types without one direction (guidance, label changes, deals)
  this can be zero while individual events move.
* **signed**: CAR × the polarity assigned by the rules before any price was seen
  (events with polarity 0 are left out). A positive mean says the polarity rules predict
  direction.

## Test statistics

For each group and window, as defined in `docs/methodology.md` section 7:

* Patell Z (reported, not used for decisions);
* **BMP t** (Boehmer, Musumeci & Poulsen 1991) on standardized CARs;
* **Kolari–Pynnönen (2010) adjustment** of the BMP statistic for cross-correlation,
  with `r̄` the mean pairwise correlation of estimation-window residuals on common dates.
  **The KP-adjusted p-value (Student t, N−1 df) is the primary p-value.**
* generalized sign test (Cowan 1992) and Corrado rank test (multi-day form);
* **calendar-clustered bootstrap**: events are grouped by day 0; 5,000 resamples of
  whole days with replacement, seed 20261215; the 95% interval of the mean CAR is the
  2.5th–97.5th percentile. This is the interval shown beside each mean.

## Multiple testing

Benjamini–Hochberg q-values over the KP-adjusted p-values of the event-type groups with
N ≥ 5, separately for four families: raw [−1,+1] (**primary**), signed [−1,+1], raw
[0,+5], signed [0,+5]. A result is called **significant** only if its q < 0.05 in its
family. A p < 0.05 with q ≥ 0.05 is called "nominal, does not survive correction".
Individual events are never called significant across the list: the single-event t and
placebo (SQ) p-values are unadjusted and shown as descriptions.

## Rival spillovers

For every primary-sample event, the CAR over the same windows of every other listed
firm that is not a subject of the same story. A rival observation is dropped (and
counted) if the rival itself has a subject event within ±2 trading days. Three
pre-specified sets:

* **S1** Eli Lilly events → NVO;
* **S2** Novo Nordisk events → LLY;
* **S3** Lilly or Novo events → the pure-play challengers VKTX and GPCR.

Each is tested raw and signed by the *subject's* polarity (rival CAR × subject polarity:
a negative mean reads as competitive, a positive mean as class-wide). Same statistics as
above; several rivals share one date, so the KP-adjusted p-value and the
calendar-clustered interval are the ones to read. BH across these six tests on [−1,+1].
The README states that Lilly's own announcements are largely missing from the sources
while Novo's are present; S1 and S2 are therefore not comparable with each other.

## Robustness

1. M2 and M3 in place of M1.
2. Confounded and date-ambiguous events included.
3. **Placebo dates**: every primary-sample event is moved to 30 and to 60 trading days
   before its day 0 (with its own estimation window); a placebo date within ±2 trading
   days of a real study event of the same firm is dropped. The same tests are run. The
   expectation is a mean near zero and no significant group.

## Sanity checks against public knowledge (direction only)

Three events in the committed set whose direction on the day is widely reported, named
here before the run. The check is whether the sign of the firm's CAR[−1,+1] agrees; no
magnitude is asserted.

| Event (date, symbol) | Publicly reported direction of the share price |
|---|---|
| Novo Nordisk, CagriSema REDEFINE 1 headline result (2024-12-20, NVO) | down |
| Novo Nordisk lowers its 2025 outlook (2025-07-29, NVO) | down |
| Viking Therapeutics, oral VK2735 phase 2 result (2025-08-19, VKTX) | down |

The first is labelled `trial_readout_positive` by the rules and is the documented failure
case of polarity ("a positive readout that disappoints"). The first two are confounded
under rule 5 (other Novo stories within two days), so they are read from the
all-events table. The directions are the AI author's recollection of public reporting
and were not checked against a source in this session.

## What this study cannot show

* Event dates and types are assigned by rules and a text model written by an AI; they
  are **not human-verified**. A wrong date puts the window in the wrong place.
* Small samples; one firm (Novo Nordisk) supplies most observations; for Lilly, Amgen,
  Pfizer, Roche and AstraZeneca obesity is one of many value drivers.
* Many "events" are registry rows (label supplements, recalls by compounders, generic
  approvals) that may carry no news for the listed firm.
* Pfizer carries the alias "Metsera" in the market file, so Metsera stories from before
  the acquisition are tested on Pfizer's share price.
* Nothing here is investment advice, and an abnormal return is not a causal effect.

## Deviations

None at the time of writing.

### Log (appended after the registration; the text above is unchanged)

**2026-12-15, before the first registered run.**

1. *An unregistered run happened.* This file was committed at 03:17:44 UTC (commit
   `6e625b0`). At 03:18 UTC an `ingest` workflow run, dispatched by another session for
   an unrelated test, fetched Tiingo prices (the secret had just been added and the
   ingest workflow still carried it) and at 03:20 UTC committed event-study output
   computed by the **old** code: ±1-day confound flag, unclustered bootstrap, canonical
   item dates, prices from October 2025 only. Those numbers were public for about ten
   minutes. They were removed in commit `9d5b020` and are not used. The session that
   wrote this registration and the study code did not open them. Since then the ingest
   workflow has no price key, and results are kept only if they cite this registration.
2. *The sample grew.* A new source (EU CTIS trial records) was added by another session
   between the registration and the first registered run: 282 subject observations
   instead of 180, most of the difference `trial_status_change`. The rules did not
   change; the registration says the sample is whatever is committed at run time.

**2026-12-15, after the first registered run (03:32 UTC, workflow run 49455653756).**

3. *The registered primary p-value is weaker than intended; it was not replaced.* The
   Kolari–Pynnönen adjustment uses the mean pairwise correlation of estimation-window
   residuals on common dates. Two events of the same firm share most of those
   residuals, so that correlation came out between 0.2 and 0.99 and the adjusted
   statistic shrank far more than cross-correlation between event days warrants (for
   all 251 events pooled: BMP t = -4.61, adjusted t = -0.30). This was seen only after
   the results. The registered statistic is still the one used for the q-values and for
   the word "significant". The BMP statistic and the calendar-clustered interval, both
   registered, are shown beside it, and the results say where they disagree. A corrected
   definition (correlation between different firms only, or between events sharing a
   date) would be a new registration, not a fix to this one.
4. *Wording added to the generated summary* (no change to any number): counts of types
   with BMP p < 0.05 and with a clustered interval excluding zero, the note in item 3
   and the disclosure in item 1.

**2026-12-14 (US Eastern) / 2026-12-15 UTC, after the results: presentation only.**

5. *Per-event paths withheld pending a licence check of the price provider's terms.*
   The provider's individual plans are described as internal use only and the full
   terms have not been read. Until the owner has read them, no committed or published
   output carries anything from which daily returns could be approximated: the daily
   abnormal-return and CAR series around each event, each event's market-model alpha,
   betas, residual volatility and R², its day-0 abnormal return (the direction-check
   table now shows the window CAR only) and its CARs under the two robustness models.
   The study still computes all of them; `event_radar/eventstudy/publish.py` removes
   them where results are written and where the site is built. **No analysis changed and
   no registered number changed**: every aggregate table, statistic, interval and
   q-value is byte-for-byte what the first registered run produced, and each event's
   registered CAR with its standard error, t and p is still shown. The withheld values
   were public from the first registered run until this change and remain in git
   history. Made by the review session of 2026-12-14 at the lead's request, not by the
   session that wrote the registration.

**2026-12-14/15: history rewrite (no analysis, no number and no registered text changed).**

6. *2026-12-14/15: repository history rewritten at the owner's request to remove (a) the
   ClinicalTrials.gov records fetched on 2026-12-12 despite robots.txt and what was built
   from them, (b) the 88 off-topic feed records taken out of the raw files in review round
   2, (c) every earlier version of the real-price event-study outputs that are withheld
   now (per-event paths, per-event model parameters and robustness-model CARs, day-0
   abnormal returns in the generated report, and the whole output of the unregistered run
   of 2026-12-15 03:20 UTC) together with the first versions of three test fixtures, which
   held real vendor prices, and (d) a personal e-mail address in one commit's author
   field; commit hashes cited before this date were remapped; the pre-registration text is
   unchanged; its original timestamp (2026-12-15T03:17:44Z) is preserved in the commit's
   author date.* What this means for this file: the text above the "Deviations" heading is
   byte-for-byte what was registered, so it still cites the events-file commit by its old
   hash `1709b20`, which is now `5a230dd`. The hashes in items 1 to 5 of this log were
   replaced by the new ones (the registration commit `3b0f4e2` is now `6e625b0`, the
   withdrawal `de60f09` is now `9d5b020`). The order of events is unchanged and can still
   be read from the commit dates, which the rewrite kept: registration 03:17:44 UTC,
   unregistered output committed 03:20:59 UTC, first registered results 03:32:54 UTC. The
   unregistered output named in item 1 and the values named in item 5 are no longer in the
   history of `main` or `gh-pages`; items 1 and 5 are left as written and describe the
   state at their dates. A rewrite cannot reach copies made before it, and the hosting
   service may serve old commits by their full hash until its own clean-up. The same
   rewrite removed the versions of test fixtures and data files that held third parties'
   personal data before review round 1 redacted them. The full table of old and new hashes
   is in `docs/reviews/2026-12-14-round2.md`. Done by Claude (AI) at the owner's request;
   not reviewed by a human.

**2026-12-14 (US Eastern), after the history rewrite: presentation only.**

7. *Three leftovers of item 5 closed. No analysis, no registered number and no aggregate
   of three or more events changed.* (a) `docs/eventstudy_results.md` still printed the
   day-0 abnormal returns of the three direction checks; the table now gives the
   direction only (3 of 3 agree) and the window CAR, as the generated report already
   did. (b) A summary cell of a robustness model (M2, M3) with fewer than three events
   is no aggregate: with N = 1 its "mean" is that event's robustness-model CAR, which
   item 5 withholds. Such cells now show N and "withheld (n<3)" and no statistic. This
   concerned 16 rows of `eventstudy_summary.csv` and of the site's `summary` block (two
   event types with one event each, two models, two windows, raw and signed) and the
   same cells in the robustness tables of the results file and the generated report. The
   rule is `withhold_summary` in `event_radar/eventstudy/publish.py`, applied where the
   stage writes and where the site is built; the committed files were rewritten through
   it, without prices and without recomputing anything: every other cell is the
   character string it was, and the summary file gained one column, `withheld`. Cells of
   the registered model (M1) are unchanged, also at N = 1, because each event's
   registered CAR is published anyway. (c) Pointers to the registration commit outside
   `docs/` (`PREREGISTRATION_COMMIT` in `study.py` and the generated files that repeat
   it) now give the hash after the rewrite, `6e625b0`, instead of `3b0f4e2`: the same
   commit, with the same content and author date. The values named in (a) and (b) were
   put back unchanged by the restore commit of the rewrite (`e9f02f3`) and so **remain in
   git history between that commit and the commit that made this change**; removing them
   would need a further rewrite of the last commits, which is the owner's decision and
   was not done. Done by Claude (AI) at the lead's request; not reviewed by a human.
