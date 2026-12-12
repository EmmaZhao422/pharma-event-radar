# First real results (run of 2026-12-12)

Everything below comes from the committed `data/` directory, produced by
`radar run-all --since 2024-12-01` on 2026-12-12 from the build sandbox (generic
User-Agent, robots.txt honoured). Numbers are a snapshot; the workflow will move them.
**Nothing here is medical or investment advice, and nothing here has been checked by
a human yet.**

## What was collected

| | |
|---|---|
| Sources fetched successfully | 18 of 21 enabled (failed: `ctgov` — robots.txt; `company_ir` — Lilly feed HTTP 403; skipped: `prices` — no provider) |
| Raw records stored | 4,060 |
| Events after relevance filtering | 714 (623 stories), dated 2023-12-23 to 2026-12-11 |
| Backfill actually achieved | 24 months for Drugs@FDA, enforcement, Federal Register, SEC 8-K/6-K + full-text search, Nasdaq Nordic announcements, Europe PMC. Labels/shortages: current state only. RSS feeds (FDA, EMA, STAT, BioPharma Dive, Drugs.com, PR Newswire): the last hours-to-days only, as expected |

Events by source: Europe PMC 328, Nasdaq Nordic 97, openFDA enforcement 77, Drugs@FDA
68, SEC full-text search 52, SEC submissions 45, Federal Register 28, shortages 6,
labels 5, Drugs.com 3, EMA 2, STAT 1, PR Newswire 1, BioPharma Dive 1.

Events by type: scientific publication 329, other 78, financial guidance 78, recall
77, regulatory approval 41, label change 41, positive trial readout 28, deal 16,
pricing/access/policy 8, shortage/supply 6, trial status change 5, CRL 3, negative
readout 3, manufacturing 1. No `safety_communication`, `litigation` or
`trial_readout_mixed` event was produced in this run — the sources that carry those
(regulator feeds with history, court dockets, trade press) are shallow or missing.

How the type was decided: structured 568, rules 81, text model 3, undecided
(`other`) 62.

