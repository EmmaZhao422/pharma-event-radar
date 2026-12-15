#!/usr/bin/env python
"""Turn the frozen held-out sheet into the file the labeling page serves.

    python labeling/build_sheet.py

Reads ``gold/heldout/obesity/labeling_sheet.csv`` (the 120 items drawn on 2026-12-12,
seed 20261212; this script does NOT redraw anything) and, for the linked entities only,
``data/derived/events.jsonl.gz``. Writes

* ``labeling/sheet.json``: item id, title, source name, date, stored summary, source
  link, linked entities, in the order of the CSV. Nothing else: no event type, no
  polarity, no confidence, no method, no stratum. This is the only item file the page
  loads, which is what makes the page blind.
* ``labeling/manifest.json``: where the sheet came from and the hashes that tie it to
  the frozen draw.

Standard library only. Written by Claude (an AI model), 2026-12-14.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHEET_CSV = ROOT / "gold" / "heldout" / "obesity" / "labeling_sheet.csv"
DRAW_MANIFEST = ROOT / "gold" / "heldout" / "obesity" / "manifest.json"
EVENTS = ROOT / "data" / "derived" / "events.jsonl.gz"
OUT = ROOT / "labeling"
SHEET_ID = "heldout-obesity-20261212"
ITEM_KEYS = ("item_id", "title", "publisher", "date", "summary", "url", "entities")


def build() -> dict:
    with open(SHEET_CSV, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    events = {}
    with gzip.open(EVENTS, "rt", encoding="utf-8") as fh:
        for line in fh:
            e = json.loads(line)
            events[e["event_id"]] = e
    items = []
    for r in rows:
        ev = events.get(r["item_id"])
        entities = [{"id": m["entity_id"], "name": m["name"], "type": m["entity_type"]}
                    for m in (ev or {}).get("entities", [])]
        items.append({"item_id": r["item_id"], "title": r["title"], "publisher": r["publisher"], "date": r["date"],
                      "summary": r["summary"], "url": r["url"], "entities": entities})
    return {"schema": "label-sheet/1", "project": "pharma-event-radar", "sheet_id": SHEET_ID, "items": items}


def main() -> int:
    sheet = build()
    text = json.dumps(sheet, ensure_ascii=False, indent=1) + "\n"
    (OUT / "sheet.json").write_text(text, encoding="utf-8")
    draw = json.loads(DRAW_MANIFEST.read_text(encoding="utf-8"))
    manifest = {
        "sheet_id": SHEET_ID,
        "n_items": len(sheet["items"]),
        "source_sheet": "gold/heldout/obesity/labeling_sheet.csv",
        "source_sheet_sha256": hashlib.sha256(SHEET_CSV.read_bytes()).hexdigest(),
        "served_sheet_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "served_fields": list(ITEM_KEYS),
        "draw": {k: draw[k] for k in ("seed", "created_at", "frame", "sample", "code_commit_at_draw",
                                      "classifier_fingerprint", "sealed_predictions_sha256")},
        "entities_from": "data/derived/events.jsonl.gz (entity links as stored on 2026-12-14; names and types only)",
        "note": "Not a new draw: the same 120 items in the same order as the frozen held-out sheet "
                "(docs/evaluation_protocol.md). The machine's labels are not in the served file; "
                "scripts/score_human_labels.py reads them from data/derived/events.jsonl.gz.",
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    print(f"wrote labeling/sheet.json ({len(sheet['items'])} items) and labeling/manifest.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
