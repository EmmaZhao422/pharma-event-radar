"""openFDA adapters: Drugs@FDA, labels (SPL), enforcement (recalls), shortages, FAERS counts.

API reference: https://open.fda.gov/apis/ . Without an API key openFDA allows 240
requests per minute and 1,000 per day per IP; set ``OPENFDA_API_KEY`` to raise the
daily limit (optional, never required). openFDA answers a search with no matches
with HTTP 404 and ``{"error": {"code": "NOT_FOUND"}}``, which is treated as "empty".
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any, ClassVar
from urllib.parse import quote

from ..market import Drug, MarketConfig
from ..net import Response
from ..schema import Event, RawRecord
from ..taxonomy import EventType, SourceTier
from ..textutil import truncate
from .base import FetchContext, NormalizeContext, SourceAdapter, parse_yyyymmdd

BASE = "https://api.fda.gov/drug"
PUBLIC_DOMAIN = "openFDA data are in the public domain (CC0); see https://open.fda.gov/license/ and terms."


def _key() -> str:
    k = os.environ.get("OPENFDA_API_KEY")
    return f"&api_key={quote(k)}" if k else ""


def _q(term: str) -> str:
    """Quote a phrase for an openFDA ``search`` expression."""
    return '"' + quote(term).replace("%20", "+") + '"'


def marketed_drugs(market: MarketConfig) -> list[Drug]:
    return [d for d in market.drugs if d.inn and d.stage in ("approved", "filed")]


class OpenFdaAdapter(SourceAdapter):
    tier = SourceTier.REGULATOR
    homepage = "https://open.fda.gov/"
    license_note = PUBLIC_DOMAIN
    min_interval = 0.5
    page_size: ClassVar[int] = 100

    def fetch_json(self, ctx: FetchContext, url: str) -> tuple[Response, dict[str, Any]]:
        resp = self.get(ctx, url + _key())
        if resp.status == 404:
            return resp, {"results": [], "meta": {"results": {"total": 0}}}
        if not resp.ok:
            raise RuntimeError(f"{self.id}: HTTP {resp.status} for {url}: {resp.text[:200]}")
        return resp, resp.json()

    def paged(self, ctx: FetchContext, url: str, max_pages: int = 20) -> Iterator[tuple[Response, dict[str, Any]]]:
        skip = 0
        for _ in range(max_pages):
            resp, data = self.fetch_json(ctx, f"{url}&limit={self.page_size}&skip={skip}")
            results = data.get("results") or []
            for row in results:
                yield resp, row
            total = (data.get("meta", {}).get("results") or {}).get("total", 0)
            skip += self.page_size
            if not results or skip >= total:
                return


class DrugsFda(OpenFdaAdapter):
    """Drugs@FDA applications: one raw record per (application, submission)."""

    id = "openfda_drugsfda"
    name = "openFDA Drugs@FDA (approvals and supplements)"
    docs_url = "https://open.fda.gov/apis/drug/drugsfda/"
    status = "live-tested"
    backfill_note = "Full submission history of each application (decades)."

    def fetch(self, ctx: FetchContext) -> Iterator[RawRecord]:
        seen: set[str] = set()
        for drug in marketed_drugs(ctx.market):
            assert drug.inn
            url = f"{BASE}/drugsfda.json?search=products.active_ingredients.name:{_q(drug.inn.upper())}"
            for resp, app in self.paged(ctx, url):
                products = app.get("products") or []
                brands = sorted({p.get("brand_name", "") for p in products if p.get("brand_name")})
                ingredients = sorted({ai.get("name", "") for p in products for ai in p.get("active_ingredients", [])})
                for sub in app.get("submissions") or []:
                    rid = f"{app.get('application_number')}-{sub.get('submission_type')}-{sub.get('submission_number')}"
                    if rid in seen:
                        continue
                    seen.add(rid)
                    when = parse_yyyymmdd(sub.get("submission_status_date"))
                    if when is None or when < ctx.since:
                        continue
                    payload = {
                        "application_number": app.get("application_number"),
                        "sponsor_name": app.get("sponsor_name"),
                        "brand_names": brands,
                        "ingredients": ingredients,
                        "drug_id": drug.id,
                        "submission": {k: v for k, v in sub.items() if k != "application_docs"},
                        "docs": [{"type": d.get("type"), "url": d.get("url"), "date": d.get("date")}
                                 for d in (sub.get("application_docs") or [])][:8],
                    }
                    yield self.record(ctx, resp, rid, "drugsfda_submission", payload)

    def to_events(self, rec: RawRecord, ctx: NormalizeContext) -> list[Event]:
        p, sub = rec.payload, rec.payload["submission"]
        status = sub.get("submission_status")
        when = parse_yyyymmdd(sub.get("submission_status_date"))
        if status not in ("AP", "TA") or when is None:
            return []
        appno = p.get("application_number") or ""
        kind = "ANDA" if appno.startswith("ANDA") else ("BLA" if appno.startswith("BLA") else "NDA")
        brand = ", ".join(b.title() for b in p.get("brand_names") or []) or "product"
        ingredient = ", ".join(i.lower() for i in p.get("ingredients") or [])
        sponsor = p.get("sponsor_name") or "sponsor"
        cls = (sub.get("submission_class_code_description") or "").strip()
        tentative = " (tentative)" if status == "TA" else ""
        extra: dict[str, Any] = {"application_number": appno, "submission_class": cls,
                                 "review_priority": sub.get("review_priority")}
        if sub.get("submission_type") == "ORIG":
            if kind == "ANDA":
                title = f"FDA approves{tentative} generic {ingredient} ({appno}, {sponsor})"
                etype: EventType | None = EventType.REGULATORY_APPROVAL
                extra["generic_entry"] = True
                extra["materiality"] = 0.6
            else:
                title = f"FDA approves{tentative} {brand} ({ingredient}), original {kind} {appno}"
                etype = EventType.REGULATORY_APPROVAL
        else:
            n = sub.get("submission_number")
            low = cls.lower()
            if "efficacy" in low:
                etype = EventType.REGULATORY_APPROVAL
                title = f"FDA approves efficacy supplement S-{n} for {brand} ({ingredient}), {appno}"
            elif "label" in low:
                etype = EventType.LABEL_CHANGE
                title = f"FDA approves labeling supplement S-{n} for {brand} ({ingredient}), {appno}"
                extra["materiality"] = 0.8
            else:
                etype = EventType.OTHER
                title = f"FDA approves supplement S-{n} ({cls or 'unclassified'}) for {brand} ({ingredient}), {appno}"
        letter = next((d["url"] for d in p.get("docs", []) if d.get("type") == "Letter" and d.get("url")), None)
        digits = "".join(ch for ch in appno if ch.isdigit())
        url = letter or f"https://www.accessdata.fda.gov/scripts/cder/daf/index.cfm?event=overview.process&ApplNo={digits}"
        summary = f"Submission class: {cls or 'n/a'}. Review priority: {sub.get('review_priority') or 'n/a'}. Sponsor: {sponsor}."
        return [self.event(rec, title=title, summary=summary, url=url.replace("http://", "https://"),
                           event_date=when, publisher="FDA (Drugs@FDA)", structured_type=etype,
                           structured_entities=[p["drug_id"]] if kind != "ANDA" else [], extra=extra)]


class DrugLabel(OpenFdaAdapter):
    """Structured product labels: one raw record per (SPL set id, version)."""

    id = "openfda_label"
    name = "openFDA drug labels (SPL versions)"
    docs_url = "https://open.fda.gov/apis/drug/label/"
    status = "live-tested"
    page_size = 20
    backfill_note = ("Only the *current* version of each label is served, so history starts when ingestion "
                     "starts; older label changes come from Drugs@FDA labeling supplements.")

    def fetch(self, ctx: FetchContext) -> Iterator[RawRecord]:
        for drug in marketed_drugs(ctx.market):
            assert drug.inn
            url = f"{BASE}/label.json?search=openfda.substance_name:{_q(drug.inn.upper())}"
            for resp, lab in self.paged(ctx, url, max_pages=3):
                of = lab.get("openfda") or {}
                payload = {
                    "drug_id": drug.id,
                    "set_id": lab.get("set_id"),
                    "spl_id": lab.get("id"),
                    "version": lab.get("version"),
                    "effective_time": lab.get("effective_time"),
                    "brand_name": of.get("brand_name") or [],
                    "manufacturer_name": of.get("manufacturer_name") or [],
                    "application_number": of.get("application_number") or [],
                    "recent_major_changes": truncate(" ".join(lab.get("recent_major_changes") or []), 1500),
                    "has_boxed_warning": bool(lab.get("boxed_warning")),
                }
                yield self.record(ctx, resp, f"{lab.get('set_id')}:{lab.get('version')}", "spl_label", payload)

    def to_events(self, rec: RawRecord, ctx: NormalizeContext) -> list[Event]:
        p = rec.payload
        when = parse_yyyymmdd(p.get("effective_time"))
        maker = (p.get("manufacturer_name") or [""])[0]
        company = ctx.linker.resolve_name(maker)
        if when is None or company is None:
            return []  # repackager / relabeler copies are not market events
        brand = (p.get("brand_name") or ["label"])[0].title()
        changes = p.get("recent_major_changes") or ""
        summary = (f"Recent major changes: {changes}" if changes
                   else "The label lists no 'recent major changes' section.")
        return [self.event(
            rec, title=f"{brand} prescribing information updated (SPL version {p.get('version')}, {maker})",
            summary=summary, url=f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={p.get('set_id')}",
            event_date=when, publisher="FDA (SPL label)", structured_type=EventType.LABEL_CHANGE,
            structured_entities=[p["drug_id"], company],
            extra={"set_id": p.get("set_id"), "has_boxed_warning": p.get("has_boxed_warning"),
                   "application_numbers": p.get("application_number") or []},
        )]


class Enforcement(OpenFdaAdapter):
    """Drug recall enforcement reports: one raw record per recall number."""

    id = "openfda_enforcement"
    name = "openFDA drug enforcement reports (recalls)"
    docs_url = "https://open.fda.gov/apis/drug/enforcement/"
    status = "live-tested"
    backfill_note = "Enforcement reports since 2012."

    def fetch(self, ctx: FetchContext) -> Iterator[RawRecord]:
        seen: set[str] = set()
        for drug in marketed_drugs(ctx.market):
            assert drug.inn
            url = (f"{BASE}/enforcement.json?search=product_description:{_q(drug.inn)}"
                   f"&sort=report_date:desc")
            for resp, row in self.paged(ctx, url):
                rid = row.get("recall_number") or ""
                when = parse_yyyymmdd(row.get("report_date"))
                if when is not None and when < ctx.since:
                    break  # sorted newest first
                if not rid or rid in seen:
                    continue
                seen.add(rid)
                row = {k: v for k, v in row.items() if k not in ("openfda", "address_1", "address_2", "postal_code")}
                row["drug_id"] = drug.id
                yield self.record(ctx, resp, rid, "enforcement_report", row)

    def to_events(self, rec: RawRecord, ctx: NormalizeContext) -> list[Event]:
        p = rec.payload
        when = parse_yyyymmdd(p.get("recall_initiation_date")) or parse_yyyymmdd(p.get("report_date"))
        if when is None:
            return []
        firm = p.get("recalling_firm") or "unknown firm"
        title = f"{p.get('classification', 'Recall')} recall by {firm}: {truncate(p.get('product_description', ''), 110)}"
        summary = (f"Reason: {p.get('reason_for_recall', 'n/a')} Status: {p.get('status', 'n/a')}. "
                   f"Quantity: {p.get('product_quantity', 'n/a')}. Distribution: {truncate(p.get('distribution_pattern', 'n/a'), 160)}")
        company = ctx.linker.resolve_name(firm)
        return [self.event(
            rec, title=title, summary=summary, event_date=when, publisher="FDA (enforcement report)",
            url=f"https://www.accessdata.fda.gov/scripts/ires/index.cfm?Event={p.get('event_id', '')}",
            structured_type=EventType.RECALL,
            structured_entities=[p["drug_id"], *([company] if company else [])],
            extra={"recall_number": rec.record_id, "classification": p.get("classification"),
                   "recalling_firm": firm, "report_date": p.get("report_date"),
                   "sponsor_is_recalling_firm": company is not None,
                   # a compounding pharmacy's recall matters less to the market than a sponsor's
                   "materiality": 1.0 if company is not None else 0.5},
        )]


class Shortages(OpenFdaAdapter):
    """FDA drug shortage list: one raw record per (company, product, status, update date)."""

    id = "openfda_shortages"
    name = "openFDA drug shortages"
    docs_url = "https://open.fda.gov/apis/drug/drugshortages/"
    status = "live-tested"
    backfill_note = "Current shortage list only (including resolved/discontinued entries FDA still lists)."

    def fetch(self, ctx: FetchContext) -> Iterator[RawRecord]:
        for drug in marketed_drugs(ctx.market):
            assert drug.inn
            url = f"{BASE}/shortages.json?search=generic_name:{_q(drug.inn)}"
            groups: dict[str, dict[str, Any]] = {}
            last: Response | None = None
            for resp, row in self.paged(ctx, url):
                last = resp
                key = "|".join(str(row.get(k, "")) for k in ("company_name", "generic_name", "status", "update_date"))
                g = groups.setdefault(key, {
                    "drug_id": drug.id,
                    **{k: row.get(k) for k in ("company_name", "generic_name", "status", "update_type", "update_date",
                                               "initial_posting_date", "discontinued_date", "related_info",
                                               "shortage_reason", "availability", "dosage_form",
                                               "therapeutic_category")},
                    "presentations": [],
                })
                if row.get("presentation"):
                    g["presentations"].append(row["presentation"])
            for key, g in groups.items():
                g["presentations"] = sorted(set(g["presentations"]))
                assert last is not None
                yield self.record(ctx, last, key, "shortage_entry", g)

    def to_events(self, rec: RawRecord, ctx: NormalizeContext) -> list[Event]:
        p = rec.payload
        when = (parse_yyyymmdd(p.get("update_date")) or parse_yyyymmdd(p.get("initial_posting_date")))
        if when is None:
            return []
        status = p.get("status") or "listed"
        title = f"FDA shortage list: {p.get('generic_name')} ({p.get('company_name')}) — {status}"
        bits = [p.get("related_info"), p.get("shortage_reason"), p.get("availability")]
        summary = " ".join(b for b in bits if b) or "No further detail in the shortage record."
        summary += f" Presentations: {truncate('; '.join(p.get('presentations') or []), 300)}"
        company = ctx.linker.resolve_name(p.get("company_name") or "")
        return [self.event(
            rec, title=title, summary=summary, event_date=when, publisher="FDA (drug shortages)",
            url="https://www.accessdata.fda.gov/scripts/drugshortages/default.cfm",
            structured_type=EventType.SHORTAGE_SUPPLY,
            structured_entities=[p["drug_id"], *([company] if company else [])],
            extra={"status": status, "update_type": p.get("update_type")},
        )]


class FaersCounts(OpenFdaAdapter):
    """FAERS report counts for disproportionality analysis (dataset, no events).

    Raw record kinds (payload always carries ``last_updated``, the FAERS data version):

    * ``faers_all_dates``        daily report counts for the whole database
    * ``faers_drug_dates``       daily report counts for one drug
    * ``faers_drug_reactions``   top reactions (MedDRA PT) for one drug
    * ``faers_bg_reactions``     top reactions for the whole database
    * ``faers_reaction_dates``   daily report counts for one reaction (any drug)
    * ``faers_pair_dates``       daily report counts for one drug-reaction pair
    * ``faers_class_dates``      daily report counts for reports mentioning ANY watched drug
    * ``faers_class_pair_dates`` the same, for one watch-list reaction

    The two class-level kinds exist because a report can mention two class members,
    so per-drug counts cannot simply be added up: on 2026-12-12 the four per-drug totals
    summed to 318,904 for 315,323 distinct reports (1% more), but for impaired gastric
    emptying to 6,988 for 5,766 distinct reports (21% more). They feed the
    class-excluded background in ``signals/calibration.py``.

    Sums of daily counts give the marginal totals; quarterly sums give the time-sliced
    analysis. All queries share the same ``receivedate`` window (``safety`` section of
    the market config) so numerator and background cover the same period.

    A drug is matched on ``patient.drug.activesubstance.activesubstancename`` (FDA's
    coded active substance), in any role (suspect, concomitant, interacting): openFDA
    cannot restrict role and drug within the same drug entry.

    FAERS is released quarterly, so the adapter first checks ``meta.last_updated`` and
    skips all other requests when that version is already stored.
    """

    id = "faers"
    name = "openFDA FAERS adverse-event report counts"
    kind = "dataset"
    docs_url = "https://open.fda.gov/apis/drug/event/"
    status = "live-tested"
    backfill_note = "Counts cover the configured receive-date window (default from 2018-01-01)."
    COUNT_LIMIT: ClassVar[int] = 999  # openFDA rejects limit=1000 on count queries without a key
    SNAPSHOT_SCHEMA: ClassVar[int] = 2  # 2 = with class-level counts
    CLASS_ID: ClassVar[str] = "__class__"

    @staticmethod
    def drug_clause(name: str) -> str:
        return f"patient.drug.activesubstance.activesubstancename:{_q(name.upper())}"

    @staticmethod
    def reaction_clause(term: str) -> str:
        return f"patient.reaction.reactionmeddrapt.exact:{_q(term.upper())}"

    def fetch(self, ctx: FetchContext) -> Iterator[RawRecord]:
        market = ctx.market
        drugs = [d for d in market.drugs if d.in_faers]
        if not drugs:
            return
        start = str(ctx.options.get("faers_start", "20180101"))
        window = f"receivedate:[{start}+TO+20991231]"
        ev = f"{BASE}/event.json"

        resp, data = self.fetch_json(ctx, f"{ev}?search={window}&count=receivedate")
        version = (data.get("meta") or {}).get("last_updated", "unknown")
        state_key = f"faers/{market.id}.json"
        state = ctx.store.load_state(state_key, {})
        same_snapshot = (state.get("version") == version and state.get("start") == start
                         and not ctx.options.get("faers_force"))
        if same_snapshot and int(state.get("schema", 1)) >= self.SNAPSHOT_SCHEMA:
            return

        def rec(kind: str, r: Response, d: dict[str, Any], drug: str = "", reaction: str = "") -> RawRecord:
            payload = {"last_updated": version, "window_start": start, "drug": drug, "reaction": reaction,
                       "results": d.get("results") or []}
            return self.record(ctx, r, f"{kind}|{drug}|{reaction}|{version}|{start}", kind, payload)

        names = [(d.faers_names or [d.inn or d.id])[0] for d in drugs]
        if not same_snapshot:
            yield from self._fetch_snapshot(ctx, rec, resp, data, window)
        # class-level counts: the only requests made when a stored snapshot merely predates them
        class_clause = "(" + "+OR+".join(self.drug_clause(n) for n in names) + ")"
        resp, d = self.fetch_json(ctx, f"{ev}?search={class_clause}+AND+{window}&count=receivedate")
        yield rec("faers_class_dates", resp, d, drug=self.CLASS_ID)
        for term in market.safety.watchlist_reactions:
            resp, d = self.fetch_json(
                ctx, f"{ev}?search={class_clause}+AND+{self.reaction_clause(term)}+AND+{window}&count=receivedate")
            yield rec("faers_class_pair_dates", resp, d, drug=self.CLASS_ID, reaction=term.upper())
        ctx.store.save_state(state_key, {"version": version, "start": start, "schema": self.SNAPSHOT_SCHEMA})

    def _fetch_snapshot(self, ctx: FetchContext, rec: Any, resp: Response, data: dict[str, Any],
                        window: str) -> Iterator[RawRecord]:
        """Database, per-drug, per-reaction and per-pair counts of one FAERS data version."""
        market = ctx.market
        drugs = [d for d in market.drugs if d.in_faers]
        ev = f"{BASE}/event.json"
        yield rec("faers_all_dates", resp, data)
        resp, bg = self.fetch_json(ctx, f"{ev}?search={window}&count=patient.reaction.reactionmeddrapt.exact"
                                        f"&limit={self.COUNT_LIMIT}")
        yield rec("faers_bg_reactions", resp, bg)
        bg_terms = {r["term"] for r in bg.get("results") or []}

        need_bg: set[str] = {t.upper() for t in market.safety.watchlist_reactions}
        for drug in drugs:
            name = (drug.faers_names or [drug.inn or drug.id])[0]
            clause = self.drug_clause(name)
            resp, d = self.fetch_json(ctx, f"{ev}?search={clause}+AND+{window}&count=receivedate")
            yield rec("faers_drug_dates", resp, d, drug=drug.id)
            resp, d = self.fetch_json(ctx, f"{ev}?search={clause}+AND+{window}"
                                           f"&count=patient.reaction.reactionmeddrapt.exact&limit={self.COUNT_LIMIT}")
            yield rec("faers_drug_reactions", resp, d, drug=drug.id)
            top = [r["term"] for r in (d.get("results") or [])[: market.safety.top_n_reactions]]
            need_bg |= {t for t in top if t not in bg_terms}
            for term in market.safety.watchlist_reactions:
                resp, d = self.fetch_json(
                    ctx, f"{ev}?search={clause}+AND+{self.reaction_clause(term)}+AND+{window}&count=receivedate")
                yield rec("faers_pair_dates", resp, d, drug=drug.id, reaction=term.upper())
        for term in sorted(need_bg):
            resp, d = self.fetch_json(ctx, f"{ev}?search={self.reaction_clause(term)}+AND+{window}&count=receivedate")
            yield rec("faers_reaction_dates", resp, d, reaction=term)


def latest_faers(records: list[RawRecord]) -> tuple[str | None, list[RawRecord]]:
    """Records of the most recent FAERS data version among ``records``."""
    versions = sorted({r.payload.get("last_updated", "") for r in records if r.source_id == FaersCounts.id})
    if not versions:
        return None, []
    v = versions[-1]
    return v, [r for r in records if r.source_id == FaersCounts.id and r.payload.get("last_updated") == v]


