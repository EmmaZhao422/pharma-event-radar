"""News aggregators: Google News RSS and the GDELT DOC API. Both are off by default.

* **Google News RSS** — ``news.google.com/robots.txt`` disallows ``/rss/`` for generic
  user agents, and the feed's own copyright line restricts it to personal feed-reader
  use. The client honours robots.txt, so the adapter reports ``blocked`` if enabled.
  The parser is tested against a real feed captured by a GitHub Actions probe.
* **GDELT DOC 2.0** — documented public API (one request per 5 seconds). On
  2026-12-12 it answered HTTP 429 to GitHub-hosted runners and to the build sandbox,
  so it is opt-in (``sources: {gdelt: {enabled: true}}``) and written from the
  documentation without a real article fixture.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import UTC, datetime
from urllib.parse import quote, quote_plus, urlsplit

from ..schema import Event, RawRecord
from ..taxonomy import SourceTier
from ..textutil import looks_english, market_date
from .base import FetchContext, NormalizeContext, SourceAdapter
from .rss import RssAdapter

TRADE_PRESS = frozenset(s.casefold() for s in [
    "Reuters", "Bloomberg", "Bloomberg.com", "STAT", "STAT News", "Fierce Pharma", "Fierce Biotech",
    "Endpoints News", "BioPharma Dive", "BioSpace", "The Wall Street Journal", "WSJ", "Financial Times",
    "CNBC", "The New York Times", "Associated Press", "AP News", "Barron's", "MarketWatch", "Pharmaceutical Technology",
    "PharmaTimes", "FirstWord Pharma", "Pharmaphorum", "MedCity News", "Axios", "Forbes", "Yahoo Finance",
    "The American Journal of Managed Care", "AJMC", "Medscape", "MedPage Today", "Healthline", "Drugs.com",
])
WIRES = frozenset(s.casefold() for s in [
    "PR Newswire", "GlobeNewswire", "Business Wire", "Eli Lilly", "Lilly Investors", "Novo Nordisk",
    "Amgen", "Pfizer", "Viking Therapeutics", "Structure Therapeutics", "Roche", "AstraZeneca",
])
_SUFFIX = re.compile(r"\s+-\s+([^-]{2,60})$")


def publisher_tier(name: str | None) -> SourceTier:
    """Tier of an aggregated item from its publisher name."""
    key = (name or "").casefold().strip()
    if key in WIRES:
        return SourceTier.COMPANY_PR
    if key in TRADE_PRESS:
        return SourceTier.TRADE_PRESS
    return SourceTier.AGGREGATOR


class GoogleNews(RssAdapter):
    id = "google_news"
    name = "Google News RSS search"
    tier = SourceTier.AGGREGATOR
    homepage = "https://news.google.com/"
    docs_url = "https://news.google.com/robots.txt"
    license_note = ("Google's feed copyright line restricts the feed to personal, non-commercial feed-reader "
                    "use. Only headline, publisher, link and timestamp are stored.")
    status = "blocked"
    status_note = ("robots.txt disallows /rss/ for generic user agents; the client honours it, so nothing is "
                   "fetched. Parser tested against a real feed captured on 2026-12-12 (fixture-tested).")
    enabled_by_default = False
    min_interval = 2.0

    def urls(self, ctx: FetchContext) -> list[str]:
        return [f"https://news.google.com/rss/search?q={quote_plus(q + ' when:7d')}&hl=en-US&gl=US&ceid=US:en"
                for q in ctx.market.news_queries]

    def clean_title(self, payload: dict) -> str:
        title: str = payload["title"]
        src = payload.get("source_name")
        if src and title.endswith(f" - {src}"):
            return title[: -len(src) - 3].strip()
        return _SUFFIX.sub("", title).strip() if not src else title

    def item_tier(self, payload: dict) -> SourceTier:
        return publisher_tier(payload.get("source_name"))


class Gdelt(SourceAdapter):
    id = "gdelt"
    name = "GDELT DOC 2.0 API (article list)"
    tier = SourceTier.AGGREGATOR
    homepage = "https://www.gdeltproject.org/"
    docs_url = "https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/"
    license_note = "GDELT metadata are open for any use with attribution; article text is not stored."
    status = "untested-live"
    status_note = ("HTTP 429 ('limit requests to one every 5 seconds') from both GitHub-hosted runners and the "
                   "build sandbox on 2026-12-12 (shared IP ranges). Written from the API documentation; no real "
                   "article payload was available to test against.")
    enabled_by_default = False
    min_interval = 6.0

    def fetch(self, ctx: FetchContext) -> Iterator[RawRecord]:
        brands = [b for d in ctx.market.drugs for b in d.brands][:8]
        if not brands:
            return
        query = "(" + " OR ".join(f'"{b}"' for b in brands) + ") sourcelang:english"
        url = (f"https://api.gdeltproject.org/api/v2/doc/doc?query={quote(query)}"
               "&mode=artlist&maxrecords=75&format=json&timespan=3d&sort=datedesc")
        resp = self.get(ctx, url)
        if not resp.ok:
            raise RuntimeError(f"{self.id}: HTTP {resp.status}: {resp.text[:120]}")
        try:
            articles = resp.json().get("articles") or []
        except ValueError as exc:
            raise RuntimeError(f"{self.id}: non-JSON answer: {resp.text[:120]}") from exc
        for a in articles:
            if a.get("url") and a.get("title"):
                yield self.record(ctx, resp, a["url"], "gdelt_article", {
                    k: a.get(k) for k in ("url", "title", "seendate", "domain", "language", "sourcecountry")})

    def to_events(self, rec: RawRecord, ctx: NormalizeContext) -> list[Event]:
        p = rec.payload
        title = (p.get("title") or "").strip()
        if not title or not looks_english(title) or not ctx.linker.is_relevant(title):
            return []
        try:
            seen = datetime.strptime(p.get("seendate") or "", "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        except ValueError:
            seen = rec.provenance.fetched_at
        domain = p.get("domain") or urlsplit(p["url"]).netloc
        return [self.event(rec, title=title, url=p["url"], event_date=market_date(seen), published_at=seen,
                           publisher=domain, tier=SourceTier.AGGREGATOR, extra={"seen_by": "gdelt"})]
