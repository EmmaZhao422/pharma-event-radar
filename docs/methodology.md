# Methodology

Everything on the dashboard is computed by code in this repository; this document
states the formulas, the choices, and the references. Where a choice is a judgment
call it says so.

## 1. From sources to events

1. **Raw records.** Each adapter stores what the source returned, one record per item,
   with provenance (request URL, fetch time, HTTP status, SHA-256 of the response body,
   SHA-256 of the canonicalized item). Raw files are append-only.
2. **Normalization.** `to_events()` maps a raw record to zero or more events in one
   schema (`event_radar.schema.Event`). `event_date` is the action date stated by the
   source (approval date, recall initiation date, publication date). For timestamped
   news it is the calendar date in New York, the reference clock for US listings.
3. **Entity linking** (`entities.py`). Alias matching with explicit alphanumeric
   boundaries, separator-tolerant code names (`AMG 133` = `AMG-133` = `AMG133`),
   case-sensitive short aliases and tickers, exclusion phrases that are masked before
   matching, longest-match-wins for overlapping spans, and *ambiguous* aliases
   (`Lilly`, `Novo`) that count only when another market entity or a market context
   term occurs in the same text. A linked drug adds its sponsor with
   `via="inferred_sponsor"`.

## 2. Event type

Decision order (`classify/pipeline.py`):

1. **structured** — the source's structure decides (an enforcement report is a recall,
   an 8-K with Item 2.02 is a results release). Confidence fixed at 0.97.
2. **rules** — labeling functions (LFs; small regular expressions in
   `classify/lfs.py`) vote; a label model combines the votes; the top class is
   accepted if its posterior is >= 0.6.
3. **model** — a calibrated text classifier is accepted if its top probability is >= 0.8
   (it only knows the classes the weak labels cover, so it decides only when very sure).
4. otherwise `other`.

**Label model.** A Dawid–Skene-style generative model with one accuracy `a_j` per LF,
fitted by EM without ground truth (Dawid & Skene 1979; Ratner et al. 2017):

    P(λ_j = y | Y = y) = a_j,   P(λ_j = k ≠ y | Y = y) = (1 − a_j)/(K − 1),

abstentions independent of `Y`, LFs conditionally independent given `Y`, a
Beta prior (mean 0.75, strength 10) on each `a_j`, and a uniform class prior (rule
coverage says little about class frequency; a learned prior would veto single votes
for rare classes). The independence assumption is
false for overlapping patterns; correlated LFs are over-counted.

**Text model.** TF-IDF (word 1–2-grams and character 3–5-grams) into L2-regularized
multinomial logistic regression with balanced class weights, calibrated by
cross-validated Platt scaling (Platt 1999). It is re-trained on every run from weak
labels: structured labels and rule labels with posterior >= 0.7, one example per
distinct title, excluding sources whose titles are produced by an adapter template.

**Evaluation** (`classify/evaluate.py`), shown on the Quality page:

* stratified 5-fold cross-validation with out-of-fold probabilities: accuracy,
  macro-F1, per-class precision/recall, confusion matrix;
* calibration: multiclass Brier score `mean_i Σ_k (p_ik − y_ik)²`, expected calibration
  error and a reliability table on the top-label confidence (Guo et al. 2017);
* agreement with the gold set: Cohen's κ `= (p_o − p_e)/(1 − p_e)` (Cohen 1960).

Caveat: cross-validation uses *weak* labels, so it measures how well the model
reproduces the rules on unseen text, not accuracy against truth. The gold set is
AI-labeled until a human checks it (see `gold/README.md`).

## 3. Polarity (entity-relative)

Rule-based (`classify/polarity.py`); every assignment stores the rule that produced it.

* Roles: entities in the title are subjects; `X beats / vs / trails Y` makes `Y` a
  comparator; otherwise the most-mentioned entity is the subject.
* Subject polarity: the type's default (approval +, CRL −, recall −, …); for types
  without a fixed direction, directional cue words; supply events are + if the text
  says the constraint was resolved.
* Other entities: same sponsor → same sign; rivals → subject sign × transmission of
  the type (−1 competitive, +1 class-wide, 0 none; table in `taxonomy.py`).
* Special rules: generic entry is negative for the originator; in supply events,
  compounders move opposite to brand sponsors.

