"""ClinicalTrials.gov API v2: snapshot diffing.

Each run downloads the tracked fields of every matching industry study, compares them
with the previous snapshot (``data/state/ctgov/<market>.json``) and emits

* a ``ctgov_baseline`` record the first time a study is seen (its registry dates
  become milestone events: registered, primary completion reached, results posted), and
* a ``ctgov_change`` record whenever a tracked field differs from the last snapshot
  (status, dates, enrollment, phase, results availability).

API documentation: https://clinicaltrials.gov/data-api/api

.. warning::
   ``https://clinicaltrials.gov/robots.txt`` contains ``Disallow: /api/``. The HTTP
   client always honours robots.txt, so with the site's current robots file this
   adapter reports ``blocked (robots.txt)`` at run time and fetches nothing. See
   ``docs/sources.md`` ("Sources blocked by robots.txt") for the options.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from urllib.parse import urlencode

from ..schema import Event, RawRecord, stable_hash
from ..taxonomy import EventType, SourceTier
from ..textutil import truncate
from .base import FetchContext, NormalizeContext, SourceAdapter, parse_yyyymmdd

FIELDS = [
    "NCTId", "BriefTitle", "Acronym", "OverallStatus", "WhyStopped", "StartDateStruct",
    "PrimaryCompletionDateStruct", "CompletionDateStruct", "StudyFirstPostDateStruct",
    "ResultsFirstPostDateStruct", "LastUpdatePostDateStruct", "EnrollmentInfo", "Phase", "LeadSponsor",
    "Collaborator", "InterventionName", "Condition", "HasResults", "StudyType",
]
TRACKED = [
    "overall_status", "why_stopped", "primary_completion_date", "primary_completion_type", "completion_date",
    "enrollment", "enrollment_type", "phases", "has_results", "results_first_posted", "start_date",
]
_PRIORITY = {f: i for i, f in enumerate(
    ["overall_status", "why_stopped", "has_results", "results_first_posted", "primary_completion_date",
     "phases", "enrollment", "completion_date", "start_date", "primary_completion_type", "enrollment_type"])}
_NEGATIVE_STATUS = {"TERMINATED", "SUSPENDED", "WITHDRAWN"}


def snapshot(study: dict[str, Any]) -> dict[str, Any]:
    """Flatten the tracked fields of one API study object."""
    ps = study.get("protocolSection") or {}
    ident, status = ps.get("identificationModule") or {}, ps.get("statusModule") or {}
    sponsors, design = ps.get("sponsorCollaboratorsModule") or {}, ps.get("designModule") or {}
    arms = ps.get("armsInterventionsModule") or {}

    def d(key: str, part: str = "date") -> Any:
        return (status.get(key) or {}).get(part)

    return {
        "nct_id": ident.get("nctId"),
        "title": ident.get("briefTitle") or "",
        "acronym": ident.get("acronym"),
        "overall_status": status.get("overallStatus"),
        "why_stopped": status.get("whyStopped"),
        "start_date": d("startDateStruct"),
        "primary_completion_date": d("primaryCompletionDateStruct"),
        "primary_completion_type": d("primaryCompletionDateStruct", "type"),
        "completion_date": d("completionDateStruct"),
        "first_posted": d("studyFirstPostDateStruct"),
        "results_first_posted": d("resultsFirstPostDateStruct"),
        "last_update_posted": d("lastUpdatePostDateStruct"),
        "enrollment": (design.get("enrollmentInfo") or {}).get("count"),
        "enrollment_type": (design.get("enrollmentInfo") or {}).get("type"),
        "phases": design.get("phases") or [],
        "study_type": design.get("studyType"),
        "lead_sponsor": (sponsors.get("leadSponsor") or {}).get("name"),
        "lead_sponsor_class": (sponsors.get("leadSponsor") or {}).get("class"),
        "collaborators": [c.get("name") for c in sponsors.get("collaborators") or []],
        "interventions": sorted({i.get("name", "") for i in arms.get("interventions") or [] if i.get("name")}),
        "conditions": (ps.get("conditionsModule") or {}).get("conditions") or [],
        "has_results": bool(study.get("hasResults")),
    }


def diff_snapshots(old: dict[str, Any], new: dict[str, Any]) -> list[dict[str, Any]]:
    """Changes in tracked fields, most material first."""
    changes = [{"field": f, "old": old.get(f), "new": new.get(f)} for f in TRACKED if old.get(f) != new.get(f)]
    return sorted(changes, key=lambda c: _PRIORITY.get(c["field"], 99))


def describe_change(c: dict[str, Any]) -> str:
    f, old, new = c["field"], c["old"], c["new"]
    if f == "overall_status":
        return f"status {old} → {new}"
    if f == "primary_completion_date" and old and new:
        word = "delayed" if str(new) > str(old) else "brought forward"
        return f"primary completion {word} from {old} to {new}"
    if f == "enrollment":
        return f"enrollment {old} → {new}"
    if f == "has_results":
        return "results posted" if new else "results flag removed"
    if f == "why_stopped":
        return f"reason stopped: {new}"
    if f == "phases":
        return f"phase {'/'.join(old or []) or 'n/a'} → {'/'.join(new or []) or 'n/a'}"
    return f"{f.replace('_', ' ')} {old} → {new}"


def _phase(snap: dict[str, Any]) -> str:
    ph = [p.replace("PHASE", "Phase ").replace("EARLY_Phase 1", "Early Phase 1") for p in snap.get("phases") or []]
    return "/".join(ph) if ph and ph != ["NA"] else "trial"


class ClinicalTrials(SourceAdapter):
    id = "ctgov"
    name = "ClinicalTrials.gov API v2 (snapshot diffs)"
    tier = SourceTier.REGULATOR
    homepage = "https://clinicaltrials.gov/"
    docs_url = "https://clinicaltrials.gov/data-api/api"
    license_note = "Public registry data from the U.S. National Library of Medicine; attribution requested."
    status = "blocked"
    status_note = ("Not used. robots.txt on clinicaltrials.gov disallows /api/ and the client always honours "
                   "robots.txt. On 2026-12-14 the owner decided to use permitted alternatives instead: trial "
                   "events now come from the EU CTIS adapter (`ctis`), and this adapter is switched off so the "
                   "host is no longer contacted. Parser and differ remain tested on real API v2 responses "
                   "captured on 2026-12-12 (fixture-tested).")
    enabled_by_default = False
    min_interval = 1.0
    backfill_note = ("First run stores a baseline of all matching studies; registry dates in that baseline give "
                     "milestone events for past years. True change history starts with the first run.")
    PAGE_SIZE = 200

    def relevant(self, snap: dict[str, Any], ctx: FetchContext) -> bool:
        names = [snap.get("lead_sponsor") or "", *(snap.get("collaborators") or [])]
        if any(ctx.linker.resolve_name(n) for n in names if n):
            return True
        return snap.get("lead_sponsor_class") == "INDUSTRY" and bool(
            ctx.linker.link(" ; ".join(snap.get("interventions") or []), infer_sponsor=False))

    def fetch(self, ctx: FetchContext) -> Iterator[RawRecord]:
        query = dict(ctx.market.ctgov_query)
        if not query:
            return
        state_key = f"ctgov/{ctx.market.id}.json"
        state: dict[str, dict[str, Any]] = ctx.store.load_state(state_key, {})
        first_run = not state
        token: str | None = None
        for _ in range(50):
            params = {**query, "fields": ",".join(FIELDS), "pageSize": str(self.PAGE_SIZE),
                      "sort": "LastUpdatePostDate:desc"}
            if token:
                params["pageToken"] = token
            resp = self.get(ctx, "https://clinicaltrials.gov/api/v2/studies?" + urlencode(params))
            if not resp.ok:
                raise RuntimeError(f"{self.id}: HTTP {resp.status}: {resp.text[:200]}")
            data = resp.json()
            stop = False
            for study in data.get("studies") or []:
                snap = snapshot(study)
                nct = snap["nct_id"]
                if not nct:
                    continue
                updated = parse_yyyymmdd(snap.get("last_update_posted"))
                if not first_run and updated is not None and updated < ctx.since:
                    stop = True  # sorted by last update: everything further is older and already known
                    break
                if not self.relevant(snap, ctx):
                    continue
                old = state.get(nct)
                if old is None:
                    yield self.record(ctx, resp, f"{nct}|baseline", "ctgov_baseline", {"snapshot": snap})
                else:
                    changes = diff_snapshots(old, snap)
                    if changes:
                        rid = f"{nct}|{snap.get('last_update_posted')}|{stable_hash(str(changes), length=8)}"
                        yield self.record(ctx, resp, rid, "ctgov_change",
                                          {"snapshot": snap, "previous": old, "changes": changes})
                state[nct] = snap
            token = data.get("nextPageToken")
            if stop or not token:
                break
        ctx.store.save_state(state_key, state)

    # ------------------------------------------------------------------ normalization

    def _entities(self, snap: dict[str, Any], ctx: NormalizeContext) -> list[str]:
        ids: list[str] = []
        for n in [snap.get("lead_sponsor") or "", *(snap.get("collaborators") or [])]:
            cid = ctx.linker.resolve_name(n) if n else None
            if cid and cid not in ids:
                ids.append(cid)
        for m in ctx.linker.link(" ; ".join(snap.get("interventions") or []), infer_sponsor=False):
            if m.entity_id not in ids:
                ids.append(m.entity_id)
        return ids

    def to_events(self, rec: RawRecord, ctx: NormalizeContext) -> list[Event]:
        snap = rec.payload["snapshot"]
        nct = snap["nct_id"]
        url = f"https://clinicaltrials.gov/study/{nct}"
        name = snap.get("acronym") or truncate(snap.get("title") or nct, 110)
        sponsor = snap.get("lead_sponsor") or "Sponsor"
        ents = self._entities(snap, ctx)
        drugs = ", ".join(snap.get("interventions") or []) or "n/a"
        base = (f"{_phase(snap)}; interventions: {truncate(drugs, 160)}; "
                f"enrollment {snap.get('enrollment')} ({snap.get('enrollment_type')}).")
        common: dict[str, Any] = {"publisher": "ClinicalTrials.gov", "structured_type": EventType.TRIAL_STATUS_CHANGE,
                                  "structured_entities": ents, "url": url}
        out: list[Event] = []
        if rec.kind == "ctgov_change":
            when = parse_yyyymmdd(snap.get("last_update_posted")) or rec.provenance.fetched_at.date()
            descs = [describe_change(c) for c in rec.payload["changes"]]
            out.append(self.event(
                rec, title=f"{sponsor} trial {name} ({nct}): {descs[0]}",
                summary=f"Registry changes: {'; '.join(descs)}. {base}", event_date=when,
                extra={"nct_id": nct, "changes": rec.payload["changes"], "kind": "change"}, **common))
            return out
        pc_actual = snap.get("primary_completion_date") if snap.get("primary_completion_type") == "ACTUAL" else None
        milestones = [
            ("registered", snap.get("first_posted"), f"{sponsor} registers {_phase(snap)} {name} ({nct})"),
            ("primary_completion", pc_actual, f"{sponsor} trial {name} ({nct}) reaches primary completion"),
            ("results_posted", snap.get("results_first_posted"),
             f"Results posted on ClinicalTrials.gov for {sponsor} trial {name} ({nct})"),
        ]
        for key, raw_date, title in milestones:
            day = parse_yyyymmdd(raw_date) if raw_date and len(str(raw_date)) >= 10 else None
            if day is None:
                continue  # month-precision dates are too coarse to be dated events
            out.append(self.event(rec, title=title, summary=f"Status {snap.get('overall_status')}. {base}",
                                  event_date=day, sub_id=key,
                                  extra={"nct_id": nct, "kind": f"milestone_{key}"}, **common))
        if snap.get("overall_status") in _NEGATIVE_STATUS and snap.get("why_stopped"):
            stopped = parse_yyyymmdd(snap.get("last_update_posted"))
            if stopped:
                out.append(self.event(
                    rec, title=f"{sponsor} trial {name} ({nct}) {str(snap['overall_status']).lower()}",
                    summary=f"Reason stopped: {snap['why_stopped']}. {base}", event_date=stopped, sub_id="stopped",
                    extra={"nct_id": nct, "kind": "milestone_stopped"}, **common))
        return out
