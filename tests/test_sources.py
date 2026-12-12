"""Source adapters against REAL payloads saved under tests/fixtures (see its README).

Anything synthetic in this file is labeled SYNTHETIC at the point of use.
"""

from __future__ import annotations

import copy
import json
from datetime import UTC, date, datetime

import pytest

from event_radar.net import ReplayClient
from event_radar.sources import (
    ALL_SOURCES,
    FetchContext,
    NormalizeContext,
    enabled_sources,
    source_by_id,
)
from event_radar.sources.ctgov import describe_change, diff_snapshots, snapshot
from event_radar.sources.edgar import exhibit_headline, filing_excerpt, item_types
from event_radar.sources.literature import parse_pubdate
from event_radar.sources.news import GoogleNews, publisher_tier
from event_radar.sources.prices import (
    ProviderBlocked,
    parse_stooq_csv,
    parse_tiingo,
    parse_yahoo_chart,
)
from event_radar.sources.rss import parse_feed
from event_radar.storage import DataStore
from event_radar.taxonomy import EventType, SourceTier

NOW = datetime(2026, 12, 12, 9, 30, tzinfo=UTC)


@pytest.fixture()
def ctx(tmp_path, obesity, linker, fixtures_dir) -> FetchContext:
    return FetchContext(client=ReplayClient(fixtures_dir, now=NOW), market=obesity, store=DataStore(tmp_path),
                        now=NOW, since=date(2024, 12, 1), linker=linker, offline=True)


@pytest.fixture()
def nctx(obesity, linker) -> NormalizeContext:
    return NormalizeContext(market=obesity, linker=linker)


def run(source_id: str, ctx: FetchContext, nctx: NormalizeContext):
    adapter = source_by_id(source_id)
    records = list(adapter.fetch(ctx))
    events = [e for r in records for e in adapter.to_events(r, nctx)]
    return adapter, records, events


def test_registry_is_consistent(obesity) -> None:
    ids = [c.id for c in ALL_SOURCES]
    assert len(ids) == len(set(ids)) >= 20
    for cls in ALL_SOURCES:
        assert cls.name and cls.status in {"live-tested", "fixture-tested", "untested-live", "blocked"}
        assert cls.license_note, cls.id
        if cls.status != "live-tested":
            assert cls.status_note, f"{cls.id} must explain why it is not live-tested"
    on = {a.id for a in enabled_sources(obesity)}
    assert {"openfda_drugsfda", "faers", "sec_edgar", "europepmc"} <= on
    assert not on & {"google_news", "gdelt", "pubmed"}


def test_every_record_carries_provenance(ctx, nctx) -> None:
    _, records, _ = run("openfda_enforcement", ctx, nctx)
    r = records[0]
    assert r.provenance.request_url.startswith("https://api.fda.gov/drug/enforcement.json")
    assert r.provenance.http_status == 200 and len(r.provenance.content_hash) == 64
    assert r.provenance.from_fixture and r.provenance.fetched_at == NOW
    assert len(r.record_hash) == 64 and r.market == "obesity"


# ----------------------------------------------------------------------------- openFDA


def test_drugsfda_known_applications_and_types(ctx, nctx) -> None:
    _, records, events = run("openfda_drugsfda", ctx, nctx)
    ids = {r.record_id for r in records}
    # guards against silently incomplete queries (openfda.* fields miss most applications)
    assert {"NDA218316-ORIG-1", "NDA220934-ORIG-1", "ANDA220314-ORIG-1"} <= ids
    by_app = {e.extra["application_number"] + ":" + e.title.split(" ")[2]: e for e in events}
    wegovy_pill = next(e for e in events if e.extra["application_number"] == "NDA218316" and "original" in e.title)
    assert wegovy_pill.event_date == date(2025, 12, 22)
    assert wegovy_pill.structured_type == EventType.REGULATORY_APPROVAL
    assert wegovy_pill.structured_entities == ["semaglutide"]
    foundayo = next(e for e in events if e.extra["application_number"] == "NDA220934" and "original" in e.title)
    assert foundayo.event_date == date(2026, 4, 1) and "Foundayo" in foundayo.title
    generic = next(e for e in events if e.extra["application_number"] == "ANDA220314")
    assert generic.extra["generic_entry"] and "tentative" in generic.title and generic.event_date == date(2026, 4, 7)
    assert any(e.structured_type == EventType.LABEL_CHANGE for e in events)
    assert all(e.event_date >= date(2024, 12, 1) for e in events) and by_app


