# labeling/ — blind human labels

Everything a person needs to label the frozen held-out sample in a browser, and the
place where the exported labels go. Full explanation: [`docs/labeling.md`](../docs/labeling.md).
中文说明在标注页面顶部： <https://emmazhao422.github.io/pharma-event-radar/label/>

| Path | What | Published on the site? |
|---|---|---|
| `app/` | the labeling page (`index.html`, `label.css`, `label.js`, `config.js`) | yes, as `label/` |
| `sheet.json` | the 120 held-out items: id, title, source, date, summary, link, linked entities. **No machine label.** | yes, as `label/sheet.json` |
| `manifest.json` | which frozen sheet this is, with hashes | no |
| `build_sheet.py` | rebuilds `sheet.json` from `gold/heldout/obesity/labeling_sheet.csv` (does not redraw) | no |
| `submissions/` | exported label files, one or more per labeler | no |

The pipeline's labels for these items are read by `scripts/score_human_labels.py` from
`data/derived/events.jsonl.gz`. They are never copied into this folder or under `label/`.

Written by Claude (an AI model) at Emma Zhao's direction, 2026-12-14. Files in
`submissions/` are written by people.
