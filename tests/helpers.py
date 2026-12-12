"""Test helpers. Headlines built here are ILLUSTRATIVE test strings, not real news."""

from __future__ import annotations

from datetime import UTC, date, datetime

from event_radar.entities import EntityLinker
from event_radar.schema import Event, stable_hash
from event_radar.taxonomy import EventType, SourceTier


def make_event(
    title: str,
    summary: str = "",
    *,
    linker: EntityLinker | None = None,
    source_id: str = "google_news",
    tier: SourceTier = SourceTier.AGGREGATOR,
    day: date = date(2026, 11, 2),
    structured_type: EventType | None = None,
    url: str | None = None,
    publisher: str | None = None,
    market: str = "obesity",
) -> Event:
    eid = stable_hash(source_id, title, summary, day.isoformat(), publisher or "")
    ev = Event(
        event_id=eid, market=market, source_id=source_id, source_tier=tier, title=title, summary=summary,
        url=url or f"https://example.test/{eid}", publisher=publisher,
        published_at=datetime(day.year, day.month, day.day, 12, tzinfo=UTC), event_date=day,
        fetched_at=datetime(2026, 12, 12, tzinfo=UTC), raw_uid=eid, structured_type=structured_type,
        synthetic=True,
    )
    if linker is not None:
        ev.entities = linker.link(title, summary)
    return ev
