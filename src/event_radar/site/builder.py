"""Static site builder: JSON data files (the contract in docs/data_contract.md),
RSS/JSON feeds, a SQLite database and the bundled front-end.

The front-end only reads ``data/*.json``; restyling it never requires touching Python.
"""

from __future__ import annotations

import contextlib
import html
import json
import math
import shutil
import sqlite3
from datetime import UTC, datetime
from email.utils import format_datetime
from importlib import resources
from pathlib import Path
from typing import Any

import pandas as pd

from ..pipeline import Settings
from ..schema import Event
from ..sources import ALL_SOURCES
from ..taxonomy import EVENT_TYPES, TIER_LABELS, SourceTier

SCHEMA_VERSION = "1.0"
DISCLAIMER = ("Research prototype built from public data. Not medical advice, not investment advice. "
              "Automated labels can be wrong; always follow the source links.")


def clean(obj: Any) -> Any:
    """Make an object strictly JSON-serializable (NaN/inf -> null, numpy -> python)."""
    if isinstance(obj, dict):
        return {str(k): clean(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [clean(v) for v in obj]
    if hasattr(obj, "item") and not isinstance(obj, str | bytes):
        with contextlib.suppress(AttributeError, ValueError):
            obj = obj.item()
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, datetime | pd.Timestamp):
        return obj.isoformat()
    if hasattr(obj, "isoformat"):
        return obj.isoformat()
    if obj is pd.NA or obj is pd.NaT:
        return None
    return obj


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(clean(obj), ensure_ascii=False, separators=(",", ":"), allow_nan=False), "utf-8")


def event_record(ev: Event) -> dict[str, Any]:
    c = ev.classification
    return {
        "id": ev.event_id, "date": ev.event_date.isoformat(),
        "published_at": ev.published_at.isoformat() if ev.published_at else None,
        "title": ev.title, "summary": ev.summary, "url": ev.url, "publisher": ev.publisher,
        "source_id": ev.source_id, "tier": int(ev.source_tier), "tier_label": TIER_LABELS[SourceTier(ev.source_tier)],
        "type": c.event_type.value, "type_confidence": c.confidence, "type_method": c.method,
        "rule_votes": c.rule_votes, "model_probs": c.model_probs,
        "entities": [{"id": m.entity_id, "name": m.name, "type": m.entity_type, "via": m.via} for m in ev.entities],
        "polarity": [{"entity_id": p.entity_id, "role": p.role, "polarity": int(p.polarity), "basis": p.basis}
                     for p in ev.polarity],
        "cluster_id": ev.cluster_id, "is_canonical": ev.is_canonical, "cluster_size": ev.cluster_size,
        "importance": ev.importance.score if ev.importance else None,
        "importance_components": ev.importance.components if ev.importance else {},
        "importance_weights": ev.importance.weights if ev.importance else {},
        "synthetic": ev.synthetic,
    }


def _records(path: Path) -> list[dict[str, Any]]:
    if not path.exists() or path.stat().st_size < 5:
        return []
    return pd.read_csv(path).to_dict("records")


def build_feeds(out: Path, events: list[Event], market_name: str, base_url: str, now: datetime) -> None:
    top = sorted((e for e in events if e.is_canonical), key=lambda e: (e.event_date, e.importance.score if e.importance else 0),
                 reverse=True)[:100]
    items = []
    for e in top:
        when = e.published_at or datetime(e.event_date.year, e.event_date.month, e.event_date.day, 12, tzinfo=UTC)
        desc = f"[{e.classification.event_type.value}] {e.summary}"
        items.append(
            f"<item><title>{html.escape(e.title)}</title><link>{html.escape(e.url)}</link>"
            f"<guid isPermaLink=\"false\">{e.event_id}</guid><pubDate>{format_datetime(when)}</pubDate>"
            f"<category>{e.classification.event_type.value}</category>"
            f"<description>{html.escape(desc)}</description></item>")
    rss = (f"<?xml version=\"1.0\" encoding=\"utf-8\"?><rss version=\"2.0\"><channel>"
           f"<title>{html.escape(market_name)} — Pharma Event Radar</title><link>{html.escape(base_url)}</link>"
           f"<description>Canonical market events, most recent first. {html.escape(DISCLAIMER)}</description>"
           f"<lastBuildDate>{format_datetime(now)}</lastBuildDate>{''.join(items)}</channel></rss>")
    (out / "feed.xml").write_text(rss, "utf-8")
    write_json(out / "feed.json", {
        "version": "https://jsonfeed.org/version/1.1", "title": f"{market_name} — Pharma Event Radar",
        "home_page_url": base_url, "feed_url": base_url.rstrip("/") + "/feed.json", "description": DISCLAIMER,
        "items": [{"id": e.event_id, "url": e.url, "title": e.title, "content_text": e.summary or e.title,
                   "date_published": (e.published_at or datetime(e.event_date.year, e.event_date.month,
                                                                e.event_date.day, 12, tzinfo=UTC)).isoformat(),
                   "tags": [e.classification.event_type.value, *sorted(e.entity_ids)]} for e in top]})


