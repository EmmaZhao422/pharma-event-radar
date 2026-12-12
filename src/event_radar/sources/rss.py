"""RSS 2.0 / Atom parsing (stdlib only) and feed-based adapters.

Feeds are published for automated polling; each adapter still goes through the polite
client (rate limit, conditional GET, robots check). Items are kept only if they are
relevant to the market (an entity or market keyword appears in title/description).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import ClassVar

from ..schema import Event, RawRecord
from ..taxonomy import SourceTier
from ..textutil import html_to_text, looks_english, market_date, truncate
from .base import FetchContext, NormalizeContext, SourceAdapter, to_utc

_ATOM = "{http://www.w3.org/2005/Atom}"
_DC = "{http://purl.org/dc/elements/1.1/}"


@dataclass
class FeedItem:
    title: str
    link: str
    guid: str
    description: str = ""
    published: datetime | None = None
    source_name: str | None = None
    source_url: str | None = None
    categories: list[str] = field(default_factory=list)


def _text(el: ET.Element | None) -> str:
    return (el.text or "").strip() if el is not None else ""


def parse_date(value: str) -> datetime | None:
    """RFC 822 (RSS) or ISO 8601 (Atom) timestamp to aware UTC datetime."""
    value = value.strip()
    if not value:
        return None
    try:
        return to_utc(parsedate_to_datetime(value))
    except (TypeError, ValueError):
        pass
    try:
        return to_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        return None


def parse_feed(content: bytes) -> list[FeedItem]:
    """Parse an RSS 2.0 or Atom document. Raises ``ValueError`` on non-XML input."""
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise ValueError(f"not a parseable feed: {exc}") from exc
    items: list[FeedItem] = []
    if root.tag == f"{_ATOM}feed":
        for e in root.findall(f"{_ATOM}entry"):
            link = ""
            for ln in e.findall(f"{_ATOM}link"):
                if ln.get("rel", "alternate") == "alternate":
                    link = ln.get("href", "")
                    break
            items.append(FeedItem(
                title=html_to_text(_text(e.find(f"{_ATOM}title"))),
                link=link,
                guid=_text(e.find(f"{_ATOM}id")) or link,
                description=html_to_text(_text(e.find(f"{_ATOM}summary")) or _text(e.find(f"{_ATOM}content"))),
                published=parse_date(_text(e.find(f"{_ATOM}published")) or _text(e.find(f"{_ATOM}updated"))),
                categories=[c.get("term", "") for c in e.findall(f"{_ATOM}category")],
            ))
        return items
    for it in root.iter("item"):
        link = _text(it.find("link"))
        src = it.find("source")
        items.append(FeedItem(
            title=html_to_text(_text(it.find("title"))),
            link=link,
            guid=_text(it.find("guid")) or link,
            description=html_to_text(_text(it.find("description"))),
            published=parse_date(_text(it.find("pubDate")) or _text(it.find(f"{_DC}date"))),
            source_name=_text(src) or None if src is not None else None,
            source_url=src.get("url") if src is not None else None,
            categories=[_text(c) for c in it.findall("category") if _text(c)],
        ))
    return items


class RssAdapter(SourceAdapter):
    """Generic feed adapter; subclasses set ``feed_urls`` and ``publisher``."""

    feed_urls: ClassVar[tuple[str, ...]] = ()
    publisher: ClassVar[str | None] = None
    relevance_filter: ClassVar[bool] = True
    backfill_note: ClassVar[str] = "RSS feeds expose only the most recent items (days to weeks); no backfill."
    # Copyrighted feeds (trade press, wire services, company newsrooms) set ``copyrighted``:
    # only items relevant to the market are stored at all, and the stored excerpt is capped at
    # ``PRESS_EXCERPT_CHARS``. Public-domain regulator feeds keep the longer description.
    copyrighted: ClassVar[bool] = False
    PRESS_EXCERPT_CHARS: ClassVar[int] = 300
    PUBLIC_EXCERPT_CHARS: ClassVar[int] = 1200

    def urls(self, ctx: FetchContext) -> list[str]:
        return list(self.feed_urls)

    def fetch(self, ctx: FetchContext) -> Iterator[RawRecord]:
        for url in self.urls(ctx):
            resp = self.get(ctx, url)
            if self.offline_miss(resp):
                continue
            if not resp.ok:
                raise RuntimeError(f"{self.id}: HTTP {resp.status} for {url}")
            for item in parse_feed(resp.content):
                if not item.title or not item.link:
                    continue
                if self.copyrighted and self.relevance_filter and not ctx.linker.is_relevant(item.title, item.description):
                    continue  # an off-topic article of a copyrighted feed is not stored, not even its headline
                limit = self.PRESS_EXCERPT_CHARS if self.copyrighted else self.PUBLIC_EXCERPT_CHARS
                payload = {
                    "title": item.title,
                    "link": item.link,
                    "guid": item.guid,
                    "description": truncate(item.description, limit),
                    "published": item.published.isoformat() if item.published else None,
                    "source_name": item.source_name,
                    "source_url": item.source_url,
                    "categories": item.categories[:12],
                    "feed_url": url,
                }
                yield self.record(ctx, resp, item.guid, "rss_item", payload)

    # -- normalization hooks -------------------------------------------------

    def item_publisher(self, payload: dict) -> str | None:
        return self.publisher or payload.get("source_name")

    def item_tier(self, payload: dict) -> SourceTier:
        return self.tier

    def clean_title(self, payload: dict) -> str:
        return payload["title"]

    def to_events(self, rec: RawRecord, ctx: NormalizeContext) -> list[Event]:
        p = rec.payload
        title = self.clean_title(p)
        desc = p.get("description") or ""
        if self.copyrighted:
            desc = truncate(desc, self.PRESS_EXCERPT_CHARS)  # also applies to records stored before the cap existed
        if desc.casefold().startswith(title.casefold()[:60]):
            desc = ""  # aggregator descriptions that just repeat the headline
        if not looks_english(title):
            return []
        if self.relevance_filter and not ctx.linker.is_relevant(title, desc):
            return []
        published = datetime.fromisoformat(p["published"]) if p.get("published") else None
        when = published or rec.provenance.fetched_at
        return [self.event(
            rec, title=title, summary=desc, url=p["link"], event_date=market_date(when),
            published_at=published, publisher=self.item_publisher(p), tier=self.item_tier(p),
            extra={"categories": p.get("categories") or []},
        )]


class FdaPress(RssAdapter):
    id = "fda_press"
    name = "FDA press announcements (RSS)"
    tier = SourceTier.REGULATOR
    publisher = "FDA"
    homepage = "https://www.fda.gov/news-events/fda-newsroom/press-announcements"
    docs_url = "https://www.fda.gov/about-fda/contact-fda/subscribe-podcasts-and-news-feeds"
    license_note = "US government work (public domain)."
    feed_urls = ("https://www.fda.gov/about-fda/contact-fda/stay-informed/rss-feeds/press-releases/rss.xml",)
    status = "live-tested"


class FdaMedWatch(RssAdapter):
    id = "fda_medwatch"
    name = "FDA MedWatch safety alerts (RSS)"
    tier = SourceTier.REGULATOR
    publisher = "FDA MedWatch"
    homepage = "https://www.fda.gov/safety/medwatch-fda-safety-information-and-adverse-event-reporting-program"
    docs_url = "https://www.fda.gov/about-fda/contact-fda/subscribe-podcasts-and-news-feeds"
    license_note = "US government work (public domain)."
    feed_urls = ("https://www.fda.gov/about-fda/contact-fda/stay-informed/rss-feeds/medwatch/rss.xml",)
    status = "live-tested"


class FdaRecalls(RssAdapter):
    id = "fda_recalls"
    name = "FDA recalls, market withdrawals & safety alerts (RSS)"
    tier = SourceTier.REGULATOR
    publisher = "FDA"
    homepage = "https://www.fda.gov/safety/recalls-market-withdrawals-safety-alerts"
    docs_url = "https://www.fda.gov/about-fda/contact-fda/subscribe-podcasts-and-news-feeds"
    license_note = "US government work (public domain)."
    feed_urls = ("https://www.fda.gov/about-fda/contact-fda/stay-informed/rss-feeds/recalls/rss.xml",)
    status = "live-tested"


class EmaNews(RssAdapter):
    id = "ema_news"
    name = "EMA news and press releases (RSS)"
    tier = SourceTier.REGULATOR
    publisher = "EMA"
    homepage = "https://www.ema.europa.eu/en/news"
    docs_url = "https://www.ema.europa.eu/en/about-us/about-website/rss-feeds"
    license_note = "© EMA; reuse permitted with acknowledgement of the source."
    feed_urls = ("https://www.ema.europa.eu/en/news.xml",)
    status = "live-tested"


class StatNews(RssAdapter):
    id = "statnews"
    name = "STAT News (RSS)"
    copyrighted = True
    tier = SourceTier.TRADE_PRESS
    publisher = "STAT"
    homepage = "https://www.statnews.com/"
    docs_url = "https://www.statnews.com/feed/"
    license_note = "© STAT. Headline, link and short excerpt only; no article text is stored."
    feed_urls = ("https://www.statnews.com/feed/",)
    status = "live-tested"


class BioPharmaDive(RssAdapter):
    id = "biopharmadive"
    name = "BioPharma Dive (RSS)"
    copyrighted = True
    tier = SourceTier.TRADE_PRESS
    publisher = "BioPharma Dive"
    homepage = "https://www.biopharmadive.com/"
    docs_url = "https://www.biopharmadive.com/feeds/news/"
    license_note = "© Industry Dive. Headline, link and short excerpt only."
    feed_urls = ("https://www.biopharmadive.com/feeds/news/",)
    status = "live-tested"


class DrugsComApprovals(RssAdapter):
    id = "drugscom_approvals"
    name = "Drugs.com new drug approvals (RSS)"
    copyrighted = True
    tier = SourceTier.TRADE_PRESS
    publisher = "Drugs.com"
    homepage = "https://www.drugs.com/newdrugs.html"
    docs_url = "https://www.drugs.com/rss.html"
    license_note = "© Drugs.com. Headline, link and short excerpt only."
    feed_urls = ("https://www.drugs.com/feeds/new_drug_approvals.xml",)
    status = "live-tested"


class PrNewswirePharma(RssAdapter):
    id = "prnewswire_pharma"
    name = "PR Newswire pharmaceuticals releases (RSS)"
    copyrighted = True
    tier = SourceTier.COMPANY_PR
    publisher = "PR Newswire"
    homepage = "https://www.prnewswire.com/news-releases/health-latest-news/pharmaceuticals-list/"
    docs_url = "https://www.prnewswire.com/rss/"
    license_note = "Press releases © their issuers. Headline, link and short excerpt only."
    feed_urls = ("https://www.prnewswire.com/rss/health-latest-news/pharmaceuticals-list.rss",)
    status = "live-tested"


class CompanyIrFeeds(RssAdapter):
    """Investor-relations feeds listed under ``companies[].ir_feeds`` in the market config."""

    id = "company_ir"
    name = "Company investor-relations feeds (from market config)"
    copyrighted = True
    tier = SourceTier.COMPANY_PR
    homepage = ""
    license_note = "Press releases © their issuers. Headline, link and short excerpt only."
    status = "untested-live"
    status_note = ("No working first-party IR feed was found for the obesity market on 2026-12-12: "
                   "investor.lilly.com and GlobeNewswire (Novo Nordisk) answer 403 Access Denied to "
                   "non-browser clients. The adapter is generic RSS and is exercised by the parser tests; "
                   "it stays idle until a feed URL is added to a market config.")
    relevance_filter = False

    def urls(self, ctx: FetchContext) -> list[str]:
        return [u for c in ctx.market.companies for u in c.ir_feeds]

    def to_events(self, rec: RawRecord, ctx: NormalizeContext) -> list[Event]:
        events = super().to_events(rec, ctx)
        feed = rec.payload.get("feed_url")
        for c in ctx.market.companies:
            if feed in c.ir_feeds:
                for ev in events:
                    ev.publisher = c.name
                    ev.structured_entities = [c.id]
        return events