def test_generic_approval_is_negative_for_originator(ctx, nctx, obesity, linker) -> None:
    from event_radar.classify import assign_polarity
    from event_radar.entities import merge_mentions
    from event_radar.schema import Classification

    _, _, events = run("openfda_drugsfda", ctx, nctx)
    ev = next(e for e in events if e.extra.get("generic_entry"))
    ev.entities = merge_mentions(linker.link(ev.title, ev.summary))
    ev.classification = Classification(event_type=EventType.REGULATORY_APPROVAL, confidence=1, method="structured")
    pol = {p.entity_id: int(p.polarity) for p in assign_polarity(ev, obesity)}
    assert pol["semaglutide"] == -1 and pol["novo_nordisk"] == -1


def test_enforcement_recall(ctx, nctx) -> None:
    _, records, events = run("openfda_enforcement", ctx, nctx)
    ev = next(e for e in events if e.extra["recall_number"] == "D-0140-2027")
    assert ev.structured_type == EventType.RECALL and ev.event_date == date(2026, 10, 19)
    assert "Victory Medical Center Pharmacy" in ev.title and "Lack of Processing Controls" in ev.summary
    assert ev.extra["materiality"] == 0.5 and not ev.extra["sponsor_is_recalling_firm"]
    assert all("address_1" not in r.payload for r in records)


def test_shortages_grouped_per_update(ctx, nctx) -> None:
    _, records, events = run("openfda_shortages", ctx, nctx)
    assert len(records) == 1 and len(records[0].payload["presentations"]) == 3
    ev = events[0]
    assert ev.structured_type == EventType.SHORTAGE_SUPPLY and ev.event_date == date(2026, 6, 4)
    assert "To Be Discontinued" in ev.title and set(ev.structured_entities) == {"semaglutide", "novo_nordisk"}


def test_label_versions_skip_repackagers(ctx, nctx) -> None:
    _, records, events = run("openfda_label", ctx, nctx)
    assert records and all(r.kind == "spl_label" for r in records)
    makers = {(r.payload["manufacturer_name"] or [""])[0] for r in records}
    assert "A-S Medication Solutions" in makers  # a repackager is in the real payload ...
    assert all("A-S Medication" not in e.title for e in events)  # ... and produces no event
    for e in events:
        assert e.structured_type == EventType.LABEL_CHANGE and "eli_lilly" in e.structured_entities


def test_faers_counts_snapshot_and_skip_when_unchanged(ctx, nctx) -> None:
    adapter, records, events = run("faers", ctx, nctx)
    assert events == [] and adapter.kind == "dataset"
    kinds = {r.kind for r in records}
    assert kinds == {"faers_all_dates", "faers_bg_reactions", "faers_drug_dates", "faers_drug_reactions",
                     "faers_pair_dates", "faers_reaction_dates", "faers_class_dates", "faers_class_pair_dates"}
    assert {r.payload["last_updated"] for r in records} == {"2026-10-28"}
    sema = next(r for r in records if r.kind == "faers_drug_reactions" and r.payload["drug"] == "semaglutide")
    assert sema.payload["results"][0]["term"] == "NAUSEA"
    assert list(adapter.fetch(ctx)) == []  # same FAERS version already stored -> one request, no records


# ----------------------------------------------------------------------------- feeds


def test_rss_parser_on_real_feeds(fixtures_dir) -> None:
    fda = parse_feed((fixtures_dir / "rss" / "fda_press.xml").read_bytes())
    assert len(fda) == 20 and fda[0].title.startswith("FDA Approves")
    assert fda[0].published is not None and fda[0].published.tzinfo is not None
    stat = parse_feed((fixtures_dir / "rss" / "statnews.xml").read_bytes())
    assert stat and "<" not in stat[0].description and stat[0].categories
    with pytest.raises(ValueError):
        parse_feed(b"<!doctype html><html><body>Just a moment...</body>")


def test_atom_feed_is_supported() -> None:
    atom = (b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><title>T</title>'
            b'<link rel="alternate" href="https://x.test/a"/><id>urn:1</id><updated>2026-12-01T10:00:00Z</updated>'
            b"<summary>S</summary></entry></feed>")  # SYNTHETIC minimal Atom document
    (item,) = parse_feed(atom)
    assert (item.title, item.link, item.guid, item.description) == ("T", "https://x.test/a", "urn:1", "S")
    assert item.published == datetime(2026, 12, 1, 10, tzinfo=UTC)


