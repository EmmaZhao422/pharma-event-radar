# Held-out labelling sheet — for Emma

This folder holds the **only evaluation set that has not been used to tune anything**.
Please keep it that way: the value of the result depends on it.
Protocol: [`docs/evaluation_protocol.md`](../../docs/evaluation_protocol.md).

## What to do (about 2–3 hours)

1. Open `obesity/labeling_sheet.csv` in a spreadsheet (120 rows, UTF-8, comma-separated).
2. **Before you finish, do not open** the dashboard, `events.json`, `events.jsonl.gz`
   or `data/derived/gold_eval.json` for these items. The sheet deliberately contains
   no prediction. If you already know what the pipeline said about an item, write
   "seen" in `notes`.
3. For each row, read `title`, `summary` and, where they are not enough, the `url`. Fill in:

   | Column | Value |
   |---|---|
   | `relevant` | `y` if the item is about the obesity / incretin market, else `n` (then `event_type` = `other`) |
   | `event_type` | exactly one of: `regulatory_approval`, `regulatory_rejection_crl`, `label_change`, `safety_communication`, `recall`, `shortage_supply`, `trial_readout_positive`, `trial_readout_negative`, `trial_readout_mixed`, `trial_status_change`, `deal_licensing_mna`, `pricing_access_policy`, `litigation`, `manufacturing_capacity`, `financial_guidance`, `scientific_publication`, `other` |
   | `subject_entity` | the market-config id of the company the item is about (`novo_nordisk`, `eli_lilly`, …), or empty |
   | `polarity` | `-1`, `0` or `1` for that company — decided **without** looking at the share price |
   | `labeler` | your initials |
   | `status` | change `unlabeled` to `human-labeled` |
   | `notes` | anything doubtful |

   The definitions are in [`gold/README.md`](../README.md) ("How to label"). Label
   what the item *is*, not what would make the pipeline look good. Hard cases are the
   point; do not skip them.
4. Leave `event_type_2` and `labeler_2` empty. They are for a **second person**, who
   should label at least 40 rows in their own copy without seeing yours.
5. Save as CSV with the same columns, commit, and run `radar classify` (or
   `make site`). The result appears in `data/derived/heldout_eval.json` and as one
   sentence on the Quality page. Append it to the log in the protocol.

## What not to do

* Do not change rules in `src/event_radar/classify/` between now and the scoring. If
  you do, `radar classify` reports a protocol deviation (it compares a fingerprint of
  those files with `obesity/manifest.json`).
* Do not redraw the sheet once a label has been entered.
* Do not use the disagreements to tune the rules. For tuning there is the development
  set (`gold/obesity/events_gold.csv`), and its numbers are labelled as such.

## Files

| File | What |
|---|---|
| `obesity/labeling_sheet.csv` | 120 events: 90 whose type was decided by rules/model/nothing (`stratum` = `text`), 30 whose type came from the source's structure. Drawn with seed 20261212 on 2026-12-12; the 37 development items were excluded |
| `obesity/manifest.json` | seed, sampling frame, classifier fingerprint, hash of the sealed predictions |

Status on 2026-12-12: drawn by an AI reviewer, **0 of 120 labelled**.