Highest-scoring stories include the Wegovy pill approval (2025-12-22; Drugs@FDA row
and Novo's announcement joined into one story), the Wegovy MASH indication
(2025-08-15), the Foundayo original approval (2026-04-01) and its type 2 diabetes
approval (2026-12-11).

## Classifier quality (read the caveats)

* **Weak-label cross-validation** of the text model (473 items, 8 classes, 5-fold):
  accuracy 0.966, macro-F1 0.823, Brier 0.071, ECE 0.089. This measures agreement with
  the rules on held-out text, not truth. Three classes had too few examples to learn.
* **Gold set** (37 real events, AI-labeled): accuracy 0.865, macro-F1 0.809, Cohen's
  κ 0.843; subject-polarity agreement 0.63 (n = 30).
  **This is a development-set number.** The first run scored accuracy 0.51 / κ 0.45;
  the label model's class prior and a dozen rules were then changed after reading the
  errors. An untouched test set does not exist yet. Remaining disagreements are mostly
  readouts the annotator called "mixed" (met the endpoint, disappointed expectations),
  which headline rules cannot see.
* **Dedup** on 24 AI-labeled pairs: precision 0.91, recall 1.00 — also a development
  number: the pairs were chosen while designing the registry-linking rule.

## Safety signals (FAERS, data version 2026-10-28)

Window: reports received since 2018-01-01 (12,437,931 reports). Reports mentioning the
active substance in any role: tirzepatide 181,226; semaglutide 111,174; liraglutide
23,450; orforglipron 3,054. 418 drug–reaction pairs analysed; 257 meet the screening
rule (≥ 3 reports, IC025 > 0, BH q < 0.05).

Watch-list pairs with the strongest disproportionality (ROR with 95% CI; IC025):

| Drug | Reaction (MedDRA PT) | Reports | Expected | ROR (95% CI) | IC025 |
|---|---|---|---|---|---|
| semaglutide | optic ischaemic neuropathy | 1,136 | 20.9 | 105.7 (97.4–114.6) | 5.64 |
| semaglutide | impaired gastric emptying | 4,548 | 91.8 | 91.9 (88.3–95.6) | 5.58 |
| liraglutide | impaired gastric emptying | 564 | 19.4 | 31.5 (28.9–34.3) | 4.71 |
| semaglutide | medullary thyroid cancer | 71 | 2.2 | 44.8 (34.0–59.0) | 4.37 |
| semaglutide | ileus | 833 | 56.1 | 17.1 (15.9–18.4) | 3.78 |
| tirzepatide | impaired gastric emptying | 1,875 | 149.6 | 15.3 (14.5–16.0) | 3.58 |
| semaglutide | pancreatitis | 1,733 | 207.3 | 9.1 (8.6–9.5) | 2.99 |
| tirzepatide | optic ischaemic neuropathy | 188 | 34.1 | 5.9 (5.1–6.9) | 2.23 |
| tirzepatide | pancreatitis | 1,455 | 337.8 | 4.6 (4.3–4.8) | 2.03 |
| semaglutide | suicidal ideation | 825 | 382.6 | 2.2 (2.0–2.3) | 1.01 |

Not disproportionate in this screen: tirzepatide / suicidal ideation (ROR 0.81),
alopecia for semaglutide and liraglutide, aspiration pneumonia for all three.

How to read this, and how not to:

* These are **reporting** ratios against all other FAERS reports. They are not
  incidence, not relative risk, and not evidence of causation. Every listed reaction
  is already labeled or has been publicly reviewed, and publicity itself generates
  reports.
* The change-point scan puts the largest upward shift in the reporting share in
  **2024Q3 for many pairs at once** (gastric emptying, ileus and intestinal obstruction
  for semaglutide, liraglutide and tirzepatide; NAION for semaglutide). One quarter
  shared across drugs and reactions points to a common reporting cause rather than a
  drug-specific change. Candidates, from the AI author's memory and **not verified
  here**: litigation-driven reporting (gastrointestinal-injury lawsuits were
  consolidated in 2024) and coverage of a NAION cohort study published in July 2024.
  A step after publicity is what notoriety bias looks like; these data cannot
  separate it from a real effect.
* The background is not a comparable population (diabetes/obesity patients vs.
  everyone in FAERS), counts include reports where the drug was only concomitant, and
  compounded products are mixed in under the same active substance.
* The top non-watch-list terms are product-use artefacts ("weight loss poor",
  "intercepted product selection error", "accidental underdose"), a reminder that
  large disproportionality often measures how a product is used and reported.
* Orforglipron has 3,054 reports eight months after approval; its intervals are wide
  and early-launch reporting (Weber effect) dominates.

## Event study

**Not run on real prices.** No keyless price source permits automated access (Stooq:
browser check; Yahoo chart host: robots.txt disallows everything), and no API key was
available. The method has only been exercised on synthetic series (unit tests with
planted jumps, and the offline demo). To produce the first real table: add a free
Tiingo key as the repository secret `TIINGO_API_KEY`, run the `ingest` workflow, and
check one symbol's prices by hand before reading any statistic.

## What a reader should take from this run

1. The registries-first design works: most dated, typed events come from structured
   official records, with exact dates and no language model.
2. News coverage is thin by construction (free, permitted sources only) and
   ClinicalTrials.gov is missing; the event stream under-represents trial milestones,
   litigation, payer decisions and Lilly's own announcements.
3. Every quality number above is either against weak labels or against AI-assigned
   labels on a set that was used for tuning. A human-labeled, held-out set is the
   single most valuable next step.

## Addendum 2026-12-12, later the same day (review round 1)

*Appended after an independent review (`docs/reviews/2026-12-12-round1.md`). The
sections above are the first report and are left as written; where this addendum
contradicts them, this addendum is the one that was reproduced.*

### Corrections

1. **Weak-label cross-validation.** The figures above (accuracy 0.966, macro-F1 0.823,
   Brier 0.071, ECE 0.089) could not be reproduced. Re-running the committed code on
   the committed data of that commit gives accuracy 0.962, macro-F1
   0.773, Brier 0.074, ECE 0.074 (n = 473), identically on
   Python 3.12 and 3.13. Use these. The gold-set figures (0.865, κ 0.843, polarity
   0.63) do reproduce.
2. **"Not disproportionate: tirzepatide / suicidal ideation (ROR 0.81)" must not be
   read as reassurance.** See the negative-control table below: for tirzepatide,
   reactions with no known link to the drug have a median ROR of
   0.40, so 0.81 is *above* the drug's own "nothing here" level. The
   calibrated ROR is 2.04 (1.17–3.54), about the same as semaglutide's. This is
   still a statement about reports, made after regulators had publicly reviewed the
   topic (in 2023–2024, from the reviewer's memory and not verified here; publicity
   generates reports); it is not evidence that either drug
   causes suicidal ideation, and equally not evidence that tirzepatide does not.
3. **ClinicalTrials.gov.** From 14:54 until about 15:23 UTC the repository held 327
   ClinicalTrials.gov records and 386 derived events, fetched by the first Actions run
   although the host's robots.txt disallows `/api/` (a robots-parser bug on Python
   3.12, review finding C1). They were removed; the counts in "What was collected"
   (714 events, 623 stories) describe the data before and after that episode.
