# Evaluation protocol: a frozen held-out test of the event labels

Written 2026-12-12 (review round 1). Status: **sheet drawn, no label entered yet.**

## Why

Every quality number published so far is a **development-set number on AI-assigned
labels**:

* The 37 events in `gold/obesity/events_gold.csv` were labelled by an AI model.
* The first run against them scored accuracy 0.51 and κ 0.45. The label model's class
  prior and about a dozen rules were then changed *after reading the errors*, which is
  how accuracy 0.865 and κ 0.843 were reached.
* The 24 dedup pairs were chosen while the registry-linking rule was being designed.

Such numbers show that the rules were fitted to those items. They do not estimate how
the pipeline labels an item it has not seen. This protocol produces a number that does.

## What is frozen, and when

| Item | Frozen at | Where |
|---|---|---|
| Sample (120 events) | 2026-12-12, seed 20261212 | `gold/heldout/obesity/labeling_sheet.csv` |
| Sampling frame and stratum sizes | same | `gold/heldout/obesity/manifest.json` |
| Classifier | fingerprint (SHA-256 of `classify/lfs.py`, `label_model.py`, `model.py`, `pipeline.py`, `polarity.py`, `taxonomy.py`, `entities.py`) | manifest |
| The pipeline's own labels for the sample | SHA-256 of the sealed predictions (the predictions themselves are not in the folder) | manifest |
| Metrics and analysis | this document | — |

**Sampling.** Frame: all canonical events (one per story) in
`data/derived/events.jsonl.gz` on the draw date, minus the 37 development items.
Two strata: `text` — the type was decided by rules, the text model, or not at all
(140 events in the frame, 90 sampled); `structured` — the type follows from the
source's own structure, e.g. a recall record (483 in the frame, 30 sampled). Events
are sorted by id and drawn with Python's `random.Random(20261212)`; the rows are then
shuffled. `scripts/make_heldout_sheet.py` reproduces the sheet exactly from the same
data and refuses to overwrite an existing sheet.

**Blinding.** The sheet has no prediction, no confidence and no method column. The
labeller works from the headline, the excerpt and the source link, and does not open
the dashboard or `events.json` for these items until the sheet is complete.
(Titles of `structured` items are written by the adapters and often state the type;
that stratum is therefore reported separately and is not the primary result.)

## Labelling

Follow "How to label" in `gold/README.md`. Per row: `relevant` (y/n: is this item
about the obesity/incretin market at all?), `event_type` (one taxonomy value; use
`other` if none fits), `subject_entity`, `polarity` for the subject (−1/0/1, decided
without looking at share prices), `labeler` (initials), `status` = `human-labeled`.
Do not skip hard items; write the doubt in `notes`.

**Second annotator.** A second person labels at least 40 of the 120 rows
independently, in the `event_type_2` / `labeler_2` columns of a *separate copy* that
is merged afterwards. Inter-annotator κ bounds what any classifier can score against
these labels; without it the result cannot be interpreted.

## Analysis (fixed in advance)

Primary endpoint: **Cohen's κ and accuracy of the event type on the `text` stratum**,
with a 95% percentile-bootstrap interval (2,000 resamples of items).
Secondary: the same on the `structured` stratum and overall (not weighted to the
frame; the strata are reported side by side); macro-F1; share of sampled items judged
relevant (precision of the relevance filter); polarity agreement for the subject
entity; inter-annotator agreement and κ.

`radar classify` computes all of this from the sheet (`classify/heldout.py`), writes
`data/derived/heldout_eval.json`, and adds one sentence to the notes shown on the
Quality page. With a partly filled sheet it reports interim numbers and says so.

## Rules

1. **No tuning on this set.** Do not read disagreements to change rules. Error
   analysis of the held-out set is allowed once, after scoring, and only for a write-up.
2. **Rule changes before scoring are a protocol deviation.** `radar classify`
   compares the classifier fingerprint with the frozen one and prints "PROTOCOL
   DEVIATION" in the note if they differ. If rules must change first, redraw the sheet
   (`--force`) *before any label is entered* and say so here.
3. **One shot.** The first complete scoring is the result. Append it, with the date
   and the commit, to the log below. A later classifier gets a *new* sample.
4. **Deviations are written down** in the log, whatever they are.

## Dedup pairs

The same applies to deduplication: draw 200 random pairs stratified by MinHash
similarity band (not chosen by hand), label "same story / different story" blind, and
report pairwise precision and recall with intervals. Not yet implemented; listed in
`docs/roadmap.md`.

## Log

| Date | Event |
|---|---|
| 2026-12-12 | Protocol written; sheet drawn (120 items; frame 623 canonical events, 140 text / 483 structured). No labels yet. Drawn by an AI reviewer; the owner has not yet read the protocol. |