def build_sqlite(path: Path, events: list[Event], tables: dict[str, list[dict[str, Any]]]) -> None:
    """Queryable copy of the derived data (rebuilt from scratch on every run)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    con = sqlite3.connect(path)
    try:
        rows = []
        ent_rows, pol_rows = [], []
        for e in events:
            r = event_record(e)
            rows.append({k: (json.dumps(v) if isinstance(v, dict | list) else v) for k, v in r.items()
                         if k not in ("entities", "polarity")})
            ent_rows += [{"event_id": e.event_id, **m} for m in r["entities"]]
            pol_rows += [{"event_id": e.event_id, **p} for p in r["polarity"]]
        frames = {"events": rows, "event_entities": ent_rows, "event_polarity": pol_rows, **tables}
        for name, recs in frames.items():
            if recs:
                pd.DataFrame(clean(recs)).to_sql(name, con, index=False, if_exists="replace")
        con.execute("CREATE INDEX IF NOT EXISTS ix_events_date ON events(date)")
        con.commit()
    finally:
        con.close()


def publish_labeling(out: Path, root: Path) -> bool:
    """Copy the blind labeling page to ``<out>/label/`` (docs/labeling.md).

    Published: the page (``labeling/app/``), the served sheet (``labeling/sheet.json``:
    item ids and display fields only) and the aggregate status
    (``docs/human_eval/summary.json`` as ``label/human_eval.json``). Deliberately NOT
    published under ``label/``: anything with the pipeline's label of a sheet item.
    Returns False, and publishes nothing, when the repository has no ``labeling/`` folder.
    """
    src = root / "labeling"
    if not (src / "app" / "index.html").exists() or not (src / "sheet.json").exists():
        return False
    dest = out / "label"
    dest.mkdir(parents=True, exist_ok=True)
    for f in sorted((src / "app").iterdir()):
        if f.is_file():
            shutil.copy(f, dest / f.name)
    shutil.copy(src / "sheet.json", dest / "sheet.json")
    summary = root / "docs" / "human_eval" / "summary.json"
    (dest / "human_eval.json").write_text(
        summary.read_text("utf-8") if summary.exists() else '{"status": "none", "display": "No human labels yet"}\n',
        "utf-8")
    return True


def stage_build_site(s: Settings) -> dict[str, Any]:
    market, store = s.market(), s.store()
    out = s.site_out
    data = out / "data"
    if out.exists():
        shutil.rmtree(out)
    data.mkdir(parents=True)
    events = store.read_events()
    health = store.load_health()

    # ---- front-end assets
    static = resources.files("event_radar.site").joinpath("static")
    for item in static.iterdir():
        if item.is_file():
            (out / item.name).write_bytes(item.read_bytes())
    (out / ".nojekyll").write_text("", "utf-8")
    if not s.offline:  # the demo build has no held-out sheet of its own to label
        publish_labeling(out, s.gold_dir.resolve().parent)

    # ---- events / clusters
    recs = [event_record(e) for e in events]
    es_rows = _records(store.derived_dir / "eventstudy_events.csv")
    car: dict[str, dict[str, dict[str, Any]]] = {}
    for r in es_rows:
        if r.get("role") == "subject":
            car.setdefault(r["event_id"], {}).setdefault(r["symbol"], {})[r["window"]] = r["car"]
    for r in recs:
        r["car"] = car.get(r["id"])
    write_json(data / "events.json", {"schema_version": SCHEMA_VERSION, "events": recs})
    by_cluster: dict[str, list[Event]] = {}
    for e in events:
        if e.cluster_size > 1 and e.cluster_id:
            by_cluster.setdefault(e.cluster_id, []).append(e)
    clusters = []
    for cid, members in by_cluster.items():
        lead = next((m for m in members if m.is_canonical), members[0])
        clusters.append({
            "cluster_id": cid, "canonical_id": lead.event_id, "title": lead.title, "date": lead.event_date.isoformat(),
            "type": lead.classification.event_type.value, "size": len(members),
            "importance": lead.importance.score if lead.importance else None,
            "members": [{"id": m.event_id, "title": m.title, "publisher": m.publisher or m.source_id, "url": m.url,
                         "tier_label": TIER_LABELS[SourceTier(m.source_tier)], "date": m.event_date.isoformat(),
                         "is_canonical": m.is_canonical} for m in sorted(members, key=lambda m: int(m.source_tier))]})
    clusters.sort(key=lambda c: (c["date"], c["size"]), reverse=True)
    write_json(data / "clusters.json", {"schema_version": SCHEMA_VERSION, "clusters": clusters})

    # ---- signals
    sig_meta = store.read_json("signals_meta.json", {"available": False, "reason": "signals stage not run"})
    pairs = _records(store.derived_dir / "signals.csv")
    for p in pairs:
        p["drug_name"] = market.entity_name(str(p["drug"]))
    quarterly: dict[str, list[dict[str, Any]]] = {}
    for r in _records(store.derived_dir / "signals_quarterly.csv"):
        quarterly.setdefault(f"{r['drug']}|{r['reaction']}", []).append(
            {k: r[k] for k in ("quarter", "a", "n_drug", "ic", "ic025", "ic975", "cum_ic", "cum_ic025", "cum_ic975")})
    write_json(data / "signals.json", {"schema_version": SCHEMA_VERSION, "meta": sig_meta, "pairs": pairs,
                                       "quarterly": quarterly})

    # ---- event study
    es_status = store.read_json("eventstudy_status.json", {"available": False, "reason": "event-study stage not run"})
    titles = {e.event_id: e.title for e in events}
    for r in es_rows:
        r["title"] = titles.get(r["event_id"], "")
    write_json(data / "eventstudy.json", {
        "schema_version": SCHEMA_VERSION, "status": es_status, "events": es_rows,
        "summary": _records(store.derived_dir / "eventstudy_summary.csv"),
        "paths": store.read_json("eventstudy_paths.json", {}) or {},
        # the pre-registered analysis (event_radar.study): tables by event type, largest moves,
        # rival spillovers, robustness, direction checks, generated plain-language statements
        "results": store.read_json("eventstudy_results.json", None)})

    # ---- sources / health
    src = []
    for cls in ALL_SOURCES:
        override = market.sources.get(cls.id, {}).get("enabled")
        h = health.get(cls.id)
        src.append({
            "id": cls.id, "name": cls.name, "kind": cls.kind, "tier": int(cls.tier),
            "tier_label": TIER_LABELS[SourceTier(cls.tier)], "status": cls.status, "status_note": cls.status_note,
            "homepage": cls.homepage, "docs_url": cls.docs_url, "license_note": cls.license_note,
            "backfill_note": cls.backfill_note,
            "enabled": cls.enabled_by_default if override is None else bool(override),
            "n_events": sum(1 for e in events if e.source_id == cls.id),
            "health": json.loads(h.model_dump_json()) if h else None})
    write_json(data / "sources.json", {"schema_version": SCHEMA_VERSION, "generated_at": s.now, "sources": src})

    # ---- quality + brief + meta
    write_json(data / "quality.json", {
        "schema_version": SCHEMA_VERSION,
        "classifier": store.read_json("classifier_report.json", None),
        "gold": store.read_json("gold_eval.json", None),
        "heldout": store.read_json("heldout_eval.json", None),
        "dedup": (store.read_json("clusters.json", {}) or {}).get("summary")})
    brief = store.read_json("brief.json", None)
    write_json(data / "brief.json", brief or {"items": [], "summary": "No brief generated yet."})
    brief_dir = store.derived_dir / "brief"
    if brief_dir.exists():
        (out / "brief").mkdir(exist_ok=True)
        for f in ("latest.md", "latest.html"):
            if (brief_dir / f).exists():
                shutil.copy(brief_dir / f, out / "brief" / f)
    synthetic_parts = sorted({e.source_id for e in events if e.synthetic}
                             | ({"faers"} if sig_meta.get("synthetic") else set())
                             | ({"prices"} if es_status.get("synthetic_prices") else set()))
    dates = [e.event_date for e in events]
    write_json(data / "meta.json", {
        "schema_version": SCHEMA_VERSION, "generated_at": s.now, "demo": s.offline,
        "synthetic_components": synthetic_parts, "disclaimer": DISCLAIMER,
        "market": {"id": market.id, "name": market.name, "description": market.description},
        "counts": {"events": len(events), "stories": len({e.cluster_id or e.event_id for e in events}),
                   "multi_source_stories": len(clusters), "signal_pairs": len(pairs)},
        "date_range": [min(dates), max(dates)] if dates else None,
        "taxonomy": {"event_types": EVENT_TYPES, "polarity": {"-1": "negative", "0": "neutral", "1": "positive"},
                     "tiers": {str(int(t)): lab for t, lab in TIER_LABELS.items()}},
        "entities": ([{"id": c.id, "type": "company", "name": c.name, "role": c.role,
                       "ticker": c.event_study_listing.ticker if c.event_study_listing else None}
                      for c in market.companies]
                     + [{"id": d.id, "type": "drug", "name": d.display_name, "brands": d.brands, "sponsor": d.sponsor,
                         "stage": d.stage, "mechanism": d.mechanism} for d in market.drugs])})

    base_url = "https://emmazhao422.github.io/pharma-event-radar/"
    build_feeds(out, events, market.name, base_url, s.now)
    build_sqlite(store.derived("radar.sqlite"), events, {"signals": pairs, "eventstudy": es_rows})
    return {"out": str(out), "events": len(events), "clusters": len(clusters), "signal_pairs": len(pairs),
            "eventstudy_rows": len(es_rows)}
