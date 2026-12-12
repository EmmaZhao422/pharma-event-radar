"""On-disk layout ("git scraping").

::

    data/
      raw/<source_id>/<YYYY-MM-DD>.jsonl.gz   append-only raw records (one gzip member per run)
      state/seen/<source_id>.json             record_id -> record_hash (what has been stored)
      state/<source_id>/...                   adapter state (e.g. trial snapshots)
      state/source_health.json                last outcome per source
      prices/<SYMBOL>.csv                     cached daily prices
      derived/events.jsonl.gz                 normalized + enriched events
      derived/*.csv|json                      signals, event study, reports

Raw files are never rewritten: a re-run appends only records whose
``(record_id, record_hash)`` has not been stored before, which makes ``ingest``
idempotent and resumable.
"""

from __future__ import annotations

import gzip
import json
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from pathlib import Path
from typing import Any

from .schema import Event, RawRecord, SourceHealth


class DataStore:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    # ------------------------------------------------------------------ paths

    @property
    def raw_dir(self) -> Path:
        return self.root / "raw"

    @property
    def state_dir(self) -> Path:
        return self.root / "state"

    @property
    def derived_dir(self) -> Path:
        return self.root / "derived"

    @property
    def prices_dir(self) -> Path:
        return self.root / "prices"

    @property
    def cache_dir(self) -> Path:
        return self.root / "cache"

    def derived(self, name: str) -> Path:
        self.derived_dir.mkdir(parents=True, exist_ok=True)
        return self.derived_dir / name

    # ------------------------------------------------------------------ JSON state

    def load_state(self, name: str, default: Any = None) -> Any:
        path = self.state_dir / name
        if not path.exists():
            return default
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def save_state(self, name: str, obj: Any) -> None:
        path = self.state_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False, sort_keys=True, indent=1)
            fh.write("\n")
        tmp.replace(path)

    # ------------------------------------------------------------------ raw records

    def append_raw(self, source_id: str, records: Iterable[RawRecord], day: date) -> tuple[int, int]:
        """Append unseen records; returns ``(n_seen_in_input, n_new)``."""
        seen: dict[str, str] = self.load_state(f"seen/{source_id}.json", {})
        fresh: list[RawRecord] = []
        n = 0
        for rec in records:
            n += 1
            if seen.get(rec.record_id) == rec.record_hash:
                continue
            seen[rec.record_id] = rec.record_hash
            fresh.append(rec)
        if fresh:
            path = self.raw_dir / source_id / f"{day.isoformat()}.jsonl.gz"
            path.parent.mkdir(parents=True, exist_ok=True)
            with gzip.open(path, "ab") as fh:  # appending creates a new gzip member
                for rec in fresh:
                    fh.write(rec.model_dump_json().encode("utf-8"))
                    fh.write(b"\n")
            self.save_state(f"seen/{source_id}.json", seen)
        return n, len(fresh)

    def iter_raw(self, source_id: str | None = None) -> Iterator[RawRecord]:
        """All stored raw records, oldest file first."""
        if not self.raw_dir.exists():
            return
        sources = [source_id] if source_id else sorted(p.name for p in self.raw_dir.iterdir() if p.is_dir())
        for sid in sources:
            for path in sorted((self.raw_dir / sid).glob("*.jsonl.gz")):
                with gzip.open(path, "rt", encoding="utf-8") as fh:
                    for line in fh:
                        if line.strip():
                            yield RawRecord.model_validate_json(line)

    def latest_raw(self, source_id: str | None = None) -> dict[tuple[str, str], RawRecord]:
        """Latest version of each record keyed by ``(source_id, record_id)``."""
        out: dict[tuple[str, str], RawRecord] = {}
        for rec in self.iter_raw(source_id):
            out[(rec.source_id, rec.record_id)] = rec
        return out

    # ------------------------------------------------------------------ events

    def write_events(self, events: Iterable[Event], name: str = "events.jsonl.gz") -> Path:
        path = self.derived(name)
        with gzip.open(path, "wt", encoding="utf-8") as fh:
            for ev in events:
                fh.write(ev.model_dump_json())
                fh.write("\n")
        return path

    def read_events(self, name: str = "events.jsonl.gz") -> list[Event]:
        path = self.derived_dir / name
        if not path.exists():
            return []
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return [Event.model_validate_json(line) for line in fh if line.strip()]

    def write_json(self, name: str, obj: Any) -> Path:
        path = self.derived(name)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False, indent=1, default=_json_default)
            fh.write("\n")
        return path

    def read_json(self, name: str, default: Any = None) -> Any:
        path = self.derived_dir / name
        if not path.exists():
            return default
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    # ------------------------------------------------------------------ health

    def load_health(self) -> dict[str, SourceHealth]:
        raw = self.load_state("source_health.json", {})
        return {k: SourceHealth.model_validate(v) for k, v in raw.items()}

    def save_health(self, health: dict[str, SourceHealth]) -> None:
        self.save_state("source_health.json", {k: json.loads(v.model_dump_json()) for k, v in health.items()})


def _json_default(o: Any) -> Any:
    if isinstance(o, datetime | date):
        return o.isoformat()
    if hasattr(o, "item"):
        return o.item()
    if hasattr(o, "model_dump"):
        return o.model_dump(mode="json")
    raise TypeError(f"not JSON serializable: {type(o)!r}")
