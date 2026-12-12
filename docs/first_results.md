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
