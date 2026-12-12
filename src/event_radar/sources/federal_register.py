"""Federal Register API v1: rules, proposed rules and notices mentioning market terms.

https://www.federalregister.gov/developers/documentation/api/v1 (no key, public domain).
"""

from __future__ import annotations

from collections.abc import Iterator
from urllib.parse import quote

from ..schema import Event, RawRecord
from ..taxonomy import SourceTier
from ..textutil import html_to_text, truncate
from .base import FetchContext, NormalizeContext, SourceAdapter, parse_yyyymmdd

FIELDS = ["document_number", "title", "type", "abstract", "publication_date", "html_url", "agencies",
          "action", "dates", "docket_ids", "excerpts"]


class FederalRegister(SourceAdapter):
    id = "federal_register"
    name = "Federal Register API"
    tier = SourceTier.REGULATOR
    homepage = "https://www.federalregister.gov/"
    docs_url = "https://www.federalregister.gov/developers/documentation/api/v1"
    license_note = "US government work (public domain)."
    status = "live-tested"
    min_interval = 0.6
    backfill_note = "Full text search back to 1994."

    def fetch(self, ctx: FetchContext) -> Iterator[RawRecord]:
        seen: set[str] = set()
        fields = "".join(f"&fields[]={f}" for f in FIELDS)
        for term in ctx.market.federal_register_terms:
            url: str | None = (
                "https://www.federalregister.gov/api/v1/documents.json"
                f"?conditions[term]={quote(term)}&conditions[publication_date][gte]={ctx.since.isoformat()}"
                f"&per_page=100&order=newest{fields}")
            for _ in range(10):
                if not url:
                    break
                resp = self.get(ctx, url)
                if self.offline_miss(resp):
                    break
                if not resp.ok:
                    raise RuntimeError(f"{self.id}: HTTP {resp.status}")
                data = resp.json()
                for doc in data.get("results") or []:
                    num = doc.get("document_number")
                    if not num or num in seen:
                        continue
                    seen.add(num)
                    payload = {k: doc.get(k) for k in FIELDS}
                    payload["agencies"] = [a.get("name") or a.get("raw_name") for a in doc.get("agencies") or []]
                    payload["matched_term"] = term
                    yield self.record(ctx, resp, num, "fr_document", payload)
                url = data.get("next_page_url")

    def to_events(self, rec: RawRecord, ctx: NormalizeContext) -> list[Event]:
        p = rec.payload
        when = parse_yyyymmdd(p.get("publication_date"))
        if when is None or not p.get("title"):
            return []
        agencies = [a for a in p.get("agencies") or [] if a]
        excerpt = html_to_text(p.get("excerpts") or "")
        summary = truncate(p.get("abstract") or "", 600)
        if excerpt:
            summary = f"{summary} Matched text: “{truncate(excerpt, 300)}”".strip()
        return [self.event(
            rec, title=f"{p.get('type', 'Document')}: {p['title']}", summary=summary, url=p.get("html_url") or "",
            event_date=when, publisher="Federal Register" + (f" ({agencies[-1]})" if agencies else ""),
            extra={"document_number": rec.record_id, "fr_type": p.get("type"), "agencies": agencies,
                   "matched_term": p.get("matched_term"), "action": p.get("action")},
        )]