def test_feed_adapters_keep_only_market_items(ctx, nctx) -> None:
    for sid in ("fda_press", "fda_medwatch", "fda_recalls", "ema_news"):
        adapter, records, events = run(sid, ctx, nctx)
        assert records and not adapter.copyrighted, sid
        assert len(events) < len(records), sid  # public-domain feeds: everything is stored, events are filtered
    for sid in ("statnews", "biopharmadive", "drugscom_approvals", "prnewswire_pharma"):
        adapter, records, events = run(sid, ctx, nctx)
        assert adapter.copyrighted and records and events, sid
        # copyrighted feeds: off-topic items are not stored at all, and the stored excerpt is short
        assert all(ctx.linker.is_relevant(r.payload["title"], r.payload["description"]) for r in records), sid
        assert max(len(r.payload["description"]) for r in records) <= adapter.PRESS_EXCERPT_CHARS, sid
        assert max(len(e.summary) for e in events) <= adapter.PRESS_EXCERPT_CHARS, sid
        assert len(events) <= len(records), sid
    stat_feed = parse_feed((ctx.client.dir / "rss" / "statnews.xml").read_bytes())
    _, stat_records, _ = run("statnews", ctx, nctx)
    assert len(stat_records) < len(stat_feed)  # most of a general feed is off-topic and is dropped
    _, _, events = run("drugscom_approvals", ctx, nctx)
    foundayo = [e for e in events if "Foundayo" in e.title]
    assert foundayo and foundayo[0].source_tier == SourceTier.TRADE_PRESS
    _, _, pr = run("prnewswire_pharma", ctx, nctx)
    assert all("aprueba" not in e.title for e in pr)  # translated duplicates are dropped


def test_google_news_parser_and_policy(ctx, nctx) -> None:
    assert GoogleNews.status == "blocked" and not GoogleNews.enabled_by_default
    _, records, events = run("google_news", ctx, nctx)  # replayed from a real capture; never fetched live
    assert len(records) >= 20 and events
    for e in events:
        assert e.publisher and not e.title.endswith(e.publisher)
    assert publisher_tier("Reuters") == SourceTier.TRADE_PRESS
    assert publisher_tier("PR Newswire") == SourceTier.COMPANY_PR
    assert publisher_tier("Some Blog") == SourceTier.AGGREGATOR


# ----------------------------------------------------------------------------- SEC


def test_item_types_mapping() -> None:
    assert item_types("2.02,9.01")[1] == EventType.FINANCIAL_GUIDANCE
    assert item_types("1.01,2.03,9.01")[1] == EventType.DEAL_LICENSING_MNA
    assert item_types("8.01,9.01") == (["Other Events", "Financial Statements and Exhibits"], None)
    assert item_types("5.02")[1] == EventType.OTHER
    assert item_types("5.02,7.01")[1] is None  # Reg FD text decides
    assert item_types("") == ([], None)


def test_filing_excerpt_and_headline_on_real_documents(fixtures_dir) -> None:
    doc = (fixtures_dir / "sec" / "sec_lilly_8k_20261207.htm").read_text("utf-8", "replace")
    ex = filing_excerpt(doc)
    assert ex.startswith("Item 8.01") and "quarterly cash dividend" in ex and len(ex) <= 1200
    assert "SIGNATURE" not in ex
    headline, lead = exhibit_headline((fixtures_dir / "sec" / "sec_fts_exhibit_crbp.htm").read_text("utf-8", "replace"))
    assert len(headline.split()) >= 5 and lead


def test_sec_submissions_events(ctx, nctx) -> None:
    _, records, events = run("sec_edgar", ctx, nctx)
    assert {r.payload["company_id"] for r in records} == {"eli_lilly", "viking"}
    assert all(r.payload["form"] in {"8-K", "8-K/A"} for r in records)
    # Lilly's 8-K of 2026-12-07 is a dividend announcement: stored raw, but not a market event
    assert any(r.record_id == "0000059478-26-000127" for r in records)
    assert not any(e.extra["accession"] == "0000059478-26-000127" for e in events)
    earnings = next(e for e in events if e.extra["accession"] == "0000059478-26-000104")
    assert earnings.title.startswith("Eli Lilly 8-K (Item 2.02,9.01)")
    assert earnings.structured_type == EventType.FINANCIAL_GUIDANCE and earnings.extra["is_earnings"]
    assert earnings.published_at == datetime(2026, 10, 29, 11, 3, 30, tzinfo=UTC)
    assert earnings.event_date == date(2026, 10, 29) and earnings.structured_entities == ["eli_lilly"]
    assert earnings.source_tier == SourceTier.COMPANY_FILING
    assert any(e.structured_entities == ["viking"] for e in events)  # pure-play issuer: all 8-Ks kept
    # second run: everything is already in the seen-index, so no documents are downloaded again
    ctx.store.append_raw("sec_edgar", records, NOW.date())
    before = ctx.client.request_count
    assert list(source_by_id("sec_edgar").fetch(ctx)) == []
    assert ctx.client.request_count - before <= len(ctx.market.companies)


