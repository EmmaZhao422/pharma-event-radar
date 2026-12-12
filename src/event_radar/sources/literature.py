"""Scientific literature: Europe PMC (default) and PubMed E-utilities.

* **Europe PMC** REST API — documented, no key, robots-permitted. It mirrors PubMed
  (``SRC:MED``), so PMIDs and DOIs are the same. https://europepmc.org/RestfulWebService
* **PubMed E-utilities** — NCBI's own API. ``eutils.ncbi.nlm.nih.gov/robots.txt`` says
  ``Disallow: /`` and the client always honours robots.txt, so this adapter reports
  ``blocked (robots.txt)`` at run time. It is kept (fixture-tested, disabled by
  default) because the parser is real and tested; see docs/sources.md.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from datetime import date
from typing import Any
from urllib.parse import quote, urlencode

from ..schema import Event, RawRecord
from ..taxonomy import EventType, SourceTier
from .base import FetchContext, NormalizeContext, SourceAdapter, parse_yyyymmdd

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
_MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}


def parse_pubdate(value: str) -> date | None:
    """Parse PubMed dates such as ``2026 Dec 9``, ``2026 Dec``, ``2026/12/09 00:00``."""
    value = (value or "").strip()
    m = re.match(r"(\d{4})/(\d{2})/(\d{2})", value)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.match(r"(\d{4})(?:\s+([A-Za-z]{3})[a-z]*)?(?:\s+(\d{1,2}))?", value)
    if not m:
        return None
    month = _MONTHS.get((m.group(2) or "jan").lower(), 1)
    try:
        return date(int(m.group(1)), month, int(m.group(3) or 1))
    except ValueError:
        return None


def _clean_title(title: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", title or "")).strip().rstrip(".")


class EuropePmc(SourceAdapter):
    id = "europepmc"
    name = "Europe PMC REST API (PubMed-indexed literature)"
    tier = SourceTier.JOURNAL
    homepage = "https://europepmc.org/"
    docs_url = "https://europepmc.org/RestfulWebService"
    license_note = "Bibliographic metadata, free to reuse (Europe PMC); abstracts are not stored."
    status = "live-tested"
    min_interval = 1.0
    backfill_note = "Any date range (first publication date filter)."
    PAGE = 1000
    MAX_PAGES = 6

    def fetch(self, ctx: FetchContext) -> Iterator[RawRecord]:
        base_q = (ctx.market.europepmc_query or "").strip()
        if not base_q:
            return
        q = f"({base_q}) AND SRC:MED AND FIRST_PDATE:[{ctx.since.isoformat()} TO {ctx.now.date().isoformat()}]"
        cursor = "*"
        seen: set[str] = set()
        for _ in range(self.MAX_PAGES):
            url = f"{EPMC}?query={quote(q)}&format=json&resultType=lite&pageSize={self.PAGE}&cursorMark={quote(cursor)}"
            resp = self.get(ctx, url)
            if not resp.ok:
                raise RuntimeError(f"{self.id}: HTTP {resp.status}")
            data = resp.json()
            results = (data.get("resultList") or {}).get("result") or []
            for doc in results:
                pmid = doc.get("pmid") or doc.get("id")
                if not pmid or str(pmid) in seen:
                    continue
                seen.add(str(pmid))
                payload = {k: doc.get(k) for k in (
                    "id", "source", "pmid", "doi", "title", "authorString", "journalTitle", "pubYear", "pubType",
                    "isOpenAccess", "firstPublicationDate", "firstIndexDate")}
                yield self.record(ctx, resp, str(pmid), "europepmc_result", payload)
            nxt = data.get("nextCursorMark")
            if not results or not nxt or nxt == cursor:
                break
            cursor = nxt

    def to_events(self, rec: RawRecord, ctx: NormalizeContext) -> list[Event]:
        p = rec.payload
        title = _clean_title(p.get("title") or "")
        when = parse_yyyymmdd(p.get("firstPublicationDate"))
        if not title or when is None:
            return []
        authors = (p.get("authorString") or "").rstrip(".")
        first = authors.split(",")[0].strip()
        byline = f"{first} et al." if "," in authors else (first or "n/a")
        pmid = p.get("pmid") or p.get("id")
        return [self.event(
            rec, title=title, summary=f"{byline} {p.get('journalTitle') or ''}. Publication type: {p.get('pubType') or 'n/a'}.",
            url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if p.get("pmid") else f"https://europepmc.org/article/{p.get('source')}/{p.get('id')}",
            event_date=when, publisher=p.get("journalTitle"), structured_type=EventType.SCIENTIFIC_PUBLICATION,
            extra={"pmid": p.get("pmid"), "doi": p.get("doi"), "pubtype": p.get("pubType")},
        )]


def _ident() -> str:
    params = {"tool": "event-radar"}
    contact = os.environ.get("RADAR_CONTACT", "")
    if "@" in contact:
        params["email"] = contact
    if os.environ.get("NCBI_API_KEY"):
        params["api_key"] = os.environ["NCBI_API_KEY"]
    return urlencode(params)


class PubMed(SourceAdapter):
    id = "pubmed"
    name = "PubMed (NCBI E-utilities)"
    tier = SourceTier.JOURNAL
    homepage = "https://pubmed.ncbi.nlm.nih.gov/"
    docs_url = "https://www.ncbi.nlm.nih.gov/books/NBK25499/"
    license_note = "Bibliographic metadata from NLM; abstracts are not stored."
    status = "blocked"
    status_note = ("robots.txt on eutils.ncbi.nlm.nih.gov disallows all paths and the client always honours "
                   "robots.txt, so no live fetch happens; Europe PMC is used instead. The parser is tested "
                   "against real esearch/esummary responses captured on 2026-12-12 (fixture-tested).")
    enabled_by_default = False
    min_interval = 0.4
    backfill_note = "Any date range (entry date filter)."
    MAX_IDS = 2000
    BATCH = 200

    def fetch(self, ctx: FetchContext) -> Iterator[RawRecord]:
        term = (ctx.market.pubmed_query or "").strip()
        if not term:
            return
        seen: dict[str, str] = ctx.store.load_state(f"seen/{self.id}.json", {})
        ids: list[str] = []
        retstart = 0
        while len(ids) < self.MAX_IDS:
            url = (f"{EUTILS}/esearch.fcgi?db=pubmed&retmode=json&retmax=500&retstart={retstart}&sort=pub_date"
                   f"&datetype=edat&mindate={ctx.since:%Y/%m/%d}&maxdate={ctx.now:%Y/%m/%d}&term={quote(term)}&{_ident()}")
            resp = self.get(ctx, url)
            if not resp.ok:
                raise RuntimeError(f"{self.id}: esearch HTTP {resp.status}")
            res = resp.json().get("esearchresult") or {}
            batch = res.get("idlist") or []
            ids += batch
            retstart += len(batch)
            if not batch or retstart >= int(res.get("count", 0)):
                break
        todo = [i for i in ids if i not in seen]
        for k in range(0, len(todo), self.BATCH):
            chunk = todo[k : k + self.BATCH]
            resp = self.get(ctx, f"{EUTILS}/esummary.fcgi?db=pubmed&retmode=json&id={','.join(chunk)}&{_ident()}")
            if not resp.ok:
                raise RuntimeError(f"{self.id}: esummary HTTP {resp.status}")
            result: dict[str, Any] = resp.json().get("result") or {}
            for uid in result.get("uids") or []:
                doc = result.get(uid) or {}
                doi = next((a.get("value") for a in doc.get("articleids") or [] if a.get("idtype") == "doi"), None)
                payload = {
                    "pmid": uid, "title": doc.get("title") or "",
                    "journal": doc.get("fulljournalname") or doc.get("source"),
                    "source_abbrev": doc.get("source"), "pubdate": doc.get("pubdate"), "epubdate": doc.get("epubdate"),
                    "sortpubdate": doc.get("sortpubdate"), "pubtype": doc.get("pubtype") or [],
                    "authors": [a.get("name") for a in (doc.get("authors") or [])[:6]],
                    "n_authors": len(doc.get("authors") or []), "doi": doi, "lang": doc.get("lang") or [],
                }
                yield self.record(ctx, resp, uid, "pubmed_summary", payload)

    def to_events(self, rec: RawRecord, ctx: NormalizeContext) -> list[Event]:
        p = rec.payload
        title = _clean_title(p.get("title") or "")
        when = (parse_pubdate(p.get("epubdate") or "") or parse_pubdate(p.get("pubdate") or "")
                or parse_pubdate(p.get("sortpubdate") or ""))
        if not title or when is None:
            return []
        when = min(when, rec.provenance.fetched_at.date())  # print dates can lie in the future
        authors = p.get("authors") or []
        byline = (authors[0] + " et al." if p.get("n_authors", 0) > 1 else authors[0]) if authors else "n/a"
        summary = f"{byline} {p.get('journal') or ''}. Publication type: {', '.join(p.get('pubtype') or []) or 'n/a'}."
        return [self.event(
            rec, title=title, summary=summary, url=f"https://pubmed.ncbi.nlm.nih.gov/{p['pmid']}/",
            event_date=when, publisher=p.get("journal"), structured_type=EventType.SCIENTIFIC_PUBLICATION,
            extra={"pmid": p["pmid"], "doi": p.get("doi"), "pubtype": p.get("pubtype") or []},
        )]
