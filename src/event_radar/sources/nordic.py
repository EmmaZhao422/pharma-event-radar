"""Nasdaq Nordic company-announcement API (issuer disclosures for Copenhagen-listed firms).

Used for companies with ``nasdaq_nordic_name`` in the market config (Novo Nordisk,
Zealand Pharma). The endpoint is the JSON service behind Nasdaq's public
company-news pages; it is undocumented, so treat it as best effort. Headlines are
exchange-timestamped (CET) and carry the disclosure category, e.g. "Inside
information", which is a ready-made materiality flag.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from ..schema import Event, RawRecord
from ..taxonomy import EventType, SourceTier
from ..textutil import market_date
from .base import FetchContext, NormalizeContext, SourceAdapter

CET = ZoneInfo("Europe/Copenhagen")
# Routine corporate housekeeping that is not a market event.
SKIP_CATEGORIES = frozenset({
    "Changes in company's own shares", "Managers' Transactions", "Total number of voting rights and capital",
    "Major shareholder announcements", "Notice to general meeting", "Decisions of general meeting",
    "Articles of association",
})
FINANCIAL_CATEGORIES = frozenset({
    "Interim report (Q1 and Q3)", "Half Year financial report", "Annual Financial Report", "Year-end report",
})


class NasdaqNordic(SourceAdapter):
    id = "nasdaq_nordic"
    name = "Nasdaq Nordic company announcements"
    tier = SourceTier.COMPANY_PR
    homepage = "https://www.nasdaq.com/european-market-activity/news/company-news"
    docs_url = "https://api.news.eu.nasdaq.com/news/query.action"
    license_note = ("Issuer disclosures; copyright of the issuers. Undocumented endpoint, terms not reviewed. "
                    "Only headline, category, timestamp and link are stored.")
    status = "live-tested"
    min_interval = 1.5
    backfill_note = "Date-range queries, 200 items per page."
    PAGE = 200

    def fetch(self, ctx: FetchContext) -> Iterator[RawRecord]:
        for company in ctx.market.companies:
            if not company.nasdaq_nordic_name:
                continue
            for page in range(15):
                params = {
                    "type": "json", "showAttachments": "false", "showCnsSpecific": "true", "showCompany": "true",
                    "countResults": "true", "freeText": "", "market": "", "cnscategory": "",
                    "globalGroup": "exchangeNotice", "globalName": "NordicMainMarkets", "displayLanguage": "en",
                    "language": "en", "timeZone": "CET", "dateMask": "yyyy-MM-dd HH:mm:ss",
                    "start": str(page * self.PAGE), "dir": "DESC", "company": company.nasdaq_nordic_name,
                    "fromDate": ctx.since.isoformat(), "toDate": ctx.now.date().isoformat(), "limit": str(self.PAGE),
                }
                resp = self.get(ctx, "https://api.news.eu.nasdaq.com/news/query.action?" + urlencode(params))
                if self.offline_miss(resp):
                    break
                if not resp.ok:
                    raise RuntimeError(f"{self.id}: HTTP {resp.status}")
                items = ((resp.json().get("results") or {}).get("item")) or []
                for it in items:
                    payload = {k: it.get(k) for k in ("disclosureId", "headline", "cnsCategory", "company", "market",
                                                      "messageUrl", "published", "releaseTime", "language")}
                    payload["company_id"] = company.id
                    yield self.record(ctx, resp, str(it.get("disclosureId")), "nordic_announcement", payload)
                if len(items) < self.PAGE:
                    break

    def to_events(self, rec: RawRecord, ctx: NormalizeContext) -> list[Event]:
        p = rec.payload
        category = p.get("cnsCategory") or ""
        headline = (p.get("headline") or "").strip()
        if not headline or category in SKIP_CATEGORIES or (p.get("language") or "en") != "en":
            return []
        try:
            published = datetime.strptime(p.get("releaseTime") or p.get("published") or "", "%Y-%m-%d %H:%M:%S")
            published = published.replace(tzinfo=CET)
        except ValueError:
            return []
        material = category == "Inside information"
        financial = category in FINANCIAL_CATEGORIES
        company = next((c for c in ctx.market.companies if c.id == p.get("company_id")), None)
        if not (material or financial or ctx.linker.is_relevant(headline)):
            return []
        name = company.name if company else (p.get("company") or "")
        title = headline if name.split()[0].lower() in headline.lower() else f"{name}: {headline}"
        return [self.event(
            rec, title=title, summary=f"Exchange disclosure category: {category or 'n/a'}.",
            url=p.get("messageUrl") or "", event_date=market_date(published), published_at=published,
            publisher=f"{name} (company announcement)",
            structured_type=EventType.FINANCIAL_GUIDANCE if financial else None,
            structured_entities=[p["company_id"]] if company else [],
            extra={"cns_category": category, "inside_information": material, "is_earnings": financial},
        )]