def test_sec_full_text_search(ctx, nctx) -> None:
    _, records, events = run("sec_fts", ctx, nctx)
    assert records and all(r.kind == "edgar_fts_filing" for r in records)
    assert all("0000059478" not in r.payload["ciks"] for r in records)  # market companies come from sec_edgar
    assert all(e.source_tier == SourceTier.COMPANY_FILING and "(CIK" not in e.title for e in events)


def test_nasdaq_nordic_filters_housekeeping(ctx, nctx) -> None:
    _, records, events = run("nasdaq_nordic", ctx, nctx)
    cats = {r.payload["cnsCategory"] for r in records}
    assert "Changes in company's own shares" in cats
    assert all(e.extra["cns_category"] != "Changes in company's own shares" for e in events)
    pill = next(e for e in events if "Ozempic® pill" in e.title)
    assert pill.extra["inside_information"] and pill.structured_entities == ["novo_nordisk"]
    # released 2026-12-03 00:07 CET = 2026-12-02 18:07 New York: after the US close
    assert pill.event_date == date(2026, 12, 2) and pill.published_at.utcoffset().total_seconds() == 3600


# ----------------------------------------------------------------------------- registries and literature


def test_ctgov_snapshot_baseline_and_diff(ctx, nctx, fixtures_dir) -> None:
    adapter, records, _events = run("ctgov", ctx, nctx)
    assert adapter.status == "blocked"  # live fetch is disallowed by robots.txt; this replays a real capture
    assert records and all(r.kind == "ctgov_baseline" for r in records)
    assert all(r.payload["snapshot"]["lead_sponsor"] for r in records)
    assert not any("Istanbul" in (r.payload["snapshot"]["lead_sponsor"] or "") for r in records)  # non-industry
    state = ctx.store.load_state("ctgov/obesity.json")
    assert set(state) >= {r.payload["snapshot"]["nct_id"] for r in records}
    assert list(adapter.fetch(ctx)) == []  # nothing changed -> no new records

    # SYNTHETIC change: edit the stored snapshot so the real payload now looks "changed"
    nct = records[0].payload["snapshot"]["nct_id"]
    state[nct]["overall_status"] = "RECRUITING"
    state[nct]["enrollment"] = 1
    ctx.store.save_state("ctgov/obesity.json", state)
    (change,) = list(adapter.fetch(ctx))
    assert change.kind == "ctgov_change" and change.payload["changes"][0]["field"] == "overall_status"
    (ev,) = adapter.to_events(change, nctx)
    assert ev.structured_type == EventType.TRIAL_STATUS_CHANGE and "status RECRUITING →" in ev.title
    assert "eli_lilly" in ev.structured_entities and "orforglipron" in ev.structured_entities


def test_ctgov_snapshot_and_diff_units(fixtures_dir) -> None:
    study = json.loads((fixtures_dir / "ctgov" / "ctgov_v2_full_study.json").read_text())["studies"][0]
    snap = snapshot(study)
    assert snap["nct_id"] == "NCT07924618" and snap["overall_status"] == "RECRUITING"
    assert snap["enrollment"] == 40 and snap["first_posted"] == "2026-11-09" and snap["lead_sponsor_class"] == "OTHER"
    new = copy.deepcopy(snap)  # SYNTHETIC modifications below
    new.update(primary_completion_date="2028-01-01", overall_status="TERMINATED", why_stopped="business decision")
    changes = diff_snapshots(snap, new)
    assert [c["field"] for c in changes] == ["overall_status", "why_stopped", "primary_completion_date"]
    assert "delayed" in describe_change(changes[2]) and diff_snapshots(snap, snap) == []


