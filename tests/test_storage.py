from __future__ import annotations

from datetime import UTC, date, datetime

from event_radar.schema import Provenance, RawRecord, SourceHealth, content_hash
from event_radar.storage import DataStore

from .helpers import make_event


def rec(rid: str, payload: dict, source: str = "s1") -> RawRecord:
    return RawRecord(source_id=source, record_id=rid, record_hash=content_hash(payload), kind="k", payload=payload,
                     market="obesity", provenance=Provenance(request_url="https://x.test", http_status=200,
                                                             fetched_at=datetime(2026, 12, 12, tzinfo=UTC),
                                                             content_hash="h"))


def test_append_is_idempotent_and_append_only(tmp_path) -> None:
    store = DataStore(tmp_path)
    day = date(2026, 12, 12)
    assert store.append_raw("s1", [rec("a", {"v": 1}), rec("b", {"v": 1})], day) == (2, 2)
    path = tmp_path / "raw" / "s1" / "2026-12-12.jsonl.gz"
    size = path.stat().st_size
    assert store.append_raw("s1", [rec("a", {"v": 1}), rec("b", {"v": 1})], day) == (2, 0)
    assert path.stat().st_size == size  # nothing rewritten
    # a changed payload is a new version; a second gzip member is appended to the same file
    assert store.append_raw("s1", [rec("a", {"v": 2})], day) == (1, 1)
    assert path.stat().st_size > size
    assert [r.payload["v"] for r in store.iter_raw("s1")] == [1, 1, 2]
    latest = store.latest_raw()
    assert latest[("s1", "a")].payload == {"v": 2} and len(latest) == 2


def test_content_hash_ignores_key_order() -> None:
    assert content_hash({"a": 1, "b": 2}) == content_hash({"b": 2, "a": 1})


def test_events_and_health_roundtrip(tmp_path) -> None:
    store = DataStore(tmp_path)
    ev = make_event("FDA approves Wegovy pill")
    store.write_events([ev])
    back = store.read_events()
    assert back == [ev]
    h = SourceHealth(source_id="s1", run_at=datetime(2026, 12, 12, tzinfo=UTC), ok=True, records_new=3)
    store.save_health({"s1": h})
    assert store.load_health()["s1"].records_new == 3
    assert store.read_events("missing.jsonl.gz") == []
    assert store.load_state("nope.json", {"d": 1}) == {"d": 1}
