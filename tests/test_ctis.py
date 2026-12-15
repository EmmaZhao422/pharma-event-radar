"""EU CTIS adapter: replay of a real search response, snapshot diffing, size guard,
and the two client changes that came with it (JSON POST under robots rules; BOM)."""

from __future__ import annotations

import copy
import json
from datetime import UTC, date, datetime

import pytest

from event_radar.net import PoliteClient, ReplayClient, RobotsDisallowed
from event_radar.privacy import find_personal
from event_radar.robots import RobotsRules
from event_radar.sources import NormalizeContext, enabled_sources, source_by_id
from event_radar.sources.base import FetchContext, SourceSkipped
from event_radar.sources.ctis import (
    STATUS_LABELS,
    Ctis,
    describe_change,
    diff_snapshots,
    iso_date,
    phases,
    snapshot,
)
from event_radar.storage import DataStore
from event_radar.taxonomy import EventType, SourceTier

NOW = datetime(2026, 12, 15, 3, 30, tzinfo=UTC)
FIXTURE = "ctis/ctis_search_retatrutide_orforglipron.json"


@pytest.fixture()
def ctx(tmp_path, obesity, linker, fixtures_dir) -> FetchContext:
    return FetchContext(client=ReplayClient(fixtures_dir, now=NOW), market=obesity, store=DataStore(tmp_path),
                        now=NOW, since=date(2024, 12, 1), linker=linker, offline=True)


@pytest.fixture()
def nctx(obesity, linker) -> NormalizeContext:
    return NormalizeContext(market=obesity, linker=linker)


def test_ctis_replaces_ctgov_in_the_default_set(obesity) -> None:
    ids = [a.id for a in enabled_sources(obesity)]
    assert "ctis" in ids and "ctgov" not in ids  # owner's decision of 2026-12-14
    adapter = source_by_id("ctis")
    assert adapter.tier == SourceTier.REGULATOR and "EU/EEA" in adapter.status_note
    assert "Not used" in source_by_id("ctgov").status_note


def test_snapshot_units(fixtures_dir) -> None:
    first = json.loads((fixtures_dir / FIXTURE).read_text("utf-8"))["data"][0]
    snap = snapshot(first)
    assert snap["trial_id"] == first["ctNumber"] and snap["registry"] == "EU CTIS"
    assert snap["overall_status"] == STATUS_LABELS[first["ctStatus"]]
    assert snap["lead_sponsor"] == "Eli Lilly & Co." and snap["lead_sponsor_class"] == "INDUSTRY"
    assert snap["first_posted"] == iso_date(first["decisionDateOverall"]) and len(snap["first_posted"]) == 10
    assert isinstance(snap["enrollment"], int) and snap["phases"]
    assert len(snap["interventions"]) <= 12 and all(len(p) <= 80 for p in snap["interventions"])
    assert "endPoint" not in json.dumps(snap) and len(json.dumps(snap)) < 3000  # size guard per record
    assert iso_date("07/12/2026") == "2026-12-07" and iso_date("") is None and iso_date("2026-12-07") is None
    assert phases("Phase II and Phase III (Integrated)") == ["PHASE2", "PHASE3"]
    assert phases("Therapeutic confirmatory  (Phase III)") == ["PHASE3"]
    assert phases("Human Pharmacology (Phase I)-  Other") == ["PHASE1"] and phases(None) == []
    assert snapshot({"ctNumber": "X", "ctStatus": 99})["overall_status"] == "status code 99"  # SYNTHETIC code

    new = copy.deepcopy(snap)  # SYNTHETIC modifications below
    new.update(overall_status="Suspended", completion_date="2028-01-01", enrollment=1, has_results=True)
    old = dict(snap, completion_date="2027-06-30", has_results=False)
    changes = diff_snapshots(old, new)
    assert [c["field"] for c in changes] == ["overall_status", "has_results", "completion_date", "enrollment"]
    assert "moved later" in describe_change(changes[2]) and diff_snapshots(snap, snap) == []


def test_baseline_then_diff(ctx, nctx) -> None:
    adapter = source_by_id("ctis")
    records = list(adapter.fetch(ctx))
    assert len(records) == 23 and all(r.kind == "ctis_baseline" for r in records)
    assert all(r.provenance.request_url.startswith("https://euclinicaltrials.eu/ctis-public-api/search")
               for r in records)
    assert all(find_personal(r.payload) == [] for r in records)
    state = ctx.store.load_state("ctis/obesity.json")
    assert set(state) == {r.payload["snapshot"]["trial_id"] for r in records}
    assert list(adapter.fetch(ctx)) == []  # nothing changed -> no new records

    events = [e for r in records for e in adapter.to_events(r, nctx)]
    assert events and all(e.structured_type == EventType.TRIAL_STATUS_CHANGE for e in events)
    assert all(e.event_date <= NOW.date() for e in events)  # planned dates are not events
    assert all("eli_lilly" in e.structured_entities for e in events)
    assert {"retatrutide", "orforglipron"} & {x for e in events for x in e.structured_entities}
    assert all(e.url.startswith("https://euclinicaltrials.eu/ctis-public/view/20") for e in events)
    assert all(e.publisher and "CTIS" in e.publisher and e.extra["registry"] == "EU CTIS" for e in events)
    kinds = {e.extra["kind"] for e in events}
    assert {"milestone_authorised", "milestone_started", "milestone_ended"} <= kinds
    assert len({e.event_id for e in events}) == len(events)
    assert adapter.to_events(records[0], nctx) == adapter.to_events(records[0], nctx)  # pure

    # SYNTHETIC change: edit the stored snapshot so the real payload now looks "changed"
    ct = records[0].payload["snapshot"]["trial_id"]
    state[ct]["overall_status"] = "Authorised, recruitment pending"
    state[ct]["enrollment"] = 1
    ctx.store.save_state("ctis/obesity.json", state)
    (change,) = list(adapter.fetch(ctx))
    assert change.kind == "ctis_change" and change.payload["changes"][0]["field"] == "overall_status"
    (ev,) = adapter.to_events(change, nctx)
    assert "status Authorised, recruitment pending →" in ev.title and "enrollment 1 →" in ev.summary
    assert ev.extra["kind"] == "change" and ev.event_date <= NOW.date()


