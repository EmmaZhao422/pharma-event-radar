"""End-to-end: the offline demo (`radar run-all --offline`) on tests/fixtures."""

from __future__ import annotations

import gzip
import json
import sqlite3

import pytest

from event_radar.cli import main

pytestmark = pytest.mark.e2e


@pytest.fixture(scope="module")
def demo(tmp_path_factory, repo_root):
    root = tmp_path_factory.mktemp("demo")
    args = ["--offline", "--data-dir", str(root / "data"), "--site-out", str(root / "site"),
            "--markets-dir", str(repo_root / "markets"), "--fixtures", str(repo_root / "tests" / "fixtures"),
            "--gold-dir", str(repo_root / "gold")]
    assert main(["run-all", *args]) == 0
    return root, args


def load(root, name):
    text = (root / "site" / "data" / name).read_text("utf-8")
    assert "NaN" not in text and "Infinity" not in text
    return json.loads(text)


def test_site_files_exist(demo) -> None:
    root, _ = demo
    for f in ("index.html", "app.js", "style.css", "feed.xml", "feed.json", "brief/latest.md", "brief/latest.html",
              "data/meta.json", "data/events.json", "data/clusters.json", "data/signals.json",
              "data/eventstudy.json", "data/sources.json", "data/quality.json", "data/brief.json", "data/rules.json",
              ".nojekyll"):
        assert (root / "site" / f).exists(), f


def test_events_are_enriched(demo) -> None:
    root, _ = demo
    meta, events = load(root, "meta.json"), load(root, "events.json")["events"]
    assert meta["demo"] is True and meta["schema_version"] == "1.0" and meta["market"]["id"] == "obesity"
    assert "prices" in meta["synthetic_components"]  # the demo says so itself
    assert len(events) > 80
    assert len({e["source_id"] for e in events}) >= 10
    assert len({e["type"] for e in events}) >= 6
    assert all(e["importance"] is not None and 0 <= e["importance"] <= 100 for e in events)
    assert all(e["url"].startswith("http") for e in events)
    assert any(e["polarity"] and e["entities"] for e in events)
    assert any(e["cluster_size"] > 1 for e in events)
    assert sum(e["is_canonical"] for e in events) == meta["counts"]["stories"]
    assert not any(e["synthetic"] for e in events)  # every demo *event* is a real record


def test_signals_from_real_faers_counts(demo) -> None:
    root, _ = demo
    sig = load(root, "signals.json")
    assert sig["meta"]["available"] and sig["meta"]["faers_version"] == "2026-10-28" and not sig["meta"]["synthetic"]
    assert sig["meta"]["caveats"]
    pairs = {(p["drug"], p["reaction"]): p for p in sig["pairs"]}
    gastro = pairs[("semaglutide", "IMPAIRED GASTRIC EMPTYING")]
    assert gastro["signal"] and gastro["ic025"] > 3 and gastro["ror_lo"] > 50 and gastro["on_watchlist"]
    # report counts are internally consistent: a <= n_drug, a <= n_reaction <= n_total
    assert all(p["a"] <= p["n_drug"] and p["a"] <= p["n_reaction"] <= p["n_total"] for p in sig["pairs"])
    assert "semaglutide|PANCREATITIS" in sig["quarterly"]
    assert len(sig["quarterly"]["semaglutide|PANCREATITIS"]) >= 20


def test_signal_sensitivity_analyses_from_real_counts(demo) -> None:
    """Negative-control calibration and class-excluded background (review round 1)."""
    root, _ = demo
    sig = load(root, "signals.json")
    meta = sig["meta"]
    assert "100-fold risk" in meta["caveats"][0] and "medical advice" in meta["caveats"][0]
    assert "not a risk" in meta["table_note"] and "medical advice" in meta["table_note"]
    nc = meta["negative_controls"]["per_drug"]["semaglutide"]
    assert nc["n_controls"] >= 15 and 0.5 < nc["median_ror"] < 2 and nc["tau"] > 0
    assert 0 <= nc["n_screen_positive"] <= nc["n_controls"]
    cb = meta["class_background"]
    assert cb["n_class_reports"] == 315323 and "semaglutide" in cb["members"]
    pairs = {(p["drug"], p["reaction"]): p for p in sig["pairs"]}
    ige = pairs[("semaglutide", "IMPAIRED GASTRIC EMPTYING")]
    # by hand from the fixture counts: a = 4548, n_drug = 111174, n_R = 10268, N = 12437931,
    # class: n_C = 315323, a_C = 5766 -> c = 10268-5766 = 4502, d = 12437931-315323-4502 = 12118106
    # ROR = (4548/106626) / (4502/12118106) = 114.81
    assert ige["a_class"] == 5766
    assert abs(ige["ror_noclass"] - (4548 / 106626) / (4502 / 12118106)) < 1e-9 and 114.7 < ige["ror_noclass"] < 114.9
    assert ige["ror_noclass"] > ige["ror"]  # removing the class from the background unmasks the pair
    assert ige["ror_cal_lo"] < ige["ror_cal"] < ige["ror_cal_hi"]
    assert ige["ror_cal_hi"] / ige["ror_cal_lo"] > ige["ror_hi"] / ige["ror_lo"]  # calibration widens the interval
    assert abs(ige["ror_cal"] - ige["ror"] / nc["median_ror"]) < 1e-6 * ige["ror"]
    assert all("cp_q_value" in p and "caveat" in p for p in sig["pairs"])
    controls = [p for p in sig["pairs"] if p["is_negative_control"]]
    assert all("negative-control" in p["caveat"] for p in controls)


