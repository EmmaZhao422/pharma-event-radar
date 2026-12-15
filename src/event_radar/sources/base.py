"""Source adapter interface.

An adapter does two things:

* ``fetch(ctx)``: talk to the source through ``ctx.client`` and yield
  :class:`RawRecord` objects (one per item) with full provenance;
* ``to_events(record, ctx)``: turn a stored raw record into zero or more normalized
  :class:`Event` objects. This is a pure function of the record and the market
  config, so normalization can be re-run at any time from ``data/raw``.

Dataset adapters (prices, FAERS counts) only implement ``fetch``; their records feed
the analytics stages directly.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, ClassVar, Literal

from ..entities import EntityLinker
from ..market import MarketConfig
from ..net import Client, Response
from ..privacy import redact_url, scrub_text, strip_personal
from ..schema import Event, Provenance, RawRecord, content_hash, stable_hash
from ..storage import DataStore
from ..taxonomy import EventType, SourceTier

Status = Literal["live-tested", "fixture-tested", "untested-live", "blocked"]


class SourceSkipped(Exception):
    """The source was deliberately not fetched (missing optional key, nothing configured)."""


@dataclass
class FetchContext:
    client: Client
    market: MarketConfig
    store: DataStore
    now: datetime
    since: date
    linker: EntityLinker
    offline: bool = False
    max_requests_per_source: int = 400
    options: dict[str, Any] = field(default_factory=dict)


@dataclass
class NormalizeContext:
    market: MarketConfig
    linker: EntityLinker


class SourceAdapter(ABC):
    """Base class; subclasses set the class attributes and implement ``fetch``."""

    id: ClassVar[str]
    name: ClassVar[str]
    tier: ClassVar[SourceTier]
    kind: ClassVar[Literal["events", "dataset"]] = "events"
    homepage: ClassVar[str] = ""
    docs_url: ClassVar[str] = ""
    license_note: ClassVar[str] = ""
    status: ClassVar[Status] = "untested-live"
    status_note: ClassVar[str] = ""
    min_interval: ClassVar[float] = 1.0
    backfill_note: ClassVar[str] = ""
    enabled_by_default: ClassVar[bool] = True

    @abstractmethod
    def fetch(self, ctx: FetchContext) -> Iterator[RawRecord]:
        """Yield raw records. May raise; the pipeline isolates failures per source."""

    def to_events(self, rec: RawRecord, ctx: NormalizeContext) -> list[Event]:
        return []

    # ------------------------------------------------------------------ helpers

    def get(self, ctx: FetchContext, url: str, **kw: Any) -> Response:
        return ctx.client.get(url, min_interval=self.min_interval, **kw)

    @staticmethod
    def offline_miss(resp: Response) -> bool:
        """True for the 404 the replay client returns when no fixture matches a URL."""
        return resp.from_fixture and resp.status == 404

    def record(self, ctx: FetchContext, resp: Response, record_id: str, kind: str,
               payload: dict[str, Any]) -> RawRecord:
        # data minimisation: personal fields and e-mail addresses never reach data/raw
        payload = strip_personal(payload)
        return RawRecord(
            source_id=self.id,
            record_id=record_id,
            record_hash=content_hash(payload),
            kind=kind,
            payload=payload,
            market=ctx.market.id,
            synthetic=resp.synthetic,
            provenance=Provenance(
                request_url=redact_url(resp.url), fetched_at=resp.fetched_at, http_status=resp.status,
                content_hash=resp.content_hash, from_cache=resp.from_cache, from_fixture=resp.from_fixture,
                etag=resp.etag, last_modified=resp.last_modified,
            ),
        )

    def event(self, rec: RawRecord, *, title: str, url: str, event_date: date, summary: str = "",
              published_at: datetime | None = None, publisher: str | None = None,
              structured_type: EventType | None = None, structured_entities: list[str] | None = None,
              tier: SourceTier | None = None, extra: dict[str, Any] | None = None,
              sub_id: str = "") -> Event:
        return Event(
            event_id=stable_hash(self.id, rec.record_id, sub_id),
            market=rec.market,
            source_id=self.id,
            source_tier=tier if tier is not None else self.tier,
            title=scrub_text(title),
            summary=scrub_text(summary),
            url=url,
            publisher=publisher,
            published_at=published_at,
            event_date=event_date,
            fetched_at=rec.provenance.fetched_at,
            raw_uid=rec.uid,
            structured_type=structured_type,
            structured_entities=structured_entities or [],
            extra=extra or {},
            synthetic=rec.synthetic,
        )


def parse_yyyymmdd(value: str | None) -> date | None:
    """Parse ``YYYYMMDD`` or ``YYYY-MM-DD`` (also ``YYYY-MM``; day defaults to 1)."""
    if not value:
        return None
    v = value.strip()
    for fmt, n in (("%Y%m%d", 8), ("%Y-%m-%d", 10), ("%m/%d/%Y", 10), ("%Y-%m", 7)):
        try:
            return datetime.strptime(v[:n], fmt).date()
        except ValueError:
            continue
    return None


def to_utc(dt: datetime) -> datetime:
    return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
