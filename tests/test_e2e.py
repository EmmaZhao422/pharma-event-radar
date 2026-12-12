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
              "data/eventstudy.json", "data/sources.json", "data/quality.json", "data/brief.json", ".nojekyll"):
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


def test_event_study_runs_on_labeled_synthetic_prices(demo) -> None:
    root, _ = demo
    es = load(root, "eventstudy.json")
    assert es["status"]["available"] and es["status"]["synthetic_prices"] is True
    assert es["status"]["n_subject"] > 10 and es["status"]["n_rival"] > es["status"]["n_subject"]
    assert {r["window"] for r in es["events"]} == {"[-1,+1]", "[+0,+5]"}
    assert {"subject_all", "rival_spillover"} <= {r["sample"] for r in es["summary"]}
    assert es["paths"]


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


def test_second_market_runs_without_code_changes(tmp_path, repo_root) -> None:
    args = ["--offline", "--market", "alzheimers", "--data-dir", str(tmp_path / "data"),
            "--site-out", str(tmp_path / "site"), "--markets-dir", str(repo_root / "markets"),
            "--fixtures", str(repo_root / "tests" / "fixtures"), "--gold-dir", str(repo_root / "gold")]
    assert main(["run-all", *args]) == 0
    meta = json.loads((tmp_path / "site" / "data" / "meta.json").read_text())
    assert meta["market"]["id"] == "alzheimers" and "donanemab" in {e["id"] for e in meta["entities"]}