def test_event_study_runs_on_labeled_synthetic_prices(demo) -> None:
    root, _ = demo
    es = load(root, "eventstudy.json")
    assert es["status"]["available"] and es["status"]["synthetic_prices"] is True
    assert es["status"]["n_subject"] > 10 and es["status"]["n_rival"] > es["status"]["n_subject"]
    assert {r["window"] for r in es["events"]} == {"[-1,+1]", "[+0,+5]"}
    assert {"subject_all", "rival_spillover"} <= {r["sample"] for r in es["summary"]}
    assert es["paths"]
    # the pre-registered analysis travels with the page (additive key, docs/data_contract.md)
    res = es["results"]
    assert res["preregistration"]["commit"] == es["status"]["preregistration"]["commit"]
    assert {"raw_primary", "signed_primary"} <= set(res["by_type"]) and res["statements"]
    assert {"M1", "M2", "M3"} <= {r["model"] for r in es["summary"]}
    assert all({"ci_lo", "q_value", "inferential"} <= set(r) for r in res["by_type"]["raw_primary"])


def test_sources_health_and_quality(demo) -> None:
    root, _ = demo
    sources = {s["id"]: s for s in load(root, "sources.json")["sources"]}
    assert sources["openfda_drugsfda"]["health"]["ok"] and sources["openfda_drugsfda"]["n_events"] > 0
    assert sources["google_news"]["enabled"] is False and sources["google_news"]["status"] == "blocked"
    q = load(root, "quality.json")
    assert q["classifier"]["n_events"] > 80 and q["classifier"]["lf_coverage"]
    assert q["gold"]["n"] == 37 and q["gold"]["kappa"] is not None and q["gold"]["notes"]
    assert q["dedup"]["n_clusters"] <= q["dedup"]["n_events"]


def test_feeds_brief_and_database(demo) -> None:
    root, _ = demo
    feed = load(root, "../feed.json")
    assert feed["version"].endswith("1.1") and feed["items"]
    assert (root / "site" / "feed.xml").read_text("utf-8").count("<item>") == len(feed["items"])
    md = (root / "site" / "brief" / "latest.md").read_text("utf-8")
    assert "**What changed.**" in md and "## Safety signals" in md and "SYNTHETIC" in md
    con = sqlite3.connect(root / "data" / "derived" / "radar.sqlite")
    try:
        tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
        assert {"events", "event_entities", "event_polarity", "signals", "eventstudy"} <= tables
        assert con.execute("select count(*) from events").fetchone()[0] > 80
    finally:
        con.close()


def test_rerun_is_idempotent(demo) -> None:
    root, args = demo
    raw = sorted((root / "data" / "raw").rglob("*.jsonl.gz"))
    sizes = {p: p.stat().st_size for p in raw}
    events_file = root / "data" / "derived" / "events.jsonl.gz"
    before = gzip.decompress(events_file.read_bytes())
    assert main(["run-all", *args]) == 0
    assert {p: p.stat().st_size for p in sorted((root / "data" / "raw").rglob("*.jsonl.gz"))} == sizes
    assert gzip.decompress(events_file.read_bytes()) == before
    assert main(["build-site", *args]) == 0  # single stage re-run


@pytest.mark.parametrize(("market", "a_drug"), [("alzheimers", "donanemab"), ("migraine", "erenumab")])
def test_another_market_runs_without_code_changes(tmp_path, repo_root, market: str, a_drug: str) -> None:
    """A market file is all it takes -- also when the saved captures hold nothing for it."""
    args = ["--offline", "--market", market, "--data-dir", str(tmp_path / "data"),
            "--site-out", str(tmp_path / "site"), "--markets-dir", str(repo_root / "markets"),
            "--fixtures", str(repo_root / "tests" / "fixtures"), "--gold-dir", str(repo_root / "gold")]
    assert main(["run-all", *args]) == 0  # including build-site with zero events (it used to crash)
    meta = json.loads((tmp_path / "site" / "data" / "meta.json").read_text())
    assert meta["market"]["id"] == market and a_drug in {e["id"] for e in meta["entities"]}
    events = json.loads((tmp_path / "site" / "data" / "events.json").read_text())["events"]
    # answers to the obesity market's keyword queries are not replayed into another market
    assert not [e["title"] for e in events if e["source_id"] in ("europepmc", "pubmed", "sec_fts", "ctis", "ctgov")]
    assert not [e["title"] for e in events if "semaglutide" in e["title"].lower() or "tirzepatide" in e["title"].lower()]
    sig = json.loads((tmp_path / "site" / "data" / "signals.json").read_text())["meta"]
    assert sig["available"] or "no usable count for this market" in sig["reason"]


