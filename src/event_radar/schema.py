"""Core data models: raw records (with provenance) and normalized events.

``RawRecord`` is what a source adapter returns and what is appended verbatim to
``data/raw/``. ``Event`` is the single normalized schema every later stage reads and
enriches. Both are pydantic models so that anything read back from disk is validated.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .taxonomy import EventType, Polarity, SourceTier


def utcnow() -> datetime:
    """Timezone-aware current UTC time (single place to monkeypatch in tests)."""
    return datetime.now(UTC)


def stable_hash(*parts: str, length: int = 16) -> str:
    """Short, stable SHA-256 hex digest of the given string parts."""
    h = hashlib.sha256()
    for p in parts:
        h.update(p.encode("utf-8"))
        h.update(b"\x1f")
    return h.hexdigest()[:length]


def content_hash(payload: Any) -> str:
    """SHA-256 of a canonical JSON serialization (key order independent)."""
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class Provenance(BaseModel):
    """Where a raw record came from and how the fetch went."""

    model_config = ConfigDict(extra="forbid")

    request_url: str
    fetched_at: datetime
    http_status: int
    content_hash: str = Field(description="SHA-256 of the full HTTP response body")
    from_cache: bool = False
    from_fixture: bool = False
    etag: str | None = None
    last_modified: str | None = None


class RawRecord(BaseModel):
    """One item as delivered by a source (an RSS entry, a filing, a trial diff, ...)."""

    model_config = ConfigDict(extra="forbid")

    source_id: str
    record_id: str = Field(description="Stable id of the item within the source")
    record_hash: str = Field(description="SHA-256 of the canonicalized item payload")
    kind: str = Field(description="Adapter-defined payload kind, e.g. 'rss_item'")
    payload: dict[str, Any]
    provenance: Provenance
    market: str
    synthetic: bool = Field(
        default=False, description="True only for labeled synthetic demo/test data"
    )

    @property
    def uid(self) -> str:
        return stable_hash(self.source_id, self.record_id)


class EntityMention(BaseModel):
    """A market entity linked to an event."""

    model_config = ConfigDict(extra="forbid")

    entity_id: str
    entity_type: Literal["drug", "company"]
    name: str
    matched: list[str] = Field(default_factory=list, description="Surface forms matched")
    in_title: bool = False
    count: int = 1
    via: Literal["text", "structured", "inferred_sponsor"] = "text"


class EntityPolarity(BaseModel):
    """Polarity of the event for one entity, with the rule that produced it."""

    model_config = ConfigDict(extra="forbid")

    entity_id: str
    role: Literal["subject", "comparator", "mentioned"]
    polarity: Polarity
    basis: str


class ImportanceBreakdown(BaseModel):
    """Decomposable importance score; ``score`` is the weighted sum scaled to 0-100."""

    model_config = ConfigDict(extra="forbid")

    score: float
    components: dict[str, float] = Field(default_factory=dict)
    weights: dict[str, float] = Field(default_factory=dict)


class Classification(BaseModel):
    """Event-type decision and how it was reached."""

    model_config = ConfigDict(extra="forbid")

    event_type: EventType = EventType.OTHER
    confidence: float = 0.0
    method: Literal["structured", "rules", "model", "llm", "none"] = "none"
    rule_votes: dict[str, str] = Field(
        default_factory=dict, description="labeling function name -> voted event type"
    )
    model_probs: dict[str, float] = Field(default_factory=dict)


class Event(BaseModel):
    """The single normalized event schema."""

    model_config = ConfigDict(extra="forbid")

    event_id: str
    market: str
    source_id: str
    source_tier: SourceTier
    title: str
    summary: str = ""
    url: str
    publisher: str | None = Field(default=None, description="Outlet name if known")
    published_at: datetime | None = Field(
        default=None, description="Publication timestamp as stated by the source (UTC)"
    )
    event_date: date = Field(description="Calendar date used for all time-based analytics")
    fetched_at: datetime
    raw_uid: str = Field(description="uid of the RawRecord this event was derived from")
    structured_type: EventType | None = Field(
        default=None,
        description="Event type implied by the source's structure (e.g. an enforcement record is a recall)",
    )
    structured_entities: list[str] = Field(
        default_factory=list, description="Entity ids asserted by structured source fields"
    )
    extra: dict[str, Any] = Field(default_factory=dict)
    synthetic: bool = False

    # Enrichment (filled by later stages)
    entities: list[EntityMention] = Field(default_factory=list)
    classification: Classification = Field(default_factory=Classification)
    polarity: list[EntityPolarity] = Field(default_factory=list)
    cluster_id: str | None = None
    is_canonical: bool = True
    cluster_size: int = 1
    importance: ImportanceBreakdown | None = None

    @field_validator("title", "summary", mode="before")
    @classmethod
    def _strip(cls, v: Any) -> Any:
        return v.strip() if isinstance(v, str) else v

    @property
    def text(self) -> str:
        return f"{self.title}. {self.summary}".strip()

    @property
    def entity_ids(self) -> set[str]:
        return {m.entity_id for m in self.entities}

    @property
    def company_ids(self) -> set[str]:
        return {m.entity_id for m in self.entities if m.entity_type == "company"}

    @property
    def drug_ids(self) -> set[str]:
        return {m.entity_id for m in self.entities if m.entity_type == "drug"}


class SourceHealth(BaseModel):
    """Per-source fetch outcome for one ingest run (feeds the source-health page)."""

    model_config = ConfigDict(extra="forbid")

    source_id: str
    run_at: datetime
    ok: bool
    requests: int = 0
    records_seen: int = 0
    records_new: int = 0
    error: str | None = None
    skipped_reason: str | None = None
    last_success_at: datetime | None = None
    consecutive_failures: int = 0
    # Back-off after repeated refusals (HTTP 401/403/451, robots.txt): the source is not
    # asked again before this time. ``contact_configured`` records whether the run sent an
    # operator contact, so that configuring one triggers an immediate retry.
    backoff_until: datetime | None = None
    contact_configured: bool | None = None
