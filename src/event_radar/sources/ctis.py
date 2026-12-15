"""EU Clinical Trials Information System (CTIS): snapshot diffing of the public search.

Why this adapter exists. ClinicalTrials.gov's robots.txt disallows ``/api/``, and on
2026-12-14 the owner decided to use permitted alternatives instead of exempting that
API (``docs/trial_sources.md`` has the evidence for every candidate). CTIS is the EU's
trial registry under Regulation 536/2014, run by EMA. Its public portal answers the
same JSON search the portal's own page uses; ``euclinicaltrials.eu`` has no robots.txt
(HTTP 404, i.e. no restrictions under RFC 9309), needs no account, and one query for
all market drugs is two or three requests.

What it does, mirroring :mod:`event_radar.sources.ctgov`:

* one search for the market's drug terms (``ctis_query.terms``, comma-separated =
  "contains any of"), paged by 100;
* each trial is reduced to a small snapshot (the keys of the ClinicalTrials.gov
  snapshot where a counterpart exists) and compared with the previous snapshot in
  ``data/state/ctis/<market>.json``;
* a ``ctis_baseline`` record the first time a relevant trial is seen (its registry
  dates become milestone events: authorised, started, ended), and
* a ``ctis_change`` record whenever a tracked field differs (status, start and end
  dates, enrollment, phase, results availability).

What it cannot do, and the site must not pretend otherwise:

* **EU/EEA trials only.** A trial with no EU/EEA site is not in CTIS. United
  States-only and China-only trials are invisible here.
* **No primary completion date** and no reason-for-stopping field in the search
  record; ``why_stopped`` and ``primary_completion_date`` stay empty.
* The endpoint is the portal's own backend and is **not a documented public API**;
  it can change without notice (same caveat as ``nasdaq_nordic``).
* Whether ``totalNumberEnrolled`` is the EEA or the global planned number is not
  stated in the payload (unverified); it is labelled "as listed in CTIS".

Data minimisation: only the search endpoint is used. The per-trial "retrieve" payload
(which carries contact persons) is never requested, the free-text endpoint fields are
dropped, and records go through ``privacy.strip_personal`` like every other source.

Size guard: only trials that pass :meth:`Ctis.relevant` are stored, product lists are
capped, and a query that would exceed ``MAX_PAGES`` pages or ``MAX_TRIALS`` relevant
trials raises instead of committing a dump.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date, datetime
from typing import Any

from ..schema import Event, RawRecord, stable_hash
from ..taxonomy import EventType, SourceTier
from ..textutil import truncate
from .base import FetchContext, NormalizeContext, SourceAdapter, SourceSkipped, parse_yyyymmdd

SEARCH_URL = "https://euclinicaltrials.eu/ctis-public-api/search"
VIEW_URL = "https://euclinicaltrials.eu/ctis-public/view/{ct}"

# Public trial status codes. Copied on 2026-12-14 from the option list in the public
# portal's own script bundle (``/ctis-public/chunk-*.js``: ``{id: 1, optionName: "Under
# evaluation"}, ...``), not from memory. An unknown code is kept as "status code N".
STATUS_LABELS: dict[int, str] = {
    1: "Under evaluation", 2: "Authorised, recruitment pending", 3: "Authorised, recruiting",
    4: "Ongoing, recruiting", 5: "Ongoing, recruitment ended", 6: "Temporarily halted", 7: "Suspended",
    8: "Ended", 9: "Expired", 10: "Revoked", 11: "Not authorised", 12: "Cancelled",
}
NEGATIVE_STATUS = frozenset({"Temporarily halted", "Suspended", "Revoked", "Not authorised", "Cancelled"})
COMMERCIAL_SPONSOR_TYPES = frozenset({"Pharmaceutical company", "Industry", "Non-Pharmaceutical company"})

TRACKED = ["overall_status", "has_results", "start_date", "completion_date", "global_end_date",
           "phases", "enrollment"]
_PRIORITY = {f: i for i, f in enumerate(TRACKED)}
_ROMAN = {"I": "PHASE1", "II": "PHASE2", "III": "PHASE3", "IV": "PHASE4"}
_PHASE = re.compile(r"\bphase\s+(IV|III|II|I)\b", re.IGNORECASE)

MAX_INTERVENTIONS = 12
MAX_TEXT = 300


def iso_date(value: Any) -> str | None:
    """``dd/mm/yyyy`` (CTIS search) -> ``yyyy-mm-dd``; anything unparseable -> ``None``."""
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value.strip()[:10], "%d/%m/%Y").date().isoformat()
    except ValueError:
        return None


def phases(label: str | None) -> list[str]:
    """``"Phase II and Phase III (Integrated)"`` -> ``["PHASE2", "PHASE3"]``."""
    found = [_ROMAN[m.upper()] for m in _PHASE.findall(label or "")]
    return sorted(set(found))


def _int(value: Any) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _countries(items: Any) -> dict[str, int | None]:
    out: dict[str, int | None] = {}
    for item in items or []:
        name, _, code = str(item).partition(":")
        if name.strip():
            out[name.strip()] = _int(code)
    return dict(sorted(out.items()))


def snapshot(rec: dict[str, Any]) -> dict[str, Any]:
    """Flatten one CTIS search record to the tracked fields (small, no free-text endpoints)."""
    code = _int(rec.get("ctStatus"))
    products = sorted({p.strip() for p in str(rec.get("product") or "").split(",") if p.strip()}, key=str.casefold)
    sponsor_type = (rec.get("sponsorType") or "").strip() or None
    return {
        "registry": "EU CTIS",
        "trial_id": rec.get("ctNumber"),
        "title": truncate(" ".join(str(rec.get("ctTitle") or "").split()), MAX_TEXT),
        "acronym": (rec.get("shortTitle") or "").strip() or None,
        "overall_status": STATUS_LABELS.get(code, f"status code {code}") if code is not None else None,
        "status_code": code,
        "why_stopped": None,  # not in the search record
        "start_date": iso_date(rec.get("startDateEU")),
        "primary_completion_date": None,  # CTIS has no such field
        "completion_date": iso_date(rec.get("endDateEU")),
        "global_end_date": iso_date(rec.get("endDate")),
        "first_posted": iso_date(rec.get("decisionDateOverall")),  # first authorisation decision
        "last_update_posted": iso_date(rec.get("lastUpdated")),
        "last_publication_update": iso_date(rec.get("lastPublicationUpdate")),
        "enrollment": _int(rec.get("totalNumberEnrolled")),
        "enrollment_type": "AS_LISTED_IN_CTIS",
        "phases": phases(rec.get("trialPhase")),
        "phase_label": " ".join(str(rec.get("trialPhase") or "").split()) or None,
        "lead_sponsor": " ".join(str(rec.get("sponsor") or "").split()) or None,
        "lead_sponsor_type": sponsor_type,
        "lead_sponsor_class": "INDUSTRY" if sponsor_type in COMMERCIAL_SPONSOR_TYPES else "OTHER",
        "interventions": [truncate(p, 80) for p in products[:MAX_INTERVENTIONS]],
        "n_interventions": len(products),
        "conditions": truncate(" ".join(str(rec.get("conditions") or "").split()), MAX_TEXT),
        "countries": _countries(rec.get("trialCountries")),
        "has_results": str(rec.get("resultsFirstReceived") or "").strip().lower() == "yes",
    }


def diff_snapshots(old: dict[str, Any], new: dict[str, Any]) -> list[dict[str, Any]]:
    """Changes in tracked fields, most material first."""
    changes = [{"field": f, "old": old.get(f), "new": new.get(f)} for f in TRACKED if old.get(f) != new.get(f)]
    return sorted(changes, key=lambda c: _PRIORITY.get(c["field"], 99))


def describe_change(c: dict[str, Any]) -> str:
    f, old, new = c["field"], c["old"], c["new"]
    if f == "overall_status":
        return f"status {old} → {new}"
    if f in ("start_date", "completion_date", "global_end_date"):
        what = {"start_date": "EU/EEA start date", "completion_date": "EU/EEA end date",
                "global_end_date": "global end date"}[f]
        if old and new:
            return f"{what} moved {'later' if str(new) > str(old) else 'earlier'}, from {old} to {new}"
        return f"{what} set to {new}" if new else f"{what} {old} removed"
    if f == "enrollment":
        return f"enrollment {old} → {new}"
    if f == "has_results":
        return "results submitted to CTIS" if new else "results flag removed"
    if f == "phases":
        return f"phase {'/'.join(old or []) or 'n/a'} → {'/'.join(new or []) or 'n/a'}"
    return f"{f.replace('_', ' ')} {old} → {new}"


def _phase(snap: dict[str, Any]) -> str:
    ph = [p.replace("PHASE", "Phase ") for p in snap.get("phases") or []]
    return "/".join(ph) if ph else "trial"


class Ctis(SourceAdapter):
    id = "ctis"
    name = "EU CTIS public trial search (snapshot diffs)"
    tier = SourceTier.REGULATOR
    homepage = "https://euclinicaltrials.eu/"
    docs_url = "https://euclinicaltrials.eu/search-for-clinical-trials/"
    license_note = ("Public registry data of the EU Clinical Trials Information System (EMA, Regulation (EU) "
                    "536/2014); reuse with the source acknowledged. The JSON search behind the public portal "
                    "is not a documented API and its terms were not reviewed by a human.")
    status = "live-tested"
    status_note = ("Trial source since 2026-12-14, replacing ClinicalTrials.gov by the owner's decision. "
                   "Covers trials with at least one EU/EEA site only: United States-only and China-only "
                   "trials are not here. No primary completion date and no reason-for-stopping field. "
                   "The first run is a baseline; change events start with the second run.")
    min_interval = 3.0
    backfill_note = ("The first run stores a baseline of all matching trials; their authorisation, start and "
                     "end dates give milestone events for past years (transitioned trials carry their CTIS "
                     "decision date, not the original one). Change history starts with the first run.")
    PAGE_SIZE = 100
    MAX_PAGES = 15       # 1,500 search hits; a broader query is a configuration error, not a reason to dump
    MAX_TRIALS = 1000    # relevant trials kept in state (about 1 kB each)

    # ------------------------------------------------------------------ selection

    @staticmethod
    def _text(snap: dict[str, Any]) -> str:
        return " ; ".join([*(snap.get("interventions") or []), snap.get("title") or ""])

    def relevant(self, snap: dict[str, Any], linker: Any, conditions: list[str]) -> bool:
        """Same rule as the ClinicalTrials.gov adapter: a market company's trial, or a
        commercial sponsor's trial of a market drug; plus the optional condition filter."""
        if conditions:
            hay = f"{snap.get('conditions') or ''} {snap.get('title') or ''}".casefold()
            if not any(c.casefold() in hay for c in conditions):
                return False
        sponsor = snap.get("lead_sponsor") or ""
        if sponsor and linker.resolve_name(sponsor):
            return True
        return snap.get("lead_sponsor_class") == "INDUSTRY" and bool(
            linker.link(self._text(snap), infer_sponsor=False))

    # ------------------------------------------------------------------ fetch

    def fetch(self, ctx: FetchContext) -> Iterator[RawRecord]:
        query = ctx.market.ctis_query
        terms = [t.strip() for t in query.get("terms", []) if t.strip()]
        if not terms:
            raise SourceSkipped("no ctis_query.terms in the market config")
        conditions = [c for c in query.get("conditions", []) if c.strip()]
        state_key = f"ctis/{ctx.market.id}.json"
        state: dict[str, dict[str, Any]] = ctx.store.load_state(state_key, {})
        criteria = {"containAny": ", ".join(terms)}
        kept = 0
        for page in range(1, self.MAX_PAGES + 2):
            body = {"pagination": {"page": page, "size": self.PAGE_SIZE},
                    "sort": {"property": "decisionDate", "direction": "DESC"}, "searchCriteria": criteria}
            resp = ctx.client.post_json(SEARCH_URL, body, min_interval=self.min_interval)
            if self.offline_miss(resp):
                break
            if not resp.ok:
                raise RuntimeError(f"{self.id}: HTTP {resp.status}: {resp.text[:200]}")
            data = resp.json()
            pagination = data.get("pagination") or {}
            if int(pagination.get("totalPages") or 0) > self.MAX_PAGES:
                raise RuntimeError(f"{self.id}: query matches {pagination.get('totalRecords')} trials, more than "
                                   f"{self.MAX_PAGES * self.PAGE_SIZE}; narrow ctis_query.terms (size guard)")
            for item in data.get("data") or []:
                snap = snapshot(item)
                ct = snap["trial_id"]
                if not ct or not self.relevant(snap, ctx.linker, conditions):
                    continue
                kept += 1
                if kept > self.MAX_TRIALS:
                    raise RuntimeError(f"{self.id}: more than {self.MAX_TRIALS} relevant trials (size guard)")
                old = state.get(ct)
                if old is None:
                    yield self.record(ctx, resp, f"{ct}|baseline", "ctis_baseline", {"snapshot": snap})
                else:
                    changes = diff_snapshots(old, snap)
                    if changes:
                        rid = f"{ct}|{snap.get('last_update_posted')}|{stable_hash(str(changes), length=8)}"
                        yield self.record(ctx, resp, rid, "ctis_change",
                                          {"snapshot": snap, "previous": old, "changes": changes})
                state[ct] = snap
            if not pagination.get("nextPage"):
                break
        ctx.store.save_state(state_key, state)

    # ------------------------------------------------------------------ normalization

    def _entities(self, snap: dict[str, Any], ctx: NormalizeContext) -> list[str]:
        ids: list[str] = []
        cid = ctx.linker.resolve_name(snap.get("lead_sponsor") or "") if snap.get("lead_sponsor") else None
        if cid:
            ids.append(cid)
        for m in ctx.linker.link(self._text(snap), infer_sponsor=False):
            if m.entity_id not in ids:
                ids.append(m.entity_id)
        return ids

    def to_events(self, rec: RawRecord, ctx: NormalizeContext) -> list[Event]:
        snap = rec.payload["snapshot"]
        ct = snap["trial_id"]
        url = VIEW_URL.format(ct=ct)
        name = truncate(snap.get("title") or ct, 100)
        # co-sponsors are listed comma-separated; the headline names the first one only
        sponsor = (snap.get("lead_sponsor") or "Sponsor").split(", ")[0]
        ents = self._entities(snap, ctx)
        drugs = ", ".join(snap.get("interventions") or []) or "n/a"
        more = (snap.get("n_interventions") or 0) - len(snap.get("interventions") or [])
        countries = snap.get("countries") or {}
        base = (f"{_phase(snap)}; products: {truncate(drugs, 160)}{f' (+{more} more)' if more > 0 else ''}; "
                f"enrollment {snap.get('enrollment')} (as listed in CTIS); "
                f"{len(countries)} EU/EEA countr{'y' if len(countries) == 1 else 'ies'}"
                f"{'; sponsor code ' + snap['acronym'] if snap.get('acronym') else ''}. "
                "EU/EEA registry record: trials without an EU/EEA site are not covered.")
        common: dict[str, Any] = {"publisher": "EU Clinical Trials Information System (CTIS)",
                                  "structured_type": EventType.TRIAL_STATUS_CHANGE,
                                  "structured_entities": ents, "url": url}
        fetched: date = rec.provenance.fetched_at.date()
        out: list[Event] = []
        if rec.kind == "ctis_change":
            when = parse_yyyymmdd(snap.get("last_update_posted")) or fetched
            when = min(when, fetched)
            descs = [describe_change(c) for c in rec.payload["changes"]]
            out.append(self.event(
                rec, title=f"{sponsor} trial {name} ({ct}): {descs[0]}",
                summary=f"Registry changes: {'; '.join(descs)}. {base}", event_date=when,
                extra={"trial_id": ct, "registry": "EU CTIS", "changes": rec.payload["changes"], "kind": "change"},
                **common))
            return out
        status = snap.get("overall_status")
        refused = status == "Not authorised"
        milestones = [
            # worded as a registration: "authorised" in a headline reads like a drug approval
            ("authorised", snap.get("first_posted"),
             (f"{sponsor} {_phase(snap)} trial refused in the EU: {name} ({ct})" if refused else
              f"{sponsor} registers {_phase(snap)} trial in the EU: {name} ({ct})")),
            ("started", snap.get("start_date"), f"{sponsor} trial starts in the EU/EEA: {name} ({ct})"),
            ("ended", snap.get("completion_date"), f"{sponsor} trial ends in the EU/EEA: {name} ({ct})"),
        ]
        for key, raw_date, title in milestones:
            day = parse_yyyymmdd(raw_date)
            if day is None or day > fetched:
                continue  # a date in the future is a plan, not an event
            lead = "Date of the first trial authorisation decision in CTIS. " if key == "authorised" else ""
            out.append(self.event(rec, title=title, summary=f"{lead}Status: {status}. {base}", event_date=day,
                                  sub_id=key, extra={"trial_id": ct, "registry": "EU CTIS",
                                                     "kind": f"milestone_{key}"}, **common))
        if status in NEGATIVE_STATUS and not refused:
            day = parse_yyyymmdd(snap.get("last_update_posted"))
            if day and day <= fetched:
                out.append(self.event(
                    rec, title=f"{sponsor} trial {name} ({ct}): {str(status).lower()}",
                    summary=f"Status: {status} (CTIS gives no reason in its search record). {base}",
                    event_date=day, sub_id="stopped",
                    extra={"trial_id": ct, "registry": "EU CTIS", "kind": "milestone_stopped"}, **common))
        return out
