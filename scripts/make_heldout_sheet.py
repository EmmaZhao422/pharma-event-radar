#!/usr/bin/env python
"""Draw the blind held-out labeling sheet (docs/evaluation_protocol.md).

    python scripts/make_heldout_sheet.py [--market obesity] [--data-dir data] [--force]

Writes ``gold/heldout/<market>/labeling_sheet.csv`` (no predictions in it) and
``gold/heldout/<market>/manifest.json`` (seed, sampling frame, classifier
fingerprint, SHA-256 of the sealed predictions). Refuses to overwrite an existing
sheet unless ``--force`` is given: redrawing after labels exist would break the
protocol.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import event_radar
from event_radar.classify.heldout import (
    SHEET_COLUMNS,
    classifier_fingerprint,
    draw_sample,
    stratum_of,
)
from event_radar.storage import DataStore


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--market", default="obesity")
    ap.add_argument("--data-dir", type=Path, default=Path("data"))
    ap.add_argument("--gold-dir", type=Path, default=Path("gold"))
    ap.add_argument("--n-text", type=int, default=90)
    ap.add_argument("--n-structured", type=int, default=30)
    ap.add_argument("--seed", type=int, default=20261212)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    out_dir = a.gold_dir / "heldout" / a.market
    sheet_path = out_dir / "labeling_sheet.csv"
    if sheet_path.exists() and not a.force:
        print(f"{sheet_path} exists; not overwriting (use --force only before any label has been entered)")
        return 1
    events = [e for e in DataStore(a.data_dir).read_events() if e.market == a.market]
    dev_titles: list[str] = []
    dev = a.gold_dir / a.market / "events_gold.csv"
    if dev.exists():
        with open(dev, encoding="utf-8", newline="") as fh:
            dev_titles = [r["title"] for r in csv.DictReader(fh)]
    rows = draw_sample(events, n_text=a.n_text, n_structured=a.n_structured, seed=a.seed, exclude_titles=dev_titles)
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(sheet_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=SHEET_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    by_id = {e.event_id: e for e in events}
    sealed = json.dumps({r["item_id"]: by_id[r["item_id"]].classification.event_type.value for r in rows},
                        sort_keys=True)
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = "unknown"
    canonical = [e for e in events if e.is_canonical]
    manifest = {
        "market": a.market, "created_at": datetime.now(UTC).isoformat(timespec="seconds"), "seed": a.seed,
        "frame": {"canonical_events": len(canonical), **Counter(stratum_of(e) for e in canonical)},
        "sample": dict(Counter(r["stratum"] for r in rows)),
        "excluded_development_titles": len(dev_titles),
        "code_commit_at_draw": commit,
        "classifier_fingerprint": classifier_fingerprint(Path(event_radar.__file__).parent),
        "sealed_predictions_sha256": hashlib.sha256(sealed.encode()).hexdigest(),
        "note": "The sheet contains no prediction. The sealed hash commits to the pipeline's labels at draw time "
                "without showing them; `radar classify` reports a protocol deviation if the fingerprint changes "
                "before the sheet is scored.",
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {sheet_path} ({len(rows)} items: {manifest['sample']}) and manifest.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
