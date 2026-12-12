# Roadmap

Ordered by value for the research question, not by effort.

## Needs the owner's decision (blocking)

1. **Prices.** Add `TIINGO_API_KEY` (free) as a repository secret, run the workflow,
   check the Tiingo provider against one symbol by hand, then read the first real
   event-study table. Until then the event study has only been run on synthetic prices.
2. **ClinicalTrials.gov.** Decide how to treat `Disallow: /api/` (see `docs/sources.md`).
   The differ is ready and tested on real responses.
3. **Contact for SEC.** Set the repository variable `RADAR_CONTACT`.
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
