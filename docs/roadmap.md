# Roadmap

Ordered by value for the research question, not by effort.

## Needs the owner's decision (blocking)

1. **Prices.** Add `TIINGO_API_KEY` (free) as a repository secret, run the workflow,
   check the Tiingo provider against one symbol by hand, then read the first real
   event-study table. Until then the event study has only been run on synthetic prices.
2. **ClinicalTrials.gov.** Decide how to treat `Disallow: /api/` (see `docs/sources.md`).
   The differ is ready and tested on real responses.
3. **Contact for SEC.** Done 2026-12-14 as a repository variable; move it to a repository
   *secret* named `RADAR_CONTACT` and delete the variable (a variable is printed in the
   public run log; `docs/reviews/2026-12-14-round2.md`, H3).
4. **Human pass over the gold set** (`gold/README.md`): 37 events and the dedup pairs.

## Next, in order

5. **Pre-register the event study.** Freeze windows, tests, sample filters and the
   polarity rules in a dated file before the first real price run; report every
   deviation.
6. **Expectation-aware polarity.** A "positive" readout can be a negative surprise.
   Use the pre-event consensus where a free source exists, or report unsigned |CAR|
   next to the signed test.
7. **Safety module, properly.** (a) active-comparator background (other antidiabetics)
   to reduce indication confounding; (b) suspect-only counts from the quarterly FAERS
   ASCII files instead of openFDA counts, with case-level de-duplication; (c) the
   two-component MGPS prior; (d) test whether dated safety communications in the event
   set are followed by a step in reporting (notoriety), which FAERS is well suited for.
8. **Disappearing records as events.** A shortage entry that vanishes is news;
   snapshot-and-diff the shortage list and EMA's medicine/shortage JSON files.
9. **EMA structured data** (medicines, DHPCs, shortages JSON tables) and the openFDA
   Complete Response Letter archive (strip personal names).
10. **Entity resolution with RxNorm** (RxNav API): keep brand ↔ ingredient mappings
    current instead of hand-maintaining aliases.
11. **Sector factor choice.** Compare market-only, market + XBI and a peer-portfolio
    benchmark; report sensitivity.
12. **Alerting.** An issue or e-mail when a source fails three runs in a row or a feed's
    oldest item is newer than the previous run (items were missed).
13. **Second market for real.** `markets/alzheimers.yaml` proves configurability but
    has never been run live.

## Deliberately out of scope

Scraping sites that block automated clients, paid data, anything presented as medical
or investment advice.

## After review round 1 (2026-12-12) — appended

Done in that round: negative-control calibration and class-excluded background for
the safety screen; FDR across change-point scans; a frozen blind held-out sheet with
scoring code; a robots.txt parser that does not depend on the Python version; a
site-only publish workflow; `radar events`.

Still the owner's decisions (blocking): `RADAR_CONTACT` for SEC (the scheduled run gets
403 from SEC without it); ClinicalTrials.gov; purging personal data from git history.

Next, by rigor per unit of effort:

1. Label the held-out sheet (`gold/heldout/README.md`), with a second annotator on 40
   rows. Then the same for 200 randomly drawn dedup pairs.
2. Positive controls for the safety screen (labelled reactions) and an ROC curve of
   the screening rule on positive vs. negative controls; have a clinician revise the
   negative-control list.
3. Active-comparator background (other antidiabetic classes via
   `patient.drug.openfda.pharm_class_epc`) next to the class-excluded one.
4. Pre-register the event study (windows, tests, samples) in `docs/` *before* the
   first real price is loaded; replace the i.i.d. bootstrap by a date-block bootstrap;
   floor the Kolari–Pynnönen correlation at zero and report how many pairs entered it.
5. Interrupted-time-series test of notoriety with publicity dates fixed in advance
   and other class members as controls.
6. Front-end: filters in the URL, export of a filtered list, a per-asset timeline,
   calibrated and no-class columns in the signal table.
7. Make the ingest workflow's commit step safe against a concurrent push
   (re-stage `data/` and `site/dist/` on the new upstream instead of failing the rebase).

