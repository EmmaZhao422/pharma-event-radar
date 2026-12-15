# Event study on real prices: first results (2026-12-15)

**Written by Claude (an AI model) at Emma Zhao's direction. Not reviewed by a human.
Not investment advice.** The numbers come from the `eventstudy` workflow, not from this
file: the always-current tables are in
[`data/derived/eventstudy_report.md`](../data/derived/eventstudy_report.md) and on the
site's Event study page. This file is the reading of the first run.

| | |
|---|---|
| Design fixed in | [`docs/eventstudy_preregistration.md`](eventstudy_preregistration.md), commit `6e625b0` (2026-12-15 03:17:44 UTC), before any real price was fetched |
| First registered run | workflow run [49455653756](https://github.com/EmmaZhao422/pharma-event-radar/actions/runs/49455653756), 03:32 UTC, results commit `970053c` |
| Run these numbers are from | run [49456751390](https://github.com/EmmaZhao422/pharma-event-radar/actions/runs/49456751390), 03:41 UTC, commit `87096e3` (same sample, same numbers; wording of the generated summary added in between) |
| Prices | Tiingo end-of-day API, adjusted closes, 2023-12-01 to 2026-12-14, 761 trading days for each of SPY, XBI, LLY, NVO, AMGN, PFE, RHHBY, AZN, VKTX, GPCR, HIMS. Raw prices are not in the repository |
| Sample fingerprint | `7bbb837e5e3895d1` |

## The short version

1. **Nothing is statistically significant.** In the primary sample (82 events, CAR over
   days −1 to +1) no event type has a mean abnormal return distinguishable from zero:
   not with the registered, cross-correlation-adjusted test (smallest q = 0.94), not
   with the unadjusted BMP test (0 of 5 types at p < 0.05), and no type's bootstrap
   interval excludes zero. The same holds when each return is signed by the polarity
   the rules assigned beforehand (0 of 3 testable types), and for the six-day window.
2. **So the polarity rules are not shown to predict direction.** The best case is
   regulatory approvals signed by polarity: N = 11, mean +1.6%, interval −0.2% to +3.6%,
   q = 0.50. That is compatible with a small real effect and with none.
3. **No rival spillover is detected** in any of the three pre-specified sets.
4. **The large moves are real and well known, and the pipeline mostly files them under
   the wrong label or drops them as confounded.** The three events named in advance all
   moved in the publicly reported direction. Two of the three are excluded from the
   primary sample by the confounding rule, and two of the three carry a "positive
   readout" label on a day the share price fell.
5. **This is a null result from a small, noisy sample, not evidence that events do not
   move prices.** Read the limits below before quoting any number.

## Sample

| Step | Observations (story × listed firm) |
|---|---|
| Firm is a linked subject of a story of an included type | 282 |
| Not analysable (fewer than 100 estimation days, or window not complete) | 31 |
| Analysed | 251 (NVO 142, LLY 59, VKTX 12, AMGN 11, GPCR 11, RHHBY 8, PFE 5, AZN 3) |
| Confounded: another story of the same firm within ±2 trading days | 141 |
| Ambiguous date: story members more than 5 days apart | 56 |
| Dropped from the primary sample (either flag) | 169 |
| **Primary sample** | **82** (NVO 26, LLY 22, VKTX 12, GPCR 11, RHHBY 3, AMGN 3, PFE 3, AZN 2) |

Two thirds of the analysable events are dropped. That is the registered rule working as
written on a stream in which one firm (Novo Nordisk) has a registry row, a filing or an
announcement almost every week. The sample was 180 subject observations when the design
was registered and 282 at the run, because an EU trial-register source was added in
between (see the deviations log in the registration); most of the addition is
`trial_status_change`.

## By event type, CAR[−1,+1], primary sample

Mean cumulative abnormal return of the subject firm against a market model on SPY and
XBI. Interval: bootstrap resampling whole calendar days. KP: BMP statistic adjusted for
cross-correlation (the registered primary p-value). q: Benjamini–Hochberg across the
five testable types.

| Event type | N | Mean CAR | 95% interval | BMP t | KP t | KP p | Sign p | Rank p | q | Reading |
|---|---|---|---|---|---|---|---|---|---|---|
| deal, licensing, M&A | 11 | −2.09% | −5.48% to +0.15% | −1.60 | −0.78 | 0.452 | 0.428 | 0.319 | 0.942 | not significant |
| financial guidance | 29 | +0.65% | −1.61% to +2.85% | 0.43 | 0.12 | 0.906 | 0.198 | 0.540 | 0.942 | not significant |
| regulatory approval | 11 | −0.42% | −2.23% to +1.88% | −0.32 | −0.07 | 0.942 | 0.491 | 0.729 | 0.942 | not significant |
| trial readout, positive | 7 | −3.73% | −19.62% to +13.60% | −0.27 | −0.09 | 0.929 | 0.326 | 0.866 | 0.942 | not significant |
| trial status change | 14 | −1.15% | −2.73% to +0.34% | −1.45 | −0.52 | 0.613 | 0.354 | 0.350 | 0.942 | not significant |
| label change | 4 | −2.18% | | | | | | | | too few to test |
| recall | 4 | −2.18% | | | | | | | | too few to test |
| manufacturing capacity | 1 | +5.33% | | | | | | | | too few to test |
| regulatory rejection (CRL) | 1 | +0.43% | | | | | | | | too few to test |
| all 82 pooled (not in the family) | 82 | −0.76% | −2.53% to +0.98% | −0.90 | −0.15 | 0.879 | 0.529 | 0.454 | n/a | |

Signed by the polarity assigned beforehand (neutral events left out): regulatory
approval N = 11, +1.60% (−0.19% to +3.63%), KP p = 0.166, q = 0.498; trial readout
positive N = 7, −3.73% (−19.62% to +13.60%), q = 0.929; trial status change N = 11,
−1.64% (−3.26% to +0.08%), q = 0.803; all 41 signed events pooled −0.94% (−3.87% to
+2.02%). None significant.

Secondary window CAR[0,+5]: no type significant (smallest q = 0.97 raw, 0.74 signed).
The one row worth naming is "trial readout, positive": N = 7, mean −12.2%, interval
−25.3% to −1.9%, BMP t = −2.08, sign p = 0.08, rank p = 0.07. Seven events, one of them
a −41% move, and not significant after correction. It says the label "positive readout"
does not mean "the market liked it", which the README already listed as a known failure.

## Largest individual moves

Top of the list by |CAR[−1,+1]|, confounded events included. Returns are sums of log
abnormal returns, which overstate large falls relative to simple percentages. The p
values are per event and unadjusted.

| Date | Symbol | CAR | Label given by the pipeline | What the row shows |
|---|---|---|---|---|
| 2025-08-19 | VKTX | −41.3% | trial readout positive, polarity +1 | [Viking 8-K](https://www.sec.gov/Archives/edgar/data/1607678/000160767825000003/vktx-20250819.htm). In the primary sample. Label says positive, price fell |
| 2026-09-22 | VKTX | +38.7% | trial readout positive, +1 | [Viking 8-K](https://www.sec.gov/Archives/edgar/data/1607678/000119312526397219/vktx-20260922.htm). In the primary sample. Not checked against any outside account |
| 2025-07-30 | NVO | −37.3% | recall, −1 | A compounding pharmacy's recall of semaglutide vials, linked to Novo through the drug name. The move belongs to the next row; this is what "confounded" is for |
| 2025-07-29 | NVO | −35.1% | financial guidance, −1 | [Novo lowers its 2025 outlook](https://view.news.eu.nasdaq.com/view?id=b5cb9e45e6235faeb0fa2331762f6b174&lang=en&src=listed). Confounded by the row above, so not in the primary sample |
| 2026-02-03/04 | NVO | −23% to −27% | financial guidance, 0 | Annual results, 2026 outlook and annual report: three stories on two days, all confounded |
| 2026-02-23/24 | NVO | −24% | trial readout negative, −1; two generic-liraglutide approvals, −1 | A CagriSema head-to-head result and two FDA generic approvals within a day of each other |
| 2025-08-07 | LLY | −20.2% | financial guidance (two rows), trial status change | Lilly's quarterly 8-K, a trial-register row, and a **Skye Bioscience** 8-K attributed to Lilly because it mentions Lilly: a linking error |
| 2024-12-20 | NVO | −19.3% | trial readout positive, +1 | [CagriSema REDEFINE 1](https://view.news.eu.nasdaq.com/view?id=b5968589694e86cc8607cc6337a582496&lang=en&src=listed). Confounded by a generic approval dated 2024-12-23 |

Every one of the 15 largest moves except the two Viking rows is flagged confounded. The
registered rule therefore removes exactly the days on which this market moved most, and
the primary sample is what is left: mostly days on which little happened.

## Rival spillovers (pre-specified), CAR[−1,+1]

| Set | N | Mean CAR of the rival | 95% interval | BMP t | KP p | q |
|---|---|---|---|---|---|---|
| S1 Lilly events → NVO, raw | 6 | +1.91% | +0.52% to +3.29% | 2.36 | 0.909 | 0.974 |
| S1 signed by Lilly's polarity | 2 | −1.71% | | | | too few |
| S2 Novo events → LLY, raw | 16 | −0.86% | −2.19% to +0.55% | −1.22 | 0.974 | 0.974 |
| S2 signed by Novo's polarity | 14 | +0.25% | −1.23% to +1.66% | 0.23 | 0.787 | 0.974 |
| S3 Lilly or Novo events → VKTX, GPCR, raw | 78 | +0.08% | −1.53% to +1.60% | 0.63 | 0.953 | 0.974 |
| S3 signed by the subject's polarity | 50 | −1.63% | −3.43% to +0.14% | −1.79 | 0.274 | 0.974 |

None is significant. S1 is the only row where the unadjusted statistic and the interval
point the same way (NVO up 1.9% around six Lilly events), and it rests on six events,
is one of six tests, and has no direction attached (signed N = 2). It is a thing to
look at again with more data, nothing more. 288 of 1,990 rival observations were
dropped because the rival had its own event within two days. Lilly's own announcements
are largely missing from the sources, so S1 and S2 cannot be compared.

## Robustness

* **Other normal-return models.** One-factor market model (M2): pooled mean −0.86%
  (−2.69% to +0.88%); market-adjusted (M3): −0.82% (−2.66% to +0.93%); no type
  significant under either. The deal-type mean moves from −2.1% (M1) to −0.5% (M2):
  with 11 events the estimate depends on whether the biotech factor is in the model.
* **Confounded and date-ambiguous events included (N = 251).** Pooled mean −2.13%,
  clustered interval −3.26% to −1.09%, unadjusted BMP t = −4.61, registered KP p = 0.76.
  This negative mean is the handful of large Novo and Lilly falls above, each counted
  several times through neighbouring stories; it is not evidence that events in general
  are bad news. In the signed version of this table "deal, licensing, M&A" reaches
  q = 0.043 with N = 5 and a negative sign (−3.7%): a robustness table, five events,
  outside the registered primary sample. Not a finding.
* **Placebo dates.** Moving every primary event 30 and 60 trading days earlier gives
  pooled means of −0.38% (N = 52) and −0.25% (N = 51) and no type at p < 0.05 on the
  registered test. On the unadjusted statistics one placebo row does stand out (deals,
  60 days earlier: +2.15%, interval +0.79% to +3.39%, BMP t = 2.54), which is a fair
  picture of how easily a group of nine produces a "result".

## Direction checks named before the run

| Event | Publicly reported direction | CAR[−1,+1] | Day-0 abnormal return | Agrees |
|---|---|---|---|---|
| Novo Nordisk, CagriSema REDEFINE 1 (2024-12-20, NVO) | down | −19.3% | same direction (value withheld) | yes |
| Novo Nordisk lowers its 2025 outlook (2025-07-29, NVO) | down | −35.1% | same direction (value withheld) | yes |
| Viking, oral VK2735 phase 2 (2025-08-19, VKTX) | down | −41.3% | same direction (value withheld) | yes |

Three of three have the expected sign, on the expected day (direction only: the three
day-0 abnormal returns that this table printed until 2026-12-14 are withheld like every
other single-day value, pending the licence check; deviations log, item 7). That supports the plumbing
(the right ticker, the right date alignment, adjusted prices, sign conventions). The
directions were the AI author's recollection of public reporting, written into the
registration before the run; the magnitudes are this study's log-return estimates and
were not compared with any published figure.

## What limits these results

* **Event dates and event types are AI-classified and not human-verified.** The list of
  largest moves shows three kinds of error directly: a third party's filing attributed
  to Lilly, a compounder's recall attributed to Novo, and "positive readout" labels on
  days of large falls.
* **Power.** Five types have between 7 and 29 events. With daily volatility of 2–5% for
  the small firms, only effects of several percent could be detected.
* **The registered primary test over-corrects.** The Kolari–Pynnönen adjustment as
  implemented measures correlation from estimation-window residuals on common dates;
  events of the same firm share those residuals, so the measured correlation is 0.2 to
  0.6 in the primary raw table (up to 0.99 in the spillover sets) and the adjusted t is a
  fraction of the BMP t. This was found after the run, is recorded as deviation 3 in the
  registration, and was **not** changed. Here it does not alter the conclusion: the
  unadjusted statistics and the clustered intervals are also null in the primary
  tables.
* **The confounding rule removes the informative days** (see above). A study of the big
  days needs events de-duplicated across registry rows first, which is a classification
  problem, not a statistical one.
* **Coverage is lopsided**: Novo Nordisk 142 of 251 analysed observations; Lilly's own
  press releases are missing; NVO returns include the DKK/USD rate; for Lilly, Amgen,
  Pfizer, Roche and AstraZeneca obesity is one driver among many.
* Pfizer carries the alias "Metsera", so earlier Metsera stories are tested on Pfizer.
* Tickers were checked only for resolving on Tiingo, not for being the intended
  security.

## Disclosure: an unregistered run was public for a short time

At 03:18 UTC on 2026-12-15 (22:18 on 2026-12-14 US Eastern), between half a minute and
two minutes after the registration was committed (the price source's health record
says 03:18:14, the other session's account 03:19:47), an `ingest` workflow run dispatched by another session
fetched Tiingo prices, and at 03:20 UTC it committed and published event-study numbers
computed by the code that predates the registration (±1-day confound flag, unclustered
bootstrap, canonical-item dates, prices from October 2025 only, 52 subject
observations). They were on the site for roughly ten minutes, were removed in commit
`9d5b020`, and are not used anywhere. The session that wrote the registration, the
study code and this file did not open them; it knows of them only through the other
session's description quoted in this paragraph. So the registration predates every
price fetch, and the registered analysis was written without sight of any real return,
but it is not true that no real-price number existed before the registered run. The
ingest workflow no longer has the price key.

## Decisions that are the owner's

1. **Tiingo terms.** The plan is described as internal use only (no display or sharing
   of the data). Raw prices are not stored anywhere outside the workflow runner. The
   site did publish per-event abnormal-return paths with alpha and betas, from which
   roughly 21 daily returns around each event could be approximated. **2026-12-14:
   per-event paths withheld pending a licence check of the price provider's terms**
   (also each event's alpha, betas, residual volatility, day-0 abnormal return and
   robustness-model CARs; presentation only, no number in this report changed; see the
   deviations log, item 5). Their earlier versions were removed from git history on
   2026-12-14/15 (deviations log, item 6). Two leftovers were closed after that
   (item 7): the day-0 values in this file's direction-check table, and robustness-model
   summary cells with fewer than three events, which now read "withheld (n<3)". Those
   values are still in git history between the restore commit `e9f02f3` and the commit
   that made this change. Read the full terms page in a browser (it refused the automated
   client) and decide whether they can come back, whether per-event CARs may stay, and
   whether the history needs purging.
2. **A second registration.** The Kolari–Pynnönen definition and the confounding rule
   both need changing; doing that on this sample would be tuning after the fact.
   Options: register version 2 now and apply it only to events dated after today, or
   accept version 1 as the record and treat any re-analysis as exploratory.
3. **Fix the labels before reading more into prices**: the Skye/Lilly link, compounder
   recalls as Novo events, "Metsera" as a Pfizer alias, and a "disappointing readout"
   rule.
4. **Confirm the tickers** (RHHBY for Roche, NVO for Novo Nordisk, GPCR, AZN) once by hand.