def test_europepmc_and_pubmed(ctx, nctx) -> None:
    _, records, events = run("europepmc", ctx, nctx)
    assert len(records) == 3 and len(events) == 3
    assert events[0].structured_type == EventType.SCIENTIFIC_PUBLICATION and events[0].url.startswith("https://pubmed.")
    adapter, records, events = run("pubmed", ctx, nctx)
    assert adapter.status == "blocked" and not adapter.enabled_by_default
    assert [r.record_id for r in records] == ["43158394"]
    assert events[0].event_date == date(2026, 12, 9) and events[0].source_tier == SourceTier.JOURNAL
    assert parse_pubdate("2026 Dec 9") == date(2026, 12, 9) and parse_pubdate("2026 Dec") == date(2026, 12, 1)
    assert parse_pubdate("2026/12/09 00:00") == date(2026, 12, 9) and parse_pubdate("n/a") is None


def test_federal_register(ctx, nctx) -> None:
    _, records, events = run("federal_register", ctx, nctx)
    assert len(records) == 3
    rule = next(e for e in events if e.extra["document_number"] == "2026-22792")
    assert rule.title.startswith("Rule: Medicare Drug Price Negotiation Program") and rule.event_date == date(2026, 11, 9)
    assert rule.source_tier == SourceTier.REGULATOR and "Centers for Medicare" in rule.publisher


# ----------------------------------------------------------------------------- prices


def test_yahoo_chart_parser_on_real_shaped_payload(fixtures_dir) -> None:
    # structure of a real response; the price values are SYNTHETIC (see the file's _fixture_note)
    payload = json.loads((fixtures_dir / "prices" / "yahoo_chart_lly.json").read_text())
    assert "SYNTHETIC" in payload["_fixture_note"]
    df = parse_yahoo_chart(payload)
    assert len(df) == 21 and list(df.columns) == ["open", "high", "low", "close", "adj_close", "volume"]
    assert df.index.is_monotonic_increasing and df["close"].between(1000, 2000).all()
    assert (df["high"] >= df["low"]).all()
    assert str(df.index[-1].date()) == "2026-12-10" or df.index[-1].year == 2026
    with pytest.raises(ValueError):
        parse_yahoo_chart({"chart": {"error": {"code": "Not Found"}, "result": None}})


def test_stooq_browser_check_is_reported_as_blocked(fixtures_dir) -> None:
    with pytest.raises(ProviderBlocked):
        parse_stooq_csv((fixtures_dir / "prices" / "stooq_blocked_page.html").read_text())
    ok = parse_stooq_csv("Date,Open,High,Low,Close,Volume\n2026-12-01,1,2,0.5,1.5,100\n")  # SYNTHETIC row
    assert ok["close"].iloc[0] == 1.5


def test_tiingo_parser_shape() -> None:
    # SYNTHETIC payload in the documented Tiingo end-of-day shape (no API key was available)
    df = parse_tiingo([{"date": "2026-12-01T00:00:00.000Z", "close": 10.0, "adjClose": 9.5, "open": 9, "high": 11,
                        "low": 8, "volume": 1000}])
    assert df["adj_close"].iloc[0] == 9.5 and str(df.index[0].date()) == "2026-12-01"


def test_prices_adapter_without_any_provider_is_skipped_not_failed(ctx, monkeypatch) -> None:
    from event_radar.sources import SourceSkipped

    monkeypatch.delenv("TIINGO_API_KEY", raising=False)
    monkeypatch.setenv("RADAR_PRICE_PROVIDERS", "tiingo,stooq")
    with pytest.raises(SourceSkipped, match="no price provider available"):
        list(source_by_id("prices").fetch(ctx))


def test_first_sentence_skips_abbreviations() -> None:
    from event_radar.textutil import first_sentence, html_to_text, is_after_close, looks_english

    text = "On August 19, 2025, Viking Therapeutics, Inc. issued a press release on its U.S. trial. More follows."
    assert first_sentence(text, 200) == "On August 19, 2025, Viking Therapeutics, Inc. issued a press release on its U.S. trial."
    assert html_to_text("<p>a&amp;b</p><script>x()</script><p>c</p>", keep_lines=True) == "a&b\nc"
    assert looks_english("FDA approves the first oral GLP-1") and not looks_english("La FDA aprueba una pastilla de Lilly")
    assert is_after_close(datetime(2026, 12, 2, 23, 7, tzinfo=UTC)) and not is_after_close(datetime(2026, 12, 2, 15, 0, tzinfo=UTC))
