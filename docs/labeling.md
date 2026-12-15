# Human labels: how they are collected and scored

Written 2026-12-14 by Claude (an AI model) at Emma Zhao's direction. Status on that
day: **the tool exists and was tested end to end with a synthetic test file; no person
has labelled anything yet.**

## Why

Every quality number of this project was, until now, one AI agreeing with another
(`docs/reviews/2026-12-12-round1.md`, `docs/evaluation_protocol.md`). The protocol froze
a blind sample of 120 events on 2026-12-12 and asked for a person to label it in a
spreadsheet. Nobody did, because a 120-row CSV is unpleasant. This is the same sample
as a web page.

## For the labeler (给标注的人)

1. Open <https://emmazhao422.github.io/pharma-event-radar/label/>. The Chinese
   instructions are at the top of the page (中文说明在页面顶部).
2. Type a nickname, label one item at a time (30 items take about 15 minutes; the page
   saves after every item and resumes where you stopped).
3. Do not look up the items on the dashboard first. Tick "already seen" if you had.
4. Press **Export my labels**. Upload the downloaded file to
   [`labeling/submissions/`](../labeling/submissions/): on GitHub open that folder →
   **Add file** → **Upload files** → drop the file → **Commit changes** (direct link:
   <https://github.com/EmmaZhao422/pharma-event-radar/upload/main/labeling/submissions>).
   Or hand the file to an AI assistant and ask it to commit it to that folder.
5. Nothing else. A few minutes later [`docs/human_eval/report.md`](human_eval/report.md)
   holds the result and the page says "Human-verified: n=…".

A second person does the same with a different nickname (the protocol asks for at
least 40 items); the report then includes inter-annotator kappa.

## What is blind, exactly

* The page loads `label/sheet.json` (built by `labeling/build_sheet.py` from the frozen
  `gold/heldout/obesity/labeling_sheet.csv`; **not a new draw**): item id, title, source,
  date, stored summary, link, linked entities. It has no event type, polarity,
  confidence, method or stratum, and a test enforces that.
* The page never requests the dashboard's data files. The pipeline's labels are not
  copied under `label/`.
* The linked entities shown are the pipeline's entity links (needed to ask "good or bad
  for whom"). That is the one machine output the labeler sees.
* Not blind by force: the labels of these events are public on the dashboard and in
  `data/derived/`. The labeler is asked not to look, and can flag an item as seen.
* Nothing is revealed after an item is submitted either. The report shows totals and
  confusion tables, never "item X: you said A, the pipeline said B", so a second
  labeler stays blind and nobody is tempted to tune on the held-out set.

## What happens to a submission

`.github/workflows/human-labels.yml` runs on every push that touches
`labeling/submissions/`. It runs `python scripts/score_human_labels.py` (standard
library only, no network), commits `docs/human_eval/report.md` and `summary.json`, and
starts the `site` workflow, which publishes `summary.json` as `label/human_eval.json`.

The script reports, per labeler: agreement with a Wilson 95% interval and Cohen's kappa
with a bootstrap 95% interval (2,000 resamples, fixed seed) for the event type — on the
`text` stratum (the protocol's primary endpoint), on the `structured` stratum and on
both — the confusion table, per-class precision and recall of the pipeline, the same
for polarity per (item, entity), the share of items judged relevant, and for two
labelers inter-annotator agreement and kappa. It also re-checks the protocol: whether
the classifier files and the stored labels of the 120 items are still the ones sealed
at the draw; if not, the report and the status line say **PROTOCOL DEVIATION**.

Run it by hand: `python scripts/score_human_labels.py` (add `--fill-sheet out.csv` to
write the protocol's CSV sheet with the labels filled in; copying that over
`gold/heldout/obesity/labeling_sheet.csv` makes `radar classify` and the Quality page
report the same labels through the older path).

## For a maintainer or an AI assistant taking over

* Engine `labeling/app/label.js` is shared with pharma-talent-atlas; what is asked is in
  `labeling/app/config.js`. The event types there must equal `taxonomy.EventType`
  (`tests/test_human_labels.py` checks it). The one-line definitions paraphrase
  `gold/README.md`; change both together.
* Published by `publish_labeling()` in `src/event_radar/site/builder.py` (skipped in the
  offline demo build).
* The Quality page does not show the human result yet. `label/human_eval.json` has a
  ready sentence in `display` and the numbers in `fields` / `primary`; wiring it into
  `site/static/app.js` is open.
* A submission whose labeler id starts with `test` is scored but never counted as
  human. Do not commit one; a test fails if one is present.
* Do not regenerate or "fix" files in `labeling/submissions/`. They are a person's work.
* When all 120 items are labelled, append the result to the log in
  `docs/evaluation_protocol.md` (rule 3: the first complete scoring is the result).

## Not done

* No person has used the page yet; the 15-minutes-per-30 figure is an estimate.
* The definitions shown next to the event types were written by an AI from the labeling
  guide and have not been reviewed by a person.
* Dedup pairs (protocol, last section) have no labeling page.