def test_events_query_command(demo, capsys) -> None:
    """`radar events` answers "what happened to X between two dates" from stored events."""
    root, _ = demo
    base = ["events", "--data-dir", str(root / "data")]
    assert main([*base, "--entity", "Semaglutide", "--from", "2026-01-01", "--format", "json", "--limit", "200"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows and all(r["date"] >= "2026-01-01" and r["url"].startswith("http") for r in rows)
    assert [r["date"] for r in rows] == sorted((r["date"] for r in rows), reverse=True)
    assert main([*base, "--entity", "semaglutide", "--type", "recall", "--format", "tsv"]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[0].startswith("date\ttype") and all(ln.split("\t")[1] == "recall" for ln in lines[1:])
    assert main([*base, "--grep", "no such words anywhere zzz"]) == 0
    assert "0 stories" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main([*base, "--entity", "not-a-drug"])


def test_skip_keeps_the_committed_event_study_when_prices_are_absent(demo, tmp_path) -> None:
    """The site workflow has no prices: it must publish the event study as committed, not delete it."""
    import shutil

    root, _ = demo
    data = tmp_path / "data"
    shutil.copytree(root / "data", data)
    shutil.rmtree(data / "prices", ignore_errors=True)
    before = (data / "derived" / "eventstudy_events.csv").read_bytes()
    args = ["run-all", "--data-dir", str(data), "--from-stage", "signals", "--site-out", str(tmp_path / "site"),
            "--now", "2026-12-12T12:00:00+00:00"]
    assert main([*args, "--skip", "eventstudy"]) == 0
    assert (data / "derived" / "eventstudy_events.csv").read_bytes() == before
    assert json.loads((tmp_path / "site" / "data" / "eventstudy.json").read_text("utf-8"))["status"]["available"]
    # without --skip the stage runs, finds no prices and withdraws its outputs (the old site.yml behaviour)
    assert main(args) == 0
    assert not (data / "derived" / "eventstudy_events.csv").exists()


def test_round2_contract_additions(demo, repo_root) -> None:
    """Deep links, entity pages, "how was this classified" and "check it yourself" need these fields."""
    import re

    root, _ = demo
    meta, events = load(root, "meta.json"), load(root, "events.json")["events"]
    assert meta["repository"].startswith("https://github.com/")
    assert all(e["raw_uid"] and e["fetched_at"] for e in events)
    drugs = {e["id"]: e for e in meta["entities"] if e["type"] == "drug"}
    assert "Wegovy" in drugs["semaglutide"]["aliases"] and "in_faers" in drugs["semaglutide"]
    assert all("aliases" in e for e in meta["entities"])
    rules = load(root, "rules.json")
    assert [s["method"] for s in rules["decision_order"]] == ["structured", "rules", "model", "none"]
    assert rules["thresholds"] == {"rules": 0.6, "model": 0.8, "structured": 0.97}
    from event_radar.classify.lfs import LABELING_FUNCTIONS

    assert [r["name"] for r in rules["rules"]] == [lf.name for lf in LABELING_FUNCTIONS]
    for r in rules["rules"]:  # every rule's pattern was read from the rule object and is a valid expression
        assert r["votes_for"] and r["pattern"] and r["looks_at"] in ("title", "title and summary")
        re.compile(r["pattern"])
    # every rule name stored on an event is explained by the catalog
    assert {k for e in events for k in e["rule_votes"]} <= {r["name"] for r in rules["rules"]}
    rep = load(root, "signals.json")["meta"]["reproduce"]
    assert rep["endpoint"].endswith("/drug/event.json") and rep["window"].startswith("receivedate:[")
    assert "SEMAGLUTIDE" in rep["drug_clause"]["semaglutide"] and "api_key" not in json.dumps(rep)
    page = (root / "site" / "brief" / "latest.html").read_text("utf-8")
    assert 'href="../style.css"' in page and "../#event/" in page and "SYNTHETIC" in page
    # the front-end routes that these fields feed exist (a cheap guard against a half-reverted app.js)
    app = (root / "site" / "app.js").read_text("utf-8")
    for name in ("function pageEvent", "function pageEntity", "function pageSignal", "function downloadCsv",
                 "function explainHtml", "function syncUrl"):
        assert name in app, name
    html = (root / "site" / "index.html").read_text("utf-8")
    assert 'id="quick-q"' in html and 'href="#entity"' in html
    assert not re.search(r"""(?:src|href)=["']https?://(?!github\.com|emmazhao422\.github\.io)""", html)  # no CDN