Polarity is assigned **before** any price is looked at, so the event study can test it.
It is a prior about direction, not a statement about surprise: a "positive" readout
that disappoints expectations is a known failure case.

## 4. Story clustering

`dedup.py`: normalized title tokens and word 2-shingles of title + lead; MinHash
signatures (128 permutations, universal hashing mod 2^61−1; Broder 1997) with LSH
banding (64 bands × 2 rows; candidate probability `1 − (1 − s²)^64`) propose pairs;
each pair is verified exactly: within 3 days, entities do not conflict, and Jaccard of
shingles >= 0.5 or of title tokens >= 0.7 (both +0.1 if only one side names an
entity). Records from the same registry source are never merged with each other
unless they share a URL. Registry records are additionally linked *structurally* to reports of
the same regulatory action (different sources, at least one registry, same event type,
a shared drug, dates at most one day apart, overlapping FDA application numbers when
both sides have them), because a Drugs@FDA row and a sponsor's press release share no
wording. Union-find gives clusters. The canonical item is the one
with the most authoritative tier (regulator > filing > company PR > journal > trade
press > aggregator), then the earliest. Evaluation: pairwise precision/recall/F1 on
labeled pairs.

## 5. Importance score

`score = 100 · Σ_i w_i c_i / Σ_i w_i` over available components, each `c_i ∈ [0, 1]`:
source tier (0.15), event-type prior × adapter materiality hint (0.30), entity
centrality (0.15), novelty = 1 − max TF-IDF cosine to earlier stories in 30 days
(0.15), corroboration = log₂(#publishers)/log₂ 8 (0.10), realized |CAR[−1,+1]|/10 %
capped at 1 (0.15; dropped and weights renormalized if no event-study result).
The weights are a judgment, not an estimate. Every event carries the breakdown.

## 6. Safety signals (disproportionality in FAERS)

For each drug–reaction pair, with report counts

|              | reaction R | not R |
|---|---|---|
| drug D       | a | b |
| other drugs  | c | d |

(`N = a+b+c+d`; margins from openFDA count queries restricted to one receive-date
window, default from 2018-01-01):

* **PRR** `= [a/(a+b)] / [c/(c+d)]`, `SE(ln PRR) = sqrt(1/a − 1/(a+b) + 1/c − 1/(c+d))`,
  95% CI `PRR·exp(±1.96 SE)` (Evans, Waller & Davis 2001).
* **ROR** `= ad/(bc)`, `SE(ln ROR) = sqrt(1/a + 1/b + 1/c + 1/d)` (van Puijenbroek et
  al. 2002). If any cell is zero, 0.5 is added to every cell (Haldane–Anscombe).
* **χ²** with Yates correction, 1 df; `−log10 p` is computed in log space so it stays
  finite for very large statistics.
* **Information Component** with shrinkage: `IC = log₂((a + ½)/(E + ½))`,
  `E = (a+b)(a+c)/N`; the 95% credibility interval is exact: the posterior of the
  observed-to-expected ratio is `Gamma(a + ½, rate E + ½)` and `IC025` is `log₂` of
  its 2.5% quantile (Bate et al. 1998; Norén, Hopstadius & Bate 2013).
* **Gamma–Poisson shrinkage** (simplified MGPS; DuMouchel 1999): `a | λ ~ Poisson(λE)`,
  `λ ~ Gamma(α, β)`, with `(α, β)` fitted by maximum likelihood on the zero-truncated
  negative-binomial marginal over all pairs (only pairs with a >= 1 are observed).
  Posterior `Gamma(α + a, β + E)`; `EBGM = exp(ψ(α + a) − ln(β + E))`, `EB05` = 5%
  quantile. DuMouchel's MGPS uses a two-component gamma mixture; this single-gamma
  version shrinks less flexibly and is labeled as such.
* **Multiplicity**: Benjamini–Hochberg q-values across all pairs (Benjamini &
  Hochberg 1995).
* **Screening rule** used for the `signal` column: `a ≥ 3`, `IC025 > 0`, `q < 0.05`.
  The conventional single criteria are kept as columns (Evans: PRR ≥ 2, χ² ≥ 4, a ≥ 3;
  ROR lower bound > 1; IC025 > 0; EB05 ≥ 2).
* **Time slices**: quarterly and cumulative IC for watch-list pairs. Trend label:
  `newly_emerging` if cumulative IC025 is > 0 now and first crossed zero within the
  last four quarters, else `established` / `receded` / `none`. **Change point**: the
  split maximizing the binomial likelihood ratio of `a_q / n_drug,q`, with a
  parametric-bootstrap p-value (the maximum over splits is not χ²-distributed).

**What this is not.** Spontaneous reports have no denominator; reporting responds to
publicity (notoriety bias), to product age (Weber effect), to litigation and to
indication; FAERS has duplicates; a report lists suspect *and* concomitant drugs
(openFDA cannot restrict role and drug within the same entry, so counts here include
any role); the background is "all other reports", not a matched comparator. With
hundreds of thousands of reports, tiny disproportionalities are "significant": read
the effect size and the interval, not the p-value. A screen is a reason to look, never
evidence of causation. See the READUS-PV guideline (Fusaroli et al. 2024) for
reporting standards.

## 7. Event study

Notation of MacKinlay (1997). Day 0 is the first trading day on or after the event
date (strictly after if the item is timestamped at or after 16:00 New York).

* **Returns**: log returns of the adjusted close. **Thin trading / foreign calendars**:
  trade-to-trade returns (Maynes & Rumsey 1993): the return is measured between days
  the stock actually traded, factor returns are accumulated over the same span, and
  observations are weighted by 1/√span.
* **Normal returns**: market model `R_it = α_i + β_i' F_t + e_it` by least squares on
  trading days [−250, −11] (at least 100 observations), with `F` = benchmark (SPY) and,
  if available, a sector factor (XBI). Other known event days of the same firm are
  removed from the estimation window.
* **Abnormal returns** `AR_it = R_it − α̂_i − β̂_i' F_t`, `CAR_i(t1,t2) = Σ AR_it` for
  [−1,+1] and [0,+5]. `Var(CAR_i) = σ̂_i² (L + s'(X'X)⁻¹ s)`, `s` = sum of regressor
  rows in the window (includes estimation error of α, β).
* **Single event**: t-test with `T − k` df, and the SQ test (Gelbach, Helland & Klick
  2013): the share of same-length placebo CARs in the estimation window at least as
  extreme.
* **Cross-section** over events of a type:
  * Patell (1976): `SAR_it = AR_it / (σ̂_i √C_it)`, `SCAR_i = Σ_t SAR_it / √(L (T_i−k)/(T_i−k−2))`,
    `Z = Σ_i SCAR_i / √N`;
  * BMP (Boehmer, Musumeci & Poulsen 1991): `t = √N · mean(SCAR) / sd(SCAR)`;
  * Kolari & Pynnönen (2010): `t_KP = t_BMP · √((1 − r̄)/(1 + (N−1) r̄))`, `r̄` = mean
    pairwise correlation of estimation-window residuals on common dates;
  * generalized sign test (Cowan 1992); Corrado (1989) rank test, multi-day form;
  * percentile bootstrap CI of the mean CAR (resampling events).
* **Design**: one observation per (story, firm); different stories for the same firm
  within one trading day are flagged `confounded` (and `confounded_earnings`), and
  windows that intersect are flagged `overlapping`; summaries are reported with and
  without confounded events. ADRs: Novo Nordisk is analysed through NVO in USD (the
  return then includes the DKK/USD move; disclosures made overnight Copenhagen time
  are mapped to the US session by the after-close rule).
* **Polarity test**: "signed" samples multiply each CAR by the ex-ante polarity; a
  positive mean says the rules predict direction.
* **Rival spillover**: for each event, the CAR of every other listed company in the
  market over the same windows. These share one calendar date, so read the KP-adjusted
  statistic.

Limits: few events per type; obesity is a small share of value for diversified firms;
day 0 is uncertain by one day for date-only sources; windows and tests were fixed in
code before any real price was analysed, and should stay fixed.

## References

Bate A. et al. (1998) A Bayesian neural network method for adverse drug reaction signal generation. *Eur J Clin Pharmacol* 54:315–321.
Benjamini Y., Hochberg Y. (1995) Controlling the false discovery rate. *JRSS B* 57:289–300.
Boehmer E., Musumeci J., Poulsen A. (1991) Event-study methodology under conditions of event-induced variance. *J Financ Econ* 30:253–272.
Broder A. (1997) On the resemblance and containment of documents. *Proc. Compression and Complexity of Sequences*.
Cohen J. (1960) A coefficient of agreement for nominal scales. *Educ Psychol Meas* 20:37–46.
Corrado C. (1989) A nonparametric test for abnormal security-price performance in event studies. *J Financ Econ* 23:385–395.
Cowan A. (1992) Nonparametric event study tests. *Rev Quant Finance Account* 2:343–358.
Dawid A., Skene A. (1979) Maximum likelihood estimation of observer error-rates using the EM algorithm. *Appl Stat* 28:20–28.
DuMouchel W. (1999) Bayesian data mining in large frequency tables, with an application to the FDA spontaneous reporting system. *Am Stat* 53:177–190.
Evans S., Waller P., Davis S. (2001) Use of proportional reporting ratios (PRRs) for signal generation from spontaneous adverse drug reaction reports. *Pharmacoepidemiol Drug Saf* 10:483–486.
Fusaroli M. et al. (2024) The REporting of A Disproportionality analysis for drUg Safety signal detection using individual case safety reports in PharmacoVigilance (READUS-PV). *Drug Saf* 47:575–584.
Gelbach J., Helland E., Klick J. (2013) Valid inference in single-firm, single-event studies. *Am Law Econ Rev* 15:495–541.
Guo C. et al. (2017) On calibration of modern neural networks. *ICML*.
Kolari J., Pynnönen S. (2010) Event study testing with cross-sectional correlation of abnormal returns. *Rev Financ Stud* 23:3996–4025.
MacKinlay A.C. (1997) Event studies in economics and finance. *J Econ Lit* 35:13–39.
Maynes E., Rumsey J. (1993) Conducting event studies with thinly traded stocks. *J Bank Finance* 17:145–157.
Norén G.N., Hopstadius J., Bate A. (2013) Shrinkage observed-to-expected ratios for robust and transparent large-scale pattern discovery. *Stat Methods Med Res* 22:57–69.
Patell J. (1976) Corporate forecasts of earnings per share and stock price behavior. *J Account Res* 14:246–276.
Platt J. (1999) Probabilistic outputs for support vector machines. *Advances in Large Margin Classifiers*.
Ratner A. et al. (2017) Snorkel: rapid training data creation with weak supervision. *PVLDB* 11:269–282.
van Puijenbroek E. et al. (2002) A comparison of measures of disproportionality for signal detection in spontaneous reporting systems. *Pharmacoepidemiol Drug Saf* 11:3–10.

The references were written from memory by the AI author; check volume and page
numbers before citing them.

## Addendum 2026-12-12 (review round 1): sensitivity analyses for the safety screen

*Appended after an independent review; sections 1–7 above are unchanged.
Code: `signals/calibration.py`; tests: `tests/test_calibration.py`.*

### A. What the review established about section 6

Counts are report-level. `N` is every FAERS report received in the window (any drug);
the comparator row is the reports that do not mention the drug. Numerator and margins
use the same window and fields. PRR, ROR, χ², IC, EBGM and BH were re-derived
independently and match. Three properties of the screen are worth stating next to
the formulas:

* The Gamma–Poisson prior is fitted to the pairs in the table only. Those pairs are
  selected for being frequently reported, so the prior mean is about 4.6 rather than
  about 1, the shrinkage is weak, and EB05 ≥ 2 does not mean what it means in a
  database-wide MGPS analysis.
* At N ≈ 12 million the χ² test rejects for almost any pair; the BH condition removes
  no pair that IC025 > 0 keeps. The q-value is retained as a column, not as evidence.
* The change-point scan is run once per watch-list pair; its bootstrap p-values (499
  draws, so never below 0.002) are now adjusted across pairs by Benjamini–Hochberg
  (`cp_q_value`).

### B. Negative-control calibration

A negative control is a reaction with no plausible causal link to the drug class
(here: common infections, accidental injuries, a few unrelated complaints; the list
and its selection rule are in `markets/obesity.yaml`, chosen by an AI reviewer and
awaiting a clinician's revision). If the screen were unbiased their ROR would scatter
around 1. It does not: on 2026-12-12 the median negative-control ROR was 1.02 for
semaglutide, 1.21 for liraglutide, 0.40 for tirzepatide and 0.23 for orforglipron.
A drug whose reports are dominated by product-use and consumer reports that list one
event has every unrelated clinical event "under-reported".

Following Schuemie et al. (2014), for each drug the log RORs θᵢ of its controls, with
Woolf standard errors sᵢ, are modelled as θᵢ ~ N(μ, τ² + sᵢ²) and (μ, τ) estimated by
maximum likelihood (μ profiled out as the precision-weighted mean; bounded search
over τ). A pair with estimate θ and standard error s is then judged against that
empirical null:

    z_cal = (θ − μ) / √(τ² + s²)        ROR_cal = exp(θ − μ)
    95% interval: exp(θ − μ ∓ 1.96 √(τ² + s²))

The interval is the simplest form of confidence-interval calibration (Schuemie et al.
2018): it assumes the systematic error measured at the null applies unchanged to real
effects, which cannot be checked without positive controls. A control whose count is
unknown (below the 999 most reported reactions of a drug) is left out, not set to
zero; fewer than five usable controls means no calibration. The share of negative
controls that meet the page's own screening rule is reported as an empirical
false-positive rate (16% on 2026-12-12).

What calibration does not do: it does not remove notoriety bias for a specific
reaction (publicity about optic neuropathy raises that pair, not the controls), it
does not de-duplicate, and it inherits whatever is wrong with the control list.

### C. Class-excluded background (masking)

When most reports of a reaction name a member of the drug's own class, the class is
in every member's comparator and hides the others ("masking", "competition bias").
The remedy is to compare the drug with reports that name no class member:

                        reaction R        not R
        drug D              a            n_D − a
        no class drug   n_R − a_C    (N − n_C) − (n_R − a_C)

`n_C` and `a_C` count reports naming at least one watched drug and are queried
directly (`faers_class_dates`, `faers_class_pair_dates`), because a report can name
two members: the per-drug counts for impaired gastric emptying add up to 6,988 for
5,766 distinct reports. Reports of other class members without D are in neither row.
Available for watch-list reactions only (`ror_noclass`, `ic025_noclass`).

This is not an active-comparator analysis: the comparator is still all of FAERS minus
the class, so confounding by indication (diabetes itself raises the risk of
gastroparesis and of ischaemic optic neuropathy) is untouched.

### D. Held-out evaluation

See `docs/evaluation_protocol.md`. Accuracy on the development set carries a Wilson
score interval; held-out metrics carry percentile-bootstrap intervals over items.

### Additional references

Schuemie M., Ryan P., DuMouchel W., Suchard M., Madigan D. (2014) Interpreting observational studies: why empirical calibration is needed to correct p-values. *Stat Med* 33:209–218.
Schuemie M., Hripcsak G., Ryan P., Madigan D., Suchard M. (2018) Empirical confidence interval calibration for population-level effect estimation studies in observational healthcare data. *PNAS* 115:2571–2577.
Wilson E.B. (1927) Probable inference, the law of succession, and statistical inference. *J Am Stat Assoc* 22:209–212.
Wisniewski A. et al. (2016) Good signal detection practices: evidence from IMI PROTECT. *Drug Saf* 39:469–490 (masking, subgrouping).

These references, too, were written from memory by an AI and need checking before citation.


## Addendum 2026-12-15: the event study as registered and first run on real prices

*Sections 1–7 are unchanged. Code: `event_radar/study.py`, `eventstudy/core.py`;
tests: `tests/test_study.py`. The design is fixed in
`docs/eventstudy_preregistration.md`; this addendum only states the formulas it adds.*

* **Event date** is the first public timestamp of the story cluster (earliest member),
  not the canonical item's date. **Confounded** = another story of the same firm with
  day 0 within ±2 trading days; confounded events are outside the primary sample.
* **Market-adjusted returns (M3)** (Brown & Warner 1985): `AR_it = R_it − R_mt`, nothing
  estimated, `σ̂_i` the standard deviation of `AR` in the estimation window (n − 1 df),
  `Var(CAR_i) = L σ̂_i²`. **M2** is the market model with the benchmark only.
* **Calendar-clustered bootstrap**: events are grouped by day 0; G days are drawn with
  replacement from the G observed; the statistic is the mean over all events on the
  drawn days (sum of CARs / number of events); the interval is the 2.5th–97.5th
  percentile over 5,000 draws, seed fixed. With two days holding CARs {1, 1} and {10},
  the possible means are 1, 4 and 10 with probabilities ¼, ½, ¼ (the test checks this).
* **Multiple testing**: Benjamini–Hochberg over the Kolari–Pynnönen p-values of the
  event types with at least 5 events, one family per table.
* **A weakness found on real data.** `r̄` in the Kolari–Pynnönen adjustment is computed
  from estimation-window residuals on common dates (section 7). For two events of the
  same firm these are largely the same numbers, so `r̄` measures how often firms repeat,
  not how correlated event-day returns are, and the adjusted statistic is far too
  small when one firm supplies many events (see the deviations log of the
  registration). Kolari & Pynnönen derive the adjustment for events that share an
  event day across different firms; applying it across dates is this project's choice
  and, on this evidence, a poor one.

Brown S., Warner J. (1985) Using daily stock returns: the case of event studies. *J Financ Econ* 14:3–31. (Written from memory by an AI; check before citing.)

## Addendum 2026-12-14 (review round 2)

Written by Claude (AI) as reviewer; not checked by a human. Review:
`docs/reviews/2026-12-14-round2.md`.

### E. Prior of the Gamma–Poisson shrinker (section 6; closes round 1, S4 as far as the data allow)

The single-gamma prior was fitted to the displayed pairs (the 100 most-reported
reactions per drug plus the watch-list), i.e. to pairs selected for a high count; its
mean was 4.56 and the shrinkage correspondingly weak. It is now fitted, by the same
zero-truncated likelihood, to **every pair whose four counts are in the snapshot**: each
watched drug's reaction list up to the API's 999-term cut-off, restricted to reactions
whose database total is known (2,581 pairs on FAERS 2026-10-28; prior mean 1.42,
α = 0.712, β = 0.503). `analyze_pairs(..., prior_pairs=...)`;
`tests/test_signals.py::test_prior_fitted_on_a_wider_set_shrinks_more_than_on_selected_pairs`
recovers a generating prior of mean 1 from a wide set and shows the upward bias of a
selected one. Effect on the table: EBGM changes by a median factor of 0.999 (largest
change −39% for a pair with a handful of reports); `flag_eb05` changes for 2 pairs. The
screening rule does not use EBGM, so the 257 flagged pairs are the same. Still not
MGPS: the prior sees only the watched drugs' pairs, is left-truncated at each drug's
999th reaction rather than at zero, and is one gamma, not a mixture of two.

### F. Sensitivity of the negative-control calibration to the control list (addendum B)

The calibrated ROR is conditional on a list of 20 reactions chosen by an AI. Two
perturbations (`signals/calibration.py::null_family`, `calibration_stability`):

* **Leave-one-out.** The null `N(mu, tau²)` is refitted without each control in turn.
  Reported per drug: the range of `exp(mu)` and the control whose removal moves `mu`
  most. Hand check in `tests/test_calibration.py`: with equal standard errors and
  `tau = 0`, `mu` is the mean, so controls `0.1 ×5, 0.7` give `mu = 0.2`, `0.22` without
  one of the five and `0.10` without the outlier.
* **Random half-lists.** 500 subsets holding half of the usable controls, drawn without
  replacement with a fixed seed; the null is refitted on each. For a pair, `cal_stability`
  is the share of half-lists under which its calibrated lower bound exceeds 1.

A pair's calibrated verdict (lower bound above 1, or not) is called **robust**
(`cal_robust`) when it is the same under the full list, under every leave-one-out list
and under at least 95% (verdict "above") or at most 5% (verdict "not above") of the
half-lists. The 95% is a convention fixed before the numbers were looked at.

Result on FAERS 2026-10-28: leaving out any one control moves the no-effect ROR within
1.00–1.06 (semaglutide), 0.39–0.41 (tirzepatide), 1.18–1.24 (liraglutide) and 0.18–0.25
(orforglipron, where one control, tinnitus, carries a fifth of `mu`). Of the 28
watch-list pairs whose calibrated lower bound is above 1, 27 are robust; the exception
is orforglipron / cholelithiasis (3 reports; above 1 under 51% of half-lists). The
round-1 reading of tirzepatide / suicidal ideation (raw 0.81, calibrated 2.04) holds
under every leave-one-out list and 96% of half-lists. Liraglutide / suicidal ideation
(calibrated 1.15, not above the null) is the one watch-list "not above" that a
different half of the list would occasionally (5%) overturn.

What this does not show: that the list is right. If all listed reactions were
under-reported for a drug for a shared reason, every sub-list would agree and be wrong
together. An independently drawn list (a clinician's) is the real test. Reference for
the calibration itself: Schuemie et al. 2014, cited in addendum B.

### G. Operational rules added in round 2

* A source that refuses the client three runs in a row (HTTP 401/403/451 or robots.txt)
  is asked again only every seven days (`pipeline.BACKOFF_AFTER`, `BACKOFF_DAYS`).
* Credentials sent as URL parameters are replaced by `REDACTED` in stored provenance and
  in error texts (`privacy.redact_url`).
* Event study: per-event paths, model parameters and day-0 abnormal returns are withheld
  from committed and published outputs on real prices pending a licence check of the
  price provider's terms (2026-12-14; `eventstudy/publish.py`). No analysis change.
  For the same reason a summary cell of a robustness model (M2, M3) with fewer than
  three events shows N and "withheld (n<3)": the mean of one event is that event's
  robustness-model CAR.

### H. Diagnostics of the weak-label layer (section 2)

`classify/diagnostics.py`, run by `radar classify`, written to
`data/derived/label_diagnostics.json` and shown on the Quality page. Definitions
(Ratner et al. 2017 for the first three): for rule *j*, **coverage** = share of items it
fires on; **overlap** = share of its firings where another rule fires too; **conflict** =
share of its firings where another rule votes for a different type. For two rules,
**agreement** on the items where both fire and **lift** = `n_ab · n / (n_a · n_b)`,
co-firing relative to independent firing. **Reference accuracy** of a rule = share of
its firings on *structured* items (type fixed by the source) where its vote equals that
type, with a Wilson interval. The **rule layer against structure** scores the
label-model decision from the votes alone on those items. Hand-computed examples:
`tests/test_label_diagnostics.py`.

Findings on the build of 2026-12-15 (976 items, rule set `907dd41e394b`, unchanged
since the held-out sheet was frozen):

* 53% of items get a rule vote, 10% get two or more (95 items), and 43% of those have
  rules voting for different types. The label model can learn a rule's accuracy only
  from those 95 items.
* On the 90 multi-vote items without a tie, the label model and a plain majority vote
  never disagree. In this corpus the model adds nothing over counting votes.
* **The conditional-independence assumption fails where it matters.** `approval_verb`
  and `approval_fda_approves` fire together 13 times as often as independent rules
  would (70 items, always in agreement): they are one rule written twice. The label
  model reads their agreement as two witnesses and estimates both at 0.97 accuracy,
  and the rule they outvote, `label_change`, at 0.16. Against source structure it is the
  other way round: the two approval rules are right on 39% and 40% of the structured
  items they fire on (the template title "FDA approves labeling supplement …" is a
  label change), `label_change` on 43 of 43.
* Where the source fixes the type and a rule also fires (435 of 828 items) the rules
  alone would agree with the source on 89% (95% interval 86–92%, κ = 0.85); 36 of the
  48 disagreements are that one confusion. Shown labels are not affected on these
  items, because structure is consulted before rules; a *news* headline about a label
  supplement that says "FDA approves" would be labelled an approval.
* Only 3 of the 148 items whose type is not fixed by structure were decided between
  conflicting rules.

No rule was changed: the rule set is frozen until the held-out sheet is scored
(`docs/evaluation_protocol.md`), and these numbers come from the full corpus, not from
a held-out sample. After scoring, the indicated repairs are to merge the two approval
rules, to let `label_change` veto them, and to replace the agreement-only accuracy
estimate by one anchored on the structured items. Reference: Ratner A. et al. (2017)
Snorkel: rapid training data creation with weak supervision. *Proc VLDB* 11:269–282
(written from memory; verify).
