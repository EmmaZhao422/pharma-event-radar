"""SEC EDGAR adapters.

* :class:`SecSubmissions` — per-company filing index from ``data.sec.gov`` (official,
  documented JSON API), 8-K and 6-K only, plus the text of the filing's primary
  document so that the event has a meaningful summary.
* :class:`SecFullTextSearch` — EDGAR full-text search for the market's drug names in
  8-K/6-K filings of *any* registrant (finds small competitors that are not in the
  market config).

SEC fair-access policy: identify yourself in the User-Agent (``RADAR_CONTACT``) and
stay under 10 requests per second; this client uses at most ~3 per second.
https://www.sec.gov/os/accessing-edgar-data
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import datetime
from typing import Any
from urllib.parse import quote

from ..schema import Event, RawRecord
from ..taxonomy import EventType, SourceTier
from ..textutil import first_sentence, html_to_text, market_date, truncate
from .base import FetchContext, NormalizeContext, SourceAdapter, parse_yyyymmdd, to_utc

# 8-K item numbers -> human label and (where the item itself decides it) event type
ITEMS_8K: dict[str, tuple[str, EventType | None]] = {
    "1.01": ("Entry into a Material Definitive Agreement", EventType.DEAL_LICENSING_MNA),
    "1.02": ("Termination of a Material Definitive Agreement", EventType.DEAL_LICENSING_MNA),
    "2.01": ("Completion of Acquisition or Disposition of Assets", EventType.DEAL_LICENSING_MNA),
    "2.02": ("Results of Operations and Financial Condition", EventType.FINANCIAL_GUIDANCE),
    "2.03": ("Creation of a Direct Financial Obligation", None),
    "2.05": ("Costs Associated with Exit or Disposal Activities", EventType.FINANCIAL_GUIDANCE),
    "2.06": ("Material Impairments", EventType.FINANCIAL_GUIDANCE),
    "3.02": ("Unregistered Sales of Equity Securities", None),
    "5.02": ("Departure/Election of Directors or Officers", EventType.OTHER),
    "5.03": ("Amendments to Articles or Bylaws", EventType.OTHER),
    "5.07": ("Submission of Matters to a Vote of Security Holders", EventType.OTHER),
    "7.01": ("Regulation FD Disclosure", None),
    "8.01": ("Other Events", None),
    "9.01": ("Financial Statements and Exhibits", None),
}
_ITEM_RX = re.compile(r"Item\s+\d\.\d\d\.?", re.IGNORECASE)
_COVER_END = re.compile(
    r"Form\s+40-F\s*(?:[☐☒Xx_\[\]\s]{0,12})|101\(b\)\(7\)\s*:?\s*[☐☒_\s]{0,6}|Rule 12g3-2\(b\)[^.]{0,80}\.?"
    r"|82-\s*_+|\(Address of principal executive offices?\)", re.IGNORECASE)
_BOILER = re.compile(
    r"^(exhibit|ex-99|form 8-k|form 6-k|united states|securities and exchange|washington|for immediate release|"
    r"news release|press release|contacts?:|media|investors?|refer to:|date:|page \d)", re.IGNORECASE)


def item_types(items: str) -> tuple[list[str], EventType | None]:
    """Labels for an 8-K ``items`` string and the event type the items imply, if any."""
    codes = [c.strip() for c in (items or "").split(",") if c.strip()]
    labels = [ITEMS_8K.get(c, (f"Item {c}", None))[0] for c in codes]
    implied = [ITEMS_8K[c][1] for c in codes if c in ITEMS_8K and ITEMS_8K[c][1] is not None]
    etype = None
    if EventType.FINANCIAL_GUIDANCE in implied:
        etype = EventType.FINANCIAL_GUIDANCE
    elif EventType.DEAL_LICENSING_MNA in implied:
        etype = EventType.DEAL_LICENSING_MNA
    elif implied and all(t == EventType.OTHER for t in implied) and not ({"7.01", "8.01"} & set(codes)):
        etype = EventType.OTHER
    return labels, etype


def filing_excerpt(html_doc: str, max_len: int = 1200) -> str:
    """Body text of an 8-K/6-K primary document, starting at the first 'Item x.xx'."""
    text = html_to_text(html_doc)
    m = _ITEM_RX.search(text)
    if m:
        text = text[m.start():]
    else:
        # Form 6-K has no item numbers: drop the cover page, which ends with the
        # Form 20-F / 40-F check boxes (and optional Rule 101(b) paragraphs).
        cover_end = 0
        for cm in _COVER_END.finditer(text[:6000]):
            cover_end = cm.end()
        text = text[cover_end:].lstrip(" .:;-_xX☒☐[]")
    cut = re.search(r"\bSIGNATURES?\b", text)
    if cut and cut.start() > 200:
        text = text[: cut.start()]
    return truncate(text, max_len)


def exhibit_headline(html_doc: str) -> tuple[str, str]:
    """Headline and lead text of a press-release exhibit (heuristic)."""
    lines = html_to_text(html_doc, keep_lines=True).split("\n")
    body = [ln for ln in lines if len(ln) > 3]
    headline = ""
    for ln in body[:40]:
        if 30 <= len(ln) <= 300 and len(ln.split()) >= 5 and not _BOILER.match(ln):
            headline = ln
            break
    return headline, truncate(" ".join(body[:60]), 1200)


def archive_url(cik: str, accession: str, filename: str) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{filename}"


class SecSubmissions(SourceAdapter):
    id = "sec_edgar"
    name = "SEC EDGAR company filings (8-K / 6-K)"
    tier = SourceTier.COMPANY_FILING
    homepage = "https://www.sec.gov/edgar"
    docs_url = "https://www.sec.gov/search-filings/edgar-application-programming-interfaces"
    license_note = "Public filings; SEC data are free to reuse. Respect the fair-access policy."
    status = "live-tested"
    min_interval = 0.35
    backfill_note = "The 'recent' index holds about 1,000 filings per company (years of 8-Ks for most issuers)."
    FORMS = frozenset({"8-K", "8-K/A", "6-K"})
    MAX_DOCS_PER_COMPANY = 400

    def fetch(self, ctx: FetchContext) -> Iterator[RawRecord]:
        seen: dict[str, str] = ctx.store.load_state(f"seen/{self.id}.json", {})
        for company in ctx.market.companies:
            if not company.sec_cik:
                continue
            cik = company.sec_cik.zfill(10)
            resp = self.get(ctx, f"https://data.sec.gov/submissions/CIK{cik}.json")
            if self.offline_miss(resp):
                continue
            if not resp.ok:
                raise RuntimeError(f"{self.id}: HTTP {resp.status} for CIK {cik}")
            recent = (resp.json().get("filings") or {}).get("recent") or {}
            n_docs = 0
            forms = recent.get("form", [])

            def col(name: str, i: int, _recent: dict[str, Any] = recent) -> str:
                values = _recent.get(name) or []
                return str(values[i]) if i < len(values) else ""

            for i, form in enumerate(forms):
                if form not in self.FORMS:
                    continue
                if form == "6-K" and company.nasdaq_nordic_name:
                    continue  # the exchange announcement feed carries the same news with real headlines
                filed = parse_yyyymmdd(col("filingDate", i))
                if filed is None or filed < ctx.since:
                    continue
                acc = col("accessionNumber", i)
                if acc in seen or n_docs >= self.MAX_DOCS_PER_COMPANY:
                    continue  # already stored: no need to download the document again
                doc = col("primaryDocument", i)
                doc_url = archive_url(cik, acc, doc) if doc else ""
                excerpt = ""
                if doc_url and doc.lower().endswith((".htm", ".html", ".txt")):
                    d = self.get(ctx, doc_url)
                    n_docs += 1
                    if d.ok:
                        excerpt = filing_excerpt(d.text)
                payload = {
                    "cik": cik, "company_id": company.id, "company_name": company.name, "form": form,
                    "accession": acc, "items": col("items", i), "filing_date": col("filingDate", i),
                    "report_date": col("reportDate", i), "accepted": col("acceptanceDateTime", i),
                    "primary_document": doc, "doc_url": doc_url, "excerpt": excerpt,
                }
                yield self.record(ctx, resp, acc, "edgar_filing", payload)

    def to_events(self, rec: RawRecord, ctx: NormalizeContext) -> list[Event]:
        p = rec.payload
        company = next((c for c in ctx.market.companies if c.id == p["company_id"]), None)
        excerpt = p.get("excerpt") or ""
        labels, etype = item_types(p.get("items") or "")
        relevant = ctx.linker.is_relevant("", excerpt)
        pure = bool(company and company.pure_play)
        # earnings of the market's incumbents always matter (and are needed as confound flags)
        core_earnings = bool(company and company.role == "incumbent" and etype == EventType.FINANCIAL_GUIDANCE)
        if not (relevant or pure or core_earnings):
            return []  # diversified company, filing does not mention this market
        if not relevant and etype is None and not excerpt:
            return []
        filed = parse_yyyymmdd(p["filing_date"])
        if filed is None:
            return []
        accepted = None
        if p.get("accepted"):
            try:
                accepted = to_utc(datetime.fromisoformat(p["accepted"].replace("Z", "+00:00")))
            except ValueError:
                accepted = None
        body = _ITEM_RX.sub("", excerpt, count=1).strip(" .")
        for lab in labels:
            body = re.sub(re.escape(lab) + r"\.?", "", body, count=1, flags=re.IGNORECASE).strip(" .")
        lead = first_sentence(body, 170) if body else ", ".join(labels) or p["form"]
        items = f" (Item {p['items']})" if p.get("items") else ""
        return [self.event(
            rec, title=f"{p['company_name']} {p['form']}{items}: {lead}", summary=truncate(body, 700),
            url=p.get("doc_url") or "https://www.sec.gov/edgar",
            event_date=market_date(accepted) if accepted else filed, published_at=accepted,
            publisher=f"{p['company_name']} (SEC filing)", structured_type=etype,
            structured_entities=[p["company_id"]],
            extra={"form": p["form"], "items": p.get("items"), "item_labels": labels, "accession": p["accession"],
                   "is_earnings": "2.02" in (p.get("items") or ""),
                   **({} if relevant else {"materiality": 0.5})},
        )]


class SecFullTextSearch(SourceAdapter):
    id = "sec_fts"
    name = "SEC EDGAR full-text search (8-K / 6-K mentioning market drugs)"
    tier = SourceTier.COMPANY_FILING
    homepage = "https://www.sec.gov/edgar/search/"
    docs_url = "https://www.sec.gov/edgar/search/"
    license_note = "Public filings; SEC data are free to reuse."
    status = "live-tested"
    status_note = ("The JSON endpoint behind the full-text search page is not formally documented by the SEC and "
                   "may change without notice. efts.sec.gov serves no robots.txt (HTTP 403), which RFC 9309 "
                   "treats as 'no restrictions'. Full-text search covers filings since 2001.")
    min_interval = 0.5
    MAX_EXHIBITS = 150
    PAGE = 100

    def query_terms(self, ctx: FetchContext) -> list[str]:
        terms: list[str] = []
        for d in ctx.market.drugs:
            terms += [*([d.inn] if d.inn else []), *d.brands, *d.aliases[:1]]
        return [t for t in dict.fromkeys(terms) if t and " " not in t and "/" not in t][:24]

    def fetch(self, ctx: FetchContext) -> Iterator[RawRecord]:
        seen: dict[str, str] = ctx.store.load_state(f"seen/{self.id}.json", {})
        own = {c.sec_cik.zfill(10) for c in ctx.market.companies if c.sec_cik}
        terms = self.query_terms(ctx)
        if not terms:
            return
        q = quote(" OR ".join(f'"{t}"' for t in terms))
        base = (f"https://efts.sec.gov/LATEST/search-index?q={q}&forms=8-K,6-K&dateRange=custom"
                f"&startdt={ctx.since.isoformat()}&enddt={ctx.now.date().isoformat()}")
        filings: dict[str, dict[str, Any]] = {}
        first_resp = None
        for page in range(30):
            resp = self.get(ctx, f"{base}&from={page * self.PAGE}")
            if not resp.ok:
                raise RuntimeError(f"{self.id}: HTTP {resp.status}")
            first_resp = first_resp or resp
            hits = ((resp.json().get("hits") or {}).get("hits")) or []
            for h in hits:
                src = h.get("_source") or {}
                adsh = src.get("adsh")
                if not adsh:
                    continue
                f = filings.setdefault(adsh, {
                    "accession": adsh, "ciks": src.get("ciks") or [], "display_names": src.get("display_names") or [],
                    "form": src.get("form"), "items": ",".join(src.get("items") or []),
                    "file_date": src.get("file_date"), "sics": src.get("sics") or [], "files": [],
                })
                fname = (h.get("_id") or "").split(":", 1)[-1]
                f["files"].append({"name": fname, "type": src.get("file_type"), "score": h.get("_score")})
            if len(hits) < self.PAGE:
                break
        n_docs = 0
        for adsh, f in filings.items():
            if adsh in seen or (set(f["ciks"]) & own):
                continue  # stored already, or covered in more detail by sec_edgar
            headline, lead = "", ""
            best = next((x for x in f["files"] if (x["type"] or "").upper().startswith("EX-99")), None) or (
                f["files"][0] if f["files"] else None)
            if best and f["ciks"] and n_docs < self.MAX_EXHIBITS and best["name"].lower().endswith((".htm", ".html")):
                d = self.get(ctx, archive_url(f["ciks"][0], adsh, best["name"]))
                n_docs += 1
                if d.ok:
                    headline, lead = exhibit_headline(d.text)
                f["doc_url"] = d.url
            f["headline"], f["lead"] = headline, lead
            assert first_resp is not None
            yield self.record(ctx, first_resp, adsh, "edgar_fts_filing", f)

    def to_events(self, rec: RawRecord, ctx: NormalizeContext) -> list[Event]:
        p = rec.payload
        filed = parse_yyyymmdd(p.get("file_date"))
        if filed is None:
            return []
        name = re.sub(r"\s*\(CIK \d+\)\s*$", "", (p.get("display_names") or ["Unknown registrant"])[0]).strip()
        name = re.sub(r"\s{2,}", " ", name)
        labels, etype = item_types(p.get("items") or "")
        headline = p.get("headline") or ", ".join(labels) or f"{p.get('form')} filing"
        lead = p.get("lead") or ""
        if not ctx.linker.is_relevant(headline, lead):
            return []
        cik = (p.get("ciks") or ["0"])[0]
        url = p.get("doc_url") or f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type=8-K"
        return [self.event(
            rec, title=f"{name} {p.get('form')}: {truncate(headline, 180)}", summary=truncate(lead, 700), url=url,
            event_date=filed, publisher=f"{name} (SEC filing)", structured_type=etype,
            extra={"form": p.get("form"), "items": p.get("items"), "accession": p.get("accession"),
                   "is_earnings": "2.02" in (p.get("items") or "")},
        )]