def test_relevance_and_condition_filter(ctx, obesity, linker) -> None:
    adapter = Ctis()
    lilly = {"lead_sponsor": "Eli Lilly & Co.", "lead_sponsor_class": "INDUSTRY", "interventions": ["LY3437943"],
             "title": "A study of retatrutide", "conditions": "Obesity"}
    hospital = {"lead_sponsor": "Example University Hospital", "lead_sponsor_class": "OTHER",
                "interventions": ["Wegovy 2.4 mg"], "title": "Semaglutide in arthritis", "conditions": "Arthritis"}
    other_co = {"lead_sponsor": "Example Biotech AB", "lead_sponsor_class": "INDUSTRY",
                "interventions": ["semaglutide depot"], "title": "x", "conditions": "Type 2 diabetes"}
    unrelated = dict(other_co, interventions=["aspirin"])
    assert adapter.relevant(lilly, linker, []) and adapter.relevant(other_co, linker, [])
    assert not adapter.relevant(hospital, linker, []) and not adapter.relevant(unrelated, linker, [])
    assert adapter.relevant(lilly, linker, ["obes"]) and not adapter.relevant(other_co, linker, ["obes"])


def test_size_guard_and_missing_config(ctx, obesity, tmp_path, fixtures_dir) -> None:
    class Huge:  # SYNTHETIC response: a query that matches far too many trials
        request_count = 0

        def post_json(self, url, body, **kw):
            from event_radar.net import Response
            payload = {"pagination": {"totalRecords": 99999, "totalPages": 1000, "nextPage": True}, "data": []}
            return Response(url, 200, json.dumps(payload).encode())

    ctx.client = Huge()  # type: ignore[assignment]
    with pytest.raises(RuntimeError, match="size guard"):
        list(Ctis().fetch(ctx))
    assert ctx.store.load_state("ctis/obesity.json", {}) == {}
    ctx.market = obesity.model_copy(update={"ctis_query": {}})
    with pytest.raises(SourceSkipped):
        list(Ctis().fetch(ctx))


def test_post_json_obeys_robots_and_no_network(monkeypatch) -> None:
    class Resp:
        def __init__(self, status: int, body: bytes) -> None:
            self.status_code, self.content, self.headers = status, body, {}
            self.text = body.decode("latin-1")  # what `requests` does for text/plain without a charset

    class Session:
        def __init__(self, robots: bytes) -> None:
            self.robots, self.posts = robots, []

        def get(self, url, headers=None, timeout=None):
            return Resp(200, self.robots)

        def post(self, url, data=None, headers=None, timeout=None):
            self.posts.append((url, data, headers))
            return Resp(200, b'{"ok": true}')

    monkeypatch.delenv("RADAR_NO_NETWORK", raising=False)
    s = Session(b"User-agent: *\n\nDisallow: /api/\n")
    c = PoliteClient(session=s, sleep=lambda _: None, user_agent="event-radar/0.1 (test)")
    with pytest.raises(RobotsDisallowed):
        c.post_json("https://x.test/api/search", {"a": 1})
    assert s.posts == []
    r = c.post_json("https://x.test/open/search", {"b": 2, "a": 1})
    assert r.ok and r.json() == {"ok": True}
    assert s.posts[0][1] == b'{"a": 1, "b": 2}' and s.posts[0][2]["User-Agent"] == "event-radar/0.1 (test)"
    monkeypatch.setenv("RADAR_NO_NETWORK", "1")
    with pytest.raises(Exception, match="RADAR_NO_NETWORK"):
        c.post_json("https://x.test/open/search", {})


def test_robots_bom_does_not_hide_the_first_group(fixtures_dir, monkeypatch) -> None:
    """trialsearch.who.int: BOM + ``Disallow: /``. Decoded as ISO-8859-1 the BOM used to turn
    the first ``User-agent`` line into junk, so the file looked empty and everything was allowed."""
    raw = (fixtures_dir / "misc" / "robots_trialsearch_who_int.txt").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    for text in (raw.decode("latin-1"), raw.decode("utf-8")):
        assert not RobotsRules(text).allowed("event-radar/0.1", "https://trialsearch.who.int/Trial2.aspx?TrialID=x")