4. **Sources.** `company_ir` is no longer requested (403 from Lilly's host).
   `sec_edgar` and `sec_fts` answer 403 to the GitHub Actions runner; their events
   date from the sandbox run and are not being refreshed.

### Safety signals after two sensitivity analyses

Method: `docs/methodology.md`, addendum B and C. Same data (FAERS version
2026-10-28, 12,437,931 reports).

Negative controls (20 reactions with no known link to the class; list chosen by an AI
reviewer, not by a clinician):

| Drug | Controls | Median ROR of controls | 95% of the null | Controls meeting the screening rule |
|---|---|---|---|---|
| semaglutide | 20 | 1.02 | 0.62–1.68 | 6 |
| tirzepatide | 20 | 0.40 | 0.23–0.69 | 0 |
| liraglutide | 19 | 1.21 | 0.78–1.90 | 7 |
| orforglipron | 20 | 0.23 | 0.11–0.48 | 0 |

Across the four drugs 13 of 79 negative-control pairs meet the screening rule: an
empirical false-positive rate of 16% for a rule that flags 257 of 418 pairs.

Watch-list pairs, raw, calibrated against each drug's negative controls, and against a
background without any report that names a watched drug
(315,323 such reports; 3,581 name two or more of the drugs):

| Drug | Reaction | Reports | ROR (95% CI) | Calibrated ROR (95% interval) | ROR vs. no-class background (95% CI) |
|---|---|---|---|---|---|
| semaglutide | optic ischaemic neuropathy | 1,136 | 105.7 (97.4–114.6) | 103.3 (62.6–170.5) | 121.7 (111.9–132.5) |
| semaglutide | impaired gastric emptying | 4,548 | 91.9 (88.3–95.6) | 89.8 (54.7–147.5) | 114.8 (110.1–119.7) |
| liraglutide | impaired gastric emptying | 564 | 31.5 (28.9–34.3) | 26.0 (16.5–40.9) | 66.3 (60.7–72.5) |
| tirzepatide | impaired gastric emptying | 1,875 | 15.3 (14.5–16.0) | 38.3 (22.1–66.3) | 28.1 (26.7–29.7) |
| semaglutide | pancreatitis | 1,733 | 9.1 (8.6–9.5) | 8.9 (5.4–14.6) | 9.8 (9.4–10.3) |
| tirzepatide | pancreatitis | 1,455 | 4.6 (4.3–4.8) | 11.4 (6.6–19.8) | 5.0 (4.8–5.3) |
| tirzepatide | optic ischaemic neuropathy | 188 | 5.9 (5.1–6.9) | 14.8 (8.4–26.1) | 12.2 (10.5–14.3) |
| semaglutide | suicidal ideation | 825 | 2.19 (2.04–2.34) | 2.14 (1.30–3.52) | 2.18 (2.04–2.34) |
| tirzepatide | suicidal ideation | 508 | 0.81 (0.74–0.89) | 2.04 (1.17–3.54) | 0.82 (0.75–0.90) |
| liraglutide | suicidal ideation | 112 | 1.39 (1.15–1.67) | 1.15 (0.71–1.86) | 1.40 (1.16–1.69) |
| tirzepatide | pneumonia aspiration | 41 | 0.20 (0.15–0.27) | 0.50 (0.27–0.94) | 0.20 (0.15–0.27) |

How to read the three columns together:

* The large ratios (optic ischaemic neuropathy and gastric emptying for semaglutide)
  survive both analyses. They also show a step in 2024Q3 (BH-adjusted across pairs),
  the signature of stimulated reporting; neither analysis can separate that from a
  real effect.
* Class members mask each other: tirzepatide's and liraglutide's ratios for gastric
  emptying and optic neuropathy roughly double once the class is taken out of the
  background.
* Ratios near or below 1 mean little without the calibrated column, because the
  "nothing here" level differs up to fivefold between drugs.
* None of this is incidence, relative risk or causation. The comparator is still
  everyone in FAERS, not comparable patients.
