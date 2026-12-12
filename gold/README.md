# Gold sets

Human-checkable reference labels used by `radar classify` and `radar dedup` to report
agreement (Cohen's kappa, accuracy, macro-F1, pairwise precision/recall).

| File | What | Status |
|---|---|---|
| `obesity/events_gold.csv` | 37 real, dated market events (2024-12-20 to 2026-12-11) with event type, subject company and polarity | **AI-labeled (Claude, 2026-12-12), awaiting human check** |
| `obesity/dedup_pairs.csv` | pairs of real items labeled same story / different story | **AI-labeled (Claude, 2026-12-12), awaiting human check** |
| `labeling_template.csv` | empty template with one example row | - |

## Where the seed events come from

The 37 events were collected by a research pass on 2026-12-12; every row has a source
URL that was requested that day (FDA, EMA, SEC, Federal Register, Nasdaq Nordic
company announcements, Lilly investor news). Six rows are flagged "partly unverified"
in `notes`: the document and its date were verified, the content or direction was not
read in full. The research notes used a finer taxonomy; the mapping to this project's
taxonomy is recorded in each row's `notes` column.

## How to label (for the human pass)

1. One row per event. `title` should be the headline as published; do not rewrite it
   to make the label obvious.
2. `event_type`: exactly one value from `event_radar.taxonomy.EventType`.
   * An approval that has happened is `regulatory_approval`; a positive CHMP opinion
     is labeled `regulatory_approval` too (note it in `notes`). Filings, PDUFA dates and
     expectations are `other`.
   * A trial readout is `positive`/`negative` by whether the *pre-specified primary
     endpoint* was met, `mixed` if it was met but the release itself or the label source
     describes a shortfall against expectations. Do **not** use the share-price
     reaction to decide.
   * Management changes, financings and restructurings are `other`.
3. `subject_entity`: the market-config id of the company the event is about (the
   sponsor for a drug event). Leave empty if no single company is the subject.
4. `polarity`: -1, 0 or 1 **for the subject entity**, decided before looking at prices.
5. Set `labeler` to your initials and `status` to `human-labeled`. Change, do not
   delete, AI-labeled rows you disagree with, and say why in `notes`.

Until a human has gone through the files, the reported kappa is agreement between two
automated labelers (rules/model vs. an AI annotator), not accuracy against truth.

## Addendum 2026-12-12 (review round 1): this folder's numbers are development numbers

The files above form a **development set**: AI-labelled, and used to revise the rules
(first run: accuracy 0.51, κ 0.45; after rule changes: 0.865, 0.843). They must not be
quoted as the classifier's accuracy. The frozen, blind, not-yet-labelled held-out
sample is in [`heldout/`](heldout/README.md); the protocol is
[`docs/evaluation_protocol.md`](../docs/evaluation_protocol.md).
