"""Pipeline stages. Every stage is idempotent: it reads its inputs from the data
directory, recomputes its output completely and overwrites it, so any stage can be
re-run alone and an interrupted run can be resumed from the failed stage.

    ingest      sources -> data/raw/<source>/<day>.jsonl.gz (append-only)  + source health
    normalize   raw -> data/derived/events.jsonl.gz (one schema, entities linked)
    classify    event type + polarity                      (+ classifier_report.json, gold_eval.json)
    dedup       story clusters, canonical item             (+ clusters.json)
    signals     FAERS disproportionality                   (signals.csv, signals_quarterly.csv, signals_meta.json)
    eventstudy  abnormal returns, tests, spillovers        (eventstudy_*.csv/json)
    score       importance (uses realized CAR when available)
"""

from __future__ import annotations

import csv
import json
import logging
import math
import os
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from . import study
from .classify import EventClassifier
from .classify.evaluate import score_predictions
from .dedup import cluster_events, pairwise_scores
from .entities import EntityLinker, merge_mentions
from .eventstudy import (
    EventStudyConfig,
    publish,
)
from .eventstudy.core import window_key
from .importance import score_events
from .market import MarketConfig, find_market
from .net import Client, FixtureMissing, PoliteClient, ReplayClient, RobotsDisallowed
from .privacy import redact_url
from .schema import Event, SourceHealth, stable_hash
from .signals import (
    Contingency,
    analyze_pairs,
    benjamini_hochberg,
    binomial_changepoint,
    calibrate,
    calibration_stability,
    class_excluded_table,
    classify_trend,
    information_component,
    log_ror_se,
    null_family,
    ror,
    sliced_ic,
    to_quarter,
)
from .signals.disproportionality import CAVEATS
from .sources import FetchContext, NormalizeContext, SourceSkipped, enabled_sources, source_by_id
from .sources.openfda import FaersCounts, latest_faers
from .sources.prices import CsvDirectory, load_prices
from .storage import DataStore
from .taxonomy import EVENT_TYPES, EventType

log = logging.getLogger("event_radar")

GOLD_TYPE_FILE = "events_gold.csv"
STUDY_EXCLUDED_TYPES = {EventType.OTHER, EventType.SCIENTIFIC_PUBLICATION}


@dataclass
class Settings:
    market_id: str = "obesity"
    data_dir: Path = Path("data")
    markets_dir: Path = Path("markets")
    gold_dir: Path = Path("gold")
    site_out: Path = Path("site/dist")
    offline: bool = False
    fixtures_dir: Path = Path("tests/fixtures")
    now: datetime = field(default_factory=lambda: datetime.now(UTC))
    since: date | None = None  # ingest lookback start; default now - lookback_days
    lookback_days: int = 30
    event_floor_days: int = 365 * 3
    only_sources: list[str] | None = None
    use_llm: bool = False
    options: dict[str, Any] = field(default_factory=dict)

    @property
    def ingest_since(self) -> date:
        return self.since or (self.now.date() - timedelta(days=self.lookback_days))

    def market(self) -> MarketConfig:
        return find_market(self.market_id, self.markets_dir)

    def store(self) -> DataStore:
        return DataStore(self.data_dir)


def make_client(s: Settings, store: DataStore) -> Client:
    if s.offline:
        return ReplayClient(s.fixtures_dir, now=s.now, market=s.market_id)
    return PoliteClient(cache_dir=store.cache_dir)


# =========================================================================== ingest

# A source that refuses this client BACKOFF_AFTER runs in a row (HTTP 401/403/451 or a
# robots.txt disallow) is asked again only every BACKOFF_DAYS days: repeating a refused
# request twice a day is impolite and tells us nothing new (review round 2, H1).
# Transient failures (5xx, timeouts) are not refusals and are retried on every run.
BACKOFF_AFTER = 3
BACKOFF_DAYS = 7
_REFUSAL = ("HTTP 401", "HTTP 403", "HTTP 451", "blocked by robots.txt")


def is_refusal(error: str | None) -> bool:
    """True if a stored error text says the host refused us (as opposed to failing)."""
    return bool(error) and any(marker in str(error) for marker in _REFUSAL)


def _backoff_until(prev: SourceHealth | None, contact_now: bool) -> datetime | None:
    """When a repeatedly refused source may be tried again; ``None`` = try now."""
    if prev is None or prev.ok or prev.consecutive_failures < BACKOFF_AFTER or not is_refusal(prev.error):
        return None
    if contact_now and not prev.contact_configured:
        return None  # the operator has just configured a contact: the refusal may be gone
    # health files written before this rule have no back-off time: count from the last run
    return prev.backoff_until or (prev.run_at + timedelta(days=BACKOFF_DAYS))


def _backoff_hint(source_id: str, contact: bool, error: str | None = None) -> str:
    if "robots.txt" in (error or ""):
        return " (the host's robots.txt is read again then)"
    if source_id.startswith("sec_") and not contact:
        return " (SEC asks for a contact in the User-Agent: set RADAR_CONTACT and the next run retries at once)"
    return " (run `radar ingest --only " + source_id + "` to retry now)"


def stage_ingest(s: Settings) -> dict[str, SourceHealth]:
    """Fetch every enabled source. One failing source never fails the run."""
    market, store = s.market(), s.store()
    client = make_client(s, store)
    linker = EntityLinker(market)
    options = dict(s.options)
    if s.offline:
        syn = s.fixtures_dir / "prices_synthetic"
        if syn.exists():
            options.setdefault("price_providers", [CsvDirectory(syn, "synthetic_demo")])
    ctx = FetchContext(client=client, market=market, store=store, now=s.now, since=s.ingest_since,
                       linker=linker, offline=s.offline, options=options)
    health = store.load_health()
    contact = bool(os.environ.get("RADAR_CONTACT") or os.environ.get("RADAR_USER_AGENT"))
    for adapter in enabled_sources(market):
        if s.only_sources and adapter.id not in s.only_sources:
            continue
        prev = health.get(adapter.id)
        h = SourceHealth(source_id=adapter.id, run_at=s.now, ok=False,
                         last_success_at=prev.last_success_at if prev else None,
                         consecutive_failures=prev.consecutive_failures if prev else 0,
                         contact_configured=contact)
        until = None if s.offline or s.only_sources else _backoff_until(prev, contact)
        if prev is not None and until is not None and s.now < until:
            # The host keeps refusing this client: stop knocking twice a day.
            h.error, h.backoff_until = prev.error, until
            h.contact_configured = prev.contact_configured
            h.skipped_reason = (f"backing off until {until:%Y-%m-%d} after {prev.consecutive_failures} consecutive "
                                "refusals; no request was made" + _backoff_hint(adapter.id, contact, prev.error))
            health[adapter.id] = h
            log.info("ingest %-20s skipped: %s", adapter.id, h.skipped_reason)
            continue
        before = getattr(client, "request_count", 0)
        try:
            records = list(adapter.fetch(ctx))
            h.records_seen, h.records_new = store.append_raw(adapter.id, records, s.now.date())
            h.ok, h.last_success_at, h.consecutive_failures = True, s.now, 0
        except SourceSkipped as exc:
            h.skipped_reason = redact_url(str(exc))[:300]
        except FixtureMissing as exc:
            h.skipped_reason = f"no offline fixture for {str(exc)[:120]}"
        except RobotsDisallowed as exc:
            h.error = f"blocked by robots.txt: {redact_url(str(exc))[:160]}"
            h.consecutive_failures += 1
        except Exception as exc:  # isolation boundary: log and carry on with the next source
            h.error = f"{type(exc).__name__}: {redact_url(str(exc))[:300]}"
            h.consecutive_failures += 1
            log.warning("source %s failed: %s", adapter.id, h.error)
        h.requests = getattr(client, "request_count", 0) - before
        if is_refusal(h.error) and h.consecutive_failures >= BACKOFF_AFTER:
            h.backoff_until = s.now + timedelta(days=BACKOFF_DAYS)
        health[adapter.id] = h
        log.info("ingest %-20s ok=%s new=%d seen=%d req=%d %s", adapter.id, h.ok, h.records_new,
                 h.records_seen, h.requests, h.error or h.skipped_reason or "")
    store.save_health(health)
    return health


# =========================================================================== normalize


def stage_normalize(s: Settings) -> list[Event]:
    """Rebuild all events from raw records and link entities."""
    market, store = s.market(), s.store()
    linker = EntityLinker(market)
    nctx = NormalizeContext(market=market, linker=linker)
    adapters: dict[str, Any] = {}
    floor = s.now.date() - timedelta(days=s.event_floor_days)
    ceiling = s.now.date() + timedelta(days=1)
    events: dict[str, Event] = {}
    for (source_id, _rid), rec in store.latest_raw().items():
        if rec.market != market.id:
            continue
        if source_id not in adapters:
            try:
                adapters[source_id] = source_by_id(source_id)
            except KeyError:
                adapters[source_id] = None
        adapter = adapters[source_id]
        if adapter is None or adapter.kind != "events":
            continue
        for ev in adapter.to_events(rec, nctx):
            if not (floor <= ev.event_date <= ceiling):
                continue
            text_mentions = linker.link(ev.title, ev.summary)
            structured = linker.structured(ev.structured_entities)
            sponsors = linker.structured([d.sponsor for d in market.drugs if d.id in ev.structured_entities])
            for m in sponsors:
                m.via = "inferred_sponsor"
            ev.entities = merge_mentions(text_mentions, structured, sponsors)
            events[ev.event_id] = ev
    out = sorted(events.values(), key=lambda e: (e.event_date, e.event_id))
    store.write_events(out)
    log.info("normalize: %d events", len(out))
    return out


# =========================================================================== classify


def load_gold(gold_dir: Path, market_id: str) -> list[dict[str, str]]:
    path = gold_dir / market_id / GOLD_TYPE_FILE
    if not path.exists():
        return []
    with open(path, encoding="utf-8", newline="") as fh:
        return [r for r in csv.DictReader(fh) if (r.get("event_type") or "").strip()]


def stage_classify(s: Settings) -> dict[str, Any]:
    market, store = s.market(), s.store()
    events = store.read_events()
    clf = EventClassifier().fit(events)
    clf.decide(events, market)
    if s.use_llm:
        from .llm import adjudicate_events

        clf.report_llm = adjudicate_events(events, market)  # type: ignore[attr-defined]
    report = clf.report
    report.by_method = dict(Counter(e.classification.method for e in events))
    report.by_type = dict(Counter(e.classification.event_type.value for e in events))
    store.write_events(events)
    out = report.to_dict()
    store.write_json("classifier_report.json", out)
    # Diagnostics of the rule layer (classify/diagnostics.py): agreement, overlap, conflict,
    # and accuracy against the types that source structure fixes. Read-only: nothing here
    # feeds back into a label.
    from .classify import diagnostics, heldout

    diag = diagnostics.diagnose(events, clf.label_model,
                                fingerprint=heldout.classifier_fingerprint(Path(__file__).parent))
    text_conflicts = [e for e in events if e.classification.method != "structured"
                      and len(set(e.classification.rule_votes.values())) > 1]
    diag["text_events_decided_between_conflicting_rules"] = {
        "n": len(text_conflicts), "n_text_events": sum(1 for e in events if e.classification.method != "structured"),
        "examples": [{"id": e.event_id, "title": e.title[:140], "votes": e.classification.rule_votes,
                      "decided": e.classification.event_type.value} for e in text_conflicts[:8]]}
    store.write_json("label_diagnostics.json", diag)

    gold = load_gold(s.gold_dir, market.id)
    if gold:
        linker = EntityLinker(market)
        gold_events = []
        for row in gold:
            d = date.fromisoformat(row["date"])
            ev = Event(event_id="gold_" + stable_hash(row["id"]), market=market.id, source_id="gold",
                       source_tier=1, title=row["title"], summary=row.get("summary") or "",  # type: ignore[arg-type]
                       url=row.get("source_url") or "https://example.invalid", event_date=d,
                       fetched_at=s.now, raw_uid="gold")
            ev.entities = linker.link(ev.title, ev.summary)
            gold_events.append(ev)
        clf.decide(gold_events, market)
        y_true = [r["event_type"].strip() for r in gold]
        y_pred = [e.classification.event_type.value for e in gold_events]
        rep = score_predictions(y_true, y_pred, EVENT_TYPES).to_dict()
        n_gold, acc = len(y_true), float(rep["accuracy"])
        lo, hi = _wilson(round(acc * n_gold), n_gold)
        rep["accuracy_ci95"] = [lo, hi]
        rep["evaluation_status"] = {"set": "development", "labels": "AI-assigned", "held_out": False,
                                    "tuned_on_this_set": True, "first_run": {"accuracy": 0.51, "kappa": 0.45}}
        rep["notes"] = [
            f"DEVELOPMENT SET, AI-LABELLED, NOT HELD-OUT. The first run on these {n_gold} items scored accuracy 0.51 "
            "and kappa 0.45; the label model's prior and about a dozen rules were then changed after reading the "
            "errors, which is how the figures here were reached. They say the rules fit this set, not that they "
            "generalise.",
            f"Sample size alone: {n_gold} items give a 95% interval of {lo:.2f} to {hi:.2f} for accuracy (Wilson), "
            "before any allowance for the tuning.",
            "Gold labels were assigned by an AI assistant (Claude) and still await a human check; "
            "treat kappa as agreement between two automated labelers until then.",
            "Text-only evaluation: gold titles are classified by rules + model without structured source hints.",
        ]
        pol_rows = [(r, e) for r, e in zip(gold, gold_events, strict=True) if (r.get("polarity") or "").strip() in {"-1", "0", "1"}
                    and (r.get("subject_entity") or "").strip()]
        hits = tot = 0
        for r, e in pol_rows:
            got = {p.entity_id: int(p.polarity) for p in e.polarity}
            if r["subject_entity"].strip() in got:
                tot += 1
                hits += got[r["subject_entity"].strip()] == int(r["polarity"])
        rep["polarity_agreement"] = {"n": tot, "accuracy": hits / tot if tot else None}
        rep["rows"] = [{"id": r["id"], "title": r["title"], "gold": t, "predicted": p,
                        "method": e.classification.method}
                       for r, t, p, e in zip(gold, y_true, y_pred, gold_events, strict=True)]
        held = _heldout_status(s, events)
        if held is not None:
            store.write_json("heldout_eval.json", held)
            rep["notes"].append(held["summary"])
        store.write_json("gold_eval.json", rep)
        out["gold"] = {k: rep[k] for k in ("n", "accuracy", "macro_f1", "kappa")}
    log.info("classify: %s", report.by_method)
    return out


def _wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion ``k/n``."""
    if n <= 0:
        return float("nan"), float("nan")
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def _heldout_status(s: Settings, events: list[Event]) -> dict[str, Any] | None:
    """Score the frozen held-out sheet if it exists (``docs/evaluation_protocol.md``)."""
    from .classify import heldout

    base = s.gold_dir / "heldout" / s.market_id
    sheet_path = base / "labeling_sheet.csv"
    if not sheet_path.exists():
        return None
    with open(sheet_path, encoding="utf-8", newline="") as fh:
        sheet = list(csv.DictReader(fh))
    preds = {e.event_id: e.classification.event_type.value for e in events}
    res = heldout.score(sheet, preds)
    manifest: dict[str, Any] = {}
    if (base / "manifest.json").exists():
        manifest = json.loads((base / "manifest.json").read_text("utf-8"))
    now_fp = heldout.classifier_fingerprint(Path(__file__).parent)
    frozen_fp = manifest.get("classifier_fingerprint")
    res["classifier_fingerprint"] = {"at_draw": frozen_fp, "now": now_fp,
                                     "unchanged": frozen_fp == now_fp if frozen_fp else None}
    res["manifest"] = {k: manifest.get(k) for k in ("created_at", "seed", "frame", "sample", "code_commit_at_draw")}
    # the hash the same commit had before the history rewrite of 2026-12-14/15, where the manifest records one
    if manifest.get("code_commit_at_draw_before_history_rewrite"):
        res["manifest"]["code_commit_at_draw_before_history_rewrite"] = manifest[
            "code_commit_at_draw_before_history_rewrite"]
    if res["n_labeled"] == 0:
        res["summary"] = (f"Held-out set: {res['n_sheet']} items were drawn at random and frozen on "
                          f"{str(manifest.get('created_at', ''))[:10]}; none has been labelled by a person yet, so "
                          "there is no held-out result.")
    else:
        o = res["overall"]
        ci = o.get("accuracy_ci95") or [float("nan"), float("nan")]
        res["summary"] = (f"Held-out set ({res['status']}): {res['n_labeled']} of {res['n_sheet']} items labelled by "
                          f"{', '.join(res['labelers']) or 'a person'}; accuracy {o['accuracy']:.2f} "
                          f"(95% interval {ci[0]:.2f} to {ci[1]:.2f}), kappa {o['kappa']:.2f}.")
    if frozen_fp and frozen_fp != now_fp:
        res["summary"] += (" PROTOCOL DEVIATION: the classifier's rules changed after the sample was frozen; "
                           "the result is no longer a clean held-out test.")
    return res


# =========================================================================== dedup


def stage_dedup(s: Settings) -> dict[str, Any]:
    store = s.store()
    events = store.read_events()
    clusters = cluster_events(events)
    store.write_events(events)
    multi = [c for c in clusters if len(c.member_ids) > 1]
    summary: dict[str, Any] = {"n_events": len(events), "n_clusters": len(clusters),
                               "n_multi_member": len(multi),
                               "largest": max((len(c.member_ids) for c in clusters), default=0)}
    pairs_path = s.gold_dir / s.market_id / "dedup_pairs.csv"
    if pairs_path.exists():
        with open(pairs_path, encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        by_url = {e.url: e.cluster_id or e.event_id for e in events}
        by_url.update({e.event_id: e.cluster_id or e.event_id for e in events})
        labeled = [(r["a"], r["b"], r["same_story"].strip() in {"1", "true", "yes"}) for r in rows]
        sc = pairwise_scores(by_url, labeled)
        summary["gold_pairs"] = {**sc.__dict__, "note": "pairs labeled by an AI assistant; awaiting human check"}
    store.write_json("clusters.json", {"summary": summary, "clusters": [
        {"cluster_id": c.cluster_id, "canonical_id": c.canonical_id, "member_ids": c.member_ids}
        for c in multi]})
    log.info("dedup: %s", summary)
    return summary


# =========================================================================== signals


def _sum(results: list[dict[str, Any]]) -> float:
    return float(sum(r.get("count", 0) for r in results))


def stage_signals(s: Settings) -> dict[str, Any]:
    """Disproportionality table and quarterly trends from the latest FAERS snapshot."""
    market, store = s.market(), s.store()
    version, recs = latest_faers([r for r in store.iter_raw(FaersCounts.id) if r.market == market.id])
    meta: dict[str, Any] = {"available": False, "faers_version": version, "caveats": CAVEATS,
                            "generated_at": s.now.isoformat()}
    if not recs:
        meta["reason"] = "no FAERS counts ingested yet"
        store.write_json("signals_meta.json", meta)
        return meta
    start = max(r.payload.get("window_start", "") for r in recs)
    recs = [r for r in recs if r.payload.get("window_start") == start]
    by_kind: dict[str, list[Any]] = defaultdict(list)
    for r in recs:
        by_kind[r.kind].append(r)
    if not by_kind["faers_all_dates"]:
        meta["reason"] = "FAERS snapshot incomplete (no database totals)"
        store.write_json("signals_meta.json", meta)
        return meta
    all_dates = by_kind["faers_all_dates"][-1].payload["results"]
    n_total = _sum(all_dates)
    bg = {r["term"]: float(r["count"]) for rec in by_kind["faers_bg_reactions"] for r in rec.payload["results"]}
    reaction_dates = {rec.payload["reaction"]: rec.payload["results"] for rec in by_kind["faers_reaction_dates"]}
    for term, res in reaction_dates.items():
        bg.setdefault(term, _sum(res))
    drug_dates = {rec.payload["drug"]: rec.payload["results"] for rec in by_kind["faers_drug_dates"]}
    pair_dates = {(rec.payload["drug"], rec.payload["reaction"]): rec.payload["results"]
                  for rec in by_kind["faers_pair_dates"]}
    watch = {t.upper() for t in market.safety.watchlist_reactions}

    rows: list[dict[str, Any]] = []
    for rec in by_kind["faers_drug_reactions"]:
        drug = rec.payload["drug"]
        n_drug = _sum(drug_dates.get(drug, []))
        if n_drug <= 0:
            continue
        counts = {r["term"]: float(r["count"]) for r in rec.payload["results"][: market.safety.top_n_reactions]}
        for term in watch:
            if (drug, term) in pair_dates:
                counts[term] = _sum(pair_dates[(drug, term)])
        for term, a in counts.items():
            if term in bg and a > 0:
                rows.append({"drug": drug, "reaction": term, "a": a, "n_drug": n_drug,
                             "n_reaction": bg[term], "n_total": n_total})
    # Prior for the EBGM shrinker: every pair whose four counts are known, not only the
    # displayed top-N per drug. That is each drug's full reaction list (up to the API's
    # 999-term cut-off) restricted to reactions with a known database total.
    prior_rows: list[dict[str, Any]] = []
    for rec in by_kind["faers_drug_reactions"]:
        drug = rec.payload["drug"]
        n_drug = _sum(drug_dates.get(drug, []))
        if n_drug <= 0:
            continue
        for r in rec.payload["results"]:
            if r["term"] in bg and float(r["count"]) > 0:
                prior_rows.append({"a": float(r["count"]), "n_drug": n_drug, "n_reaction": bg[r["term"]],
                                   "n_total": n_total})
    prior_pairs = pd.DataFrame(prior_rows) if len(prior_rows) > len(rows) else None
    table = analyze_pairs(pd.DataFrame(rows), prior_pairs=prior_pairs) if rows else pd.DataFrame()
    if table.empty:
        meta["reason"] = ("the FAERS snapshot holds no usable count for this market's drugs (check `faers_names` "
                          "and `in_faers` in the market file)")
    quarterly_rows: list[pd.DataFrame] = []
    trend: dict[tuple[str, str], dict[str, Any]] = {}
    q_total = to_quarter(all_dates)
    for (drug, term), res in pair_dates.items():
        if drug not in drug_dates or term not in reaction_dates:
            continue
        sl = sliced_ic(to_quarter(res), to_quarter(drug_dates[drug]), to_quarter(reaction_dates[term]), q_total)
        if sl.empty:
            continue
        sl = sl[sl["n_drug"] > 0]
        if sl.empty:
            continue
        sl.insert(0, "reaction", term)
        sl.insert(0, "drug", drug)
        quarterly_rows.append(sl)
        cp = binomial_changepoint(sl["a"].to_numpy(), sl["n_drug"].to_numpy(), labels=list(sl["quarter"]),
                                  n_boot=499, seed=0) if len(sl) >= 6 else None
        trend[(drug, term)] = {
            "trend": classify_trend(sl),
            "cp_quarter": cp.label if cp else None,
            "cp_p_value": cp.p_value if cp else None,
            "cp_direction": ("up" if cp.increased else "down") if cp else None,
            "cp_share_before": cp.p_before if cp else None,
            "cp_share_after": cp.p_after if cp else None,
        }
    sensitivity: dict[str, Any] = {}
    if not table.empty:
        table["on_watchlist"] = table["reaction"].isin(watch)
        for col in ("trend", "cp_quarter", "cp_p_value", "cp_direction", "cp_share_before", "cp_share_after"):
            table[col] = [trend.get((d, r), {}).get(col) for d, r in zip(table["drug"], table["reaction"], strict=True)]
        # one change-point scan per watch-list pair: control the FDR across them
        table["cp_q_value"] = benjamini_hochberg(pd.to_numeric(table["cp_p_value"], errors="coerce"))
        prior = table.attrs.get("prior")
        sensitivity = _signal_sensitivity(table, market, by_kind, bg, drug_dates, pair_dates, n_total)
        table["caveat"] = [_pair_caveat(r) for r in table.to_dict("records")]
        table.to_csv(store.derived("signals.csv"), index=False)
        if sensitivity.get("control_rows"):
            pd.DataFrame(sensitivity.pop("control_rows")).to_csv(store.derived("signals_negative_controls.csv"),
                                                                 index=False)
    else:
        prior = None
    if quarterly_rows:
        pd.concat(quarterly_rows).to_csv(store.derived("signals_quarterly.csv"), index=False)
    synthetic = any(r.synthetic for r in recs)
    meta.update({
        "available": not table.empty, "window_start": start, "n_total_reports": n_total,
        "n_pairs": len(table), "n_signals": int(table["signal"].sum()) if not table.empty else 0,
        "drugs": {d: _sum(v) for d, v in drug_dates.items()},
        "background": "all FAERS reports received in the window (any drug)",
        "drug_match": "patient.drug.activesubstance.activesubstancename, any role (suspect or concomitant)",
        "prior": {"alpha": prior.alpha, "beta": prior.beta, "converged": prior.converged,
                  "n_pairs_fitted": prior.n_pairs,
                  "scope": ("all pairs with known counts" if prior_pairs is not None else "displayed pairs")}
                 if prior else None,
        "signal_rule": "a >= 3 and IC025 > 0 and BH q-value < 0.05",
        "synthetic": synthetic,
        "negative_controls": sensitivity.get("negative_controls"),
        "class_background": sensitivity.get("class_background"),
    })
    meta["caveats"] = [*CAVEATS, *_generated_caveats(meta, table)]
    meta["table_note"] = TABLE_NOTE
    store.write_json("signals_meta.json", meta)
    log.info("signals: %d pairs, %d flagged (FAERS %s)", meta["n_pairs"], meta["n_signals"], version)
    return meta


TABLE_NOTE = ("Counts of reports, not of patients. A ratio here is not a risk and does not show that the drug "
              "caused the reaction: publicity, lawsuits and how a product is reported move these numbers. "
              "Not medical advice; do not start, stop or change a medicine because of this table.")


def _signal_sensitivity(table: pd.DataFrame, market: MarketConfig, by_kind: dict[str, list[Any]],
                        bg: dict[str, float], drug_dates: dict[str, Any],
                        pair_dates: dict[tuple[str, str], Any], n_total: float) -> dict[str, Any]:
    """Negative-control calibration and class-excluded background (``signals/calibration.py``).

    Adds columns to ``table`` in place and returns the material for ``signals_meta.json``.
    Both analyses use counts that are already in the FAERS snapshot; a pair for which a
    needed count is missing keeps NaN in the new columns.
    """
    out: dict[str, Any] = {}
    nan = float("nan")

    # ---- 1. empirical null per drug from the negative-control reactions
    controls = [t.upper() for t in market.safety.negative_control_reactions]
    nulls: dict[str, Any] = {}
    families: dict[str, Any] = {}
    control_rows: list[dict[str, Any]] = []
    summary: dict[str, Any] = {}
    for rec in by_kind["faers_drug_reactions"]:
        drug = rec.payload["drug"]
        n_drug = _sum(drug_dates.get(drug, []))
        results = rec.payload["results"]
        counts = {r["term"]: float(r["count"]) for r in results}
        list_is_complete = len(results) < FaersCounts.COUNT_LIMIT  # shorter than the cut-off: absent means zero
        thetas, ses, skipped, used = [], [], [], []
        for term in controls:
            a = _sum(pair_dates[(drug, term)]) if (drug, term) in pair_dates else counts.get(term)
            if a is None and list_is_complete:
                a = 0.0
            if n_drug <= 0 or term not in bg or a is None:
                skipped.append(term)  # count unknown (below the top-999 cut-off) rather than zero
                continue
            try:
                t = Contingency.from_margins(a, n_drug, bg[term], n_total)
            except ValueError:
                skipped.append(term)
                continue
            est = ror(t)
            theta, se = log_ror_se(t)
            thetas.append(theta)
            used.append(term)
            ses.append(se)
            ic025 = information_component(t).lower
            control_rows.append({"drug": drug, "reaction": term, "a": a, "n_drug": n_drug, "n_reaction": bg[term],
                                 "ror": est.value, "ror_lo": est.lower, "ror_hi": est.upper, "ic025": ic025,
                                 # the table's own screening rule (the BH condition never binds at this N)
                                 "screen_positive": bool(a >= 3 and ic025 > 0)})
        family = null_family(used, thetas, ses) if controls else None
        null = family.full if family is not None else None
        n_pos = sum(1 for row in control_rows if row["drug"] == drug and row["screen_positive"])
        if null is not None:
            nulls[drug] = null
            assert family is not None
            families[drug] = family
            summary[drug] = {"n_controls": null.n, "n_screen_positive": n_pos,
                             "mu": null.mu, "tau": null.tau, "median_ror": null.median_ror,
                             "null_ror_lo": math.exp(null.mu - 1.96 * null.tau),
                             "null_ror_hi": math.exp(null.mu + 1.96 * null.tau), "skipped": skipped}
        elif controls:
            summary[drug] = {"n_controls": len(thetas), "skipped": skipped,
                             "note": "fewer than 5 negative controls with known counts: no calibration"}
    cal_cols: dict[str, list[Any]] = {k: [] for k in ("ror_cal", "ror_cal_lo", "ror_cal_hi", "p_cal",
                                                        "ror_cal_loo_min", "ror_cal_loo_max", "cal_stability",
                                                        "cal_robust")}
    for r in table.itertuples(index=False):
        null = nulls.get(str(r.drug))
        if null is None:
            for v in cal_cols.values():
                v.append(nan)
            continue
        theta, se = log_ror_se(Contingency(float(r.a), float(r.b), float(r.c), float(r.d)))
        c = calibrate(theta, se, null)
        st = calibration_stability(theta, se, families[str(r.drug)])
        for name, value in (("ror_cal", c.ror.value), ("ror_cal_lo", c.ror.lower), ("ror_cal_hi", c.ror.upper),
                            ("p_cal", c.p_value), ("ror_cal_loo_min", st.ror_cal_loo_min),
                            ("ror_cal_loo_max", st.ror_cal_loo_max), ("cal_stability", st.stability),
                            ("cal_robust", st.robust)):
            cal_cols[name].append(value)
    for name, column in cal_cols.items():
        table[name] = column
    # ---- 1b. how much the calibration depends on the control list (review round 2)
    for drug, fam in families.items():
        lo, hi = fam.loo_median_ror_range
        h_lo, h_hi = fam.half_median_ror_interval
        name, shift = fam.most_influential
        rows_d = table[(table["drug"] == drug) & ~table["reaction"].isin(controls)]
        watch_d = rows_d[rows_d["reaction"].isin({t.upper() for t in market.safety.watchlist_reactions})]
        exceed = watch_d[watch_d["ror_cal_lo"] > 1]
        summary[drug]["sensitivity"] = {
            "loo_median_ror": [lo, hi], "half_list_median_ror_95": [h_lo, h_hi],
            "n_leave_one_out": len(fam.leave_one_out), "n_half_lists": len(fam.half_lists),
            "most_influential_control": name, "mu_shift_without_it": shift,
            "watchlist_pairs": len(watch_d), "watchlist_above_null": len(exceed),
            "watchlist_above_null_robust": int(exceed["cal_robust"].astype(bool).sum()) if len(exceed) else 0,
            "all_pairs_above_null": int((rows_d["ror_cal_lo"] > 1).sum()),
            "all_pairs_above_null_robust": int(((rows_d["ror_cal_lo"] > 1) & rows_d["cal_robust"].astype(bool)).sum()),
        }
    table["is_negative_control"] = table["reaction"].isin(controls)
    if controls:
        out["negative_controls"] = {
            "reactions": controls, "per_drug": summary,
            "method": "empirical null log ROR ~ N(mu, tau^2) by ML (Schuemie et al. 2014); calibrated ROR = "
                      "ROR / exp(mu) with interval widened by tau",
            "selected_by": "AI reviewer, 2026-12-12; not reviewed by a clinician",
            "sensitivity_method": ("the null is refitted without each control in turn (leave-one-out) and on 500 "
                                   "random halves of the list; a pair is 'robust' when its calibrated lower bound is "
                                   "on the same side of 1 under the full list, every leave-one-out list and at least "
                                   "95% of the half-lists"),
        }
        out["control_rows"] = control_rows

    # ---- 2. background without any report that mentions a watched (class) drug
    class_dates = by_kind.get("faers_class_dates") or []
    a_class = {rec.payload["reaction"]: _sum(rec.payload["results"]) for rec in by_kind.get("faers_class_pair_dates") or []}
    n_class = _sum(class_dates[-1].payload["results"]) if class_dates else 0.0
    nc_cols: dict[str, list[float]] = {k: [] for k in ("a_class", "ror_noclass", "ror_noclass_lo", "ror_noclass_hi",
                                                      "ic025_noclass")}
    for r in table.itertuples(index=False):
        ac = a_class.get(str(r.reaction), 0.0)
        vals = dict.fromkeys(nc_cols, nan)
        if n_class > 0 and ac > 0:
            try:
                t = class_excluded_table(float(r.a), float(r.n_drug), float(r.n_reaction), float(r.n_total), ac, n_class)
                est = ror(t)
                vals = {"a_class": ac, "ror_noclass": est.value, "ror_noclass_lo": est.lower,
                        "ror_noclass_hi": est.upper, "ic025_noclass": information_component(t).lower}
            except ValueError:
                pass
        for name in nc_cols:
            nc_cols[name].append(vals[name])
    for name, column in nc_cols.items():
        table[name] = column
    members = sorted(drug_dates)
    if n_class > 0:
        total = sum(_sum(v) for v in drug_dates.values())
        out["class_background"] = {
            "members": members, "n_class_reports": n_class, "sum_of_member_reports": total,
            "reports_naming_two_or_more_members": total - n_class,
            "reactions": sorted(t for t, v in a_class.items() if v > 0),
            "definition": "comparator = reports in the window that mention none of the listed drugs",
        }
    return out


def _pair_caveat(r: dict[str, Any]) -> str:
    """Short, row-specific warning shown next to the numbers of one drug-reaction pair."""
    notes: list[str] = []

    def num(key: str) -> float:
        v = r.get(key)
        return float(v) if isinstance(v, int | float) and not pd.isna(v) else float("nan")

    cp_p, cp_q = num("cp_p_value"), num("cp_q_value")
    if r.get("cp_direction") == "up" and cp_p < 0.05 and not (cp_q >= 0.05):
        notes.append(f"reporting share jumped in {r.get('cp_quarter')}: the pattern publicity or litigation produces")
    cal, lo, hi = num("ror_cal"), num("ror_cal_lo"), num("ror_cal_hi")
    raw = num("ror")
    if math.isfinite(cal) and math.isfinite(raw):
        if raw < 1 and lo > 1:
            notes.append(f"raw ratio is below 1 but above what unrelated reactions show for this drug "
                         f"(calibrated ROR {cal:.2f}, {lo:.2f}-{hi:.2f}): the raw number is not reassurance")
        elif raw < 1 and hi >= 1:
            notes.append(f"below 1 and not distinguishable from unrelated reactions for this drug "
                         f"(calibrated ROR {cal:.2f}, {lo:.2f}-{hi:.2f}): neither a signal nor evidence of safety")
        elif raw > 1 and lo <= 1 and bool(r.get("signal")):
            notes.append(f"not distinguishable from unrelated reactions after negative-control calibration "
                         f"(calibrated ROR {cal:.2f}, {lo:.2f}-{hi:.2f})")
    stab = num("cal_stability")
    if math.isfinite(cal) and r.get("cal_robust") is False and not bool(r.get("is_negative_control")):
        side = "above" if lo > 1 else "not above"
        notes.append(f"the calibrated verdict ({side} the null) changes with the choice of negative controls"
                     + (f" (lower bound above 1 under {stab:.0%} of random half-lists)" if math.isfinite(stab) else ""))
    if bool(r.get("is_negative_control")):
        notes.append("negative-control reaction (no known link); shown to illustrate reporting bias")
    return "; ".join(notes)


def _generated_caveats(meta: dict[str, Any], table: pd.DataFrame) -> list[str]:
    """Caveats that depend on this run's numbers (appended to the fixed list)."""
    out: list[str] = []
    prior = meta.get("prior")
    if prior and prior.get("beta"):
        mean = prior["alpha"] / prior["beta"]
        if prior.get("scope") == "all pairs with known counts":
            out.append(
                f"EBGM/EB05 use one gamma prior (mean {mean:.2f}) fitted to {prior.get('n_pairs_fitted')} pairs: every "
                "reaction among each watched drug's most-reported terms whose database total is known, not only the "
                f"{meta.get('n_pairs')} pairs shown. That is wider than the table but still only the watched drugs and "
                "frequently reported reactions, not the whole database as in FDA's MGPS, and a single gamma rather than "
                "a mixture of two; 'EB05 >= 2' here is therefore not FDA's threshold.")
        else:
            out.append(
                f"EBGM/EB05 use one gamma prior fitted to the {meta.get('n_pairs')} pairs in this table (prior mean "
                f"{mean:.1f}), not to the whole database as FDA's MGPS does; the pairs were "
                "chosen because they are frequently reported, so the shrinkage is weak and 'EB05 >= 2' here is not FDA's threshold.")
    if not table.empty and meta.get("n_total_reports"):
        out.append(
            f"With {meta['n_total_reports']:,.0f} reports almost any difference is statistically significant: "
            "chi-square p- and q-values measure sample size, not importance, and the q < 0.05 condition removes no pair "
            "that IC025 > 0 keeps. The pairs were also selected for being frequent, which FDR control does not account for.")
    nc = (meta.get("negative_controls") or {}).get("per_drug") or {}
    fitted = {d: v for d, v in nc.items() if "median_ror" in v}
    if fitted:
        parts = ", ".join(f"{d} {v['median_ror']:.2f} (95% of the null between {v['null_ror_lo']:.2f} and "
                          f"{v['null_ror_hi']:.2f}; {v['n_controls']} controls)" for d, v in fitted.items())
        n_ctrl = sum(v["n_controls"] for v in fitted.values())
        n_pos = sum(v.get("n_screen_positive", 0) for v in fitted.values())
        out.append(
            "Negative-control check: for reactions with no known link to these drugs (colds, sprains, toothache...) the "
            f"ROR is not 1, and {n_pos} of {n_ctrl} such drug-reaction pairs still meet this page's screening rule "
            f"(a false-positive rate of {n_pos / max(n_ctrl, 1):.0%} on reactions that should show nothing). "
            f"Typical value per drug: {parts}. A ROR below 1 is therefore not reassurance and a ROR "
            "above 1 is not by itself a signal; the 'calibrated ROR' columns in signals.json rescale each pair by its "
            "drug's negative-control level. The control list was chosen by an AI reviewer and has not been checked by a clinician.")
        sens = {d: v["sensitivity"] for d, v in fitted.items() if v.get("sensitivity")}
        if sens:
            n_above = sum(v["watchlist_above_null"] for v in sens.values())
            n_rob = sum(v["watchlist_above_null_robust"] for v in sens.values())
            ranges = ", ".join(f"{d} {v['loo_median_ror'][0]:.2f} to {v['loo_median_ror'][1]:.2f}" for d, v in sens.items())
            out.append(
                "Sensitivity to that list: leaving out any one control moves the typical no-effect ROR within these "
                f"ranges: {ranges}. Of the {n_above} watch-list pairs whose calibrated lower bound is above 1, {n_rob} "
                "stay above 1 under every leave-one-out list and under at least 95% of random half-lists; the others "
                "depend on which controls are used and are marked in the pair's page. This tests the choice among the "
                "listed controls, not whether the list as a whole is right.")
    cb = meta.get("class_background")
    if cb:
        out.append(
            f"Masking check: {cb['n_class_reports']:,.0f} reports name at least one of the watched drugs and "
            f"{cb['reports_naming_two_or_more_members']:,.0f} name two or more. The 'no-class' ROR compares each drug with "
            "reports that name none of them, because class members otherwise sit in each other's background and hide "
            "one another.")
    return out


# =========================================================================== event study


def stage_eventstudy(s: Settings, cfg: EventStudyConfig | None = None) -> dict[str, Any]:
    """Run the pre-registered event study (``event_radar.study``) on the cached prices.

    Prices are never committed, so most runs (the site-only workflow, CI, a fresh
    clone) have none. In that case the committed results of the last run that had real
    prices are **kept as they are**: deleting them would take the Event study page off
    the site at every code push. Only when no real result exists is the page marked
    unavailable.
    """
    market, store = s.market(), s.store()
    cfg = cfg or EventStudyConfig()
    outputs = ("eventstudy_events.csv", "eventstudy_summary.csv", "eventstudy_paths.json",
               "eventstudy_results.json", "eventstudy_report.md")
    status: dict[str, Any] = {"available": False, "generated_at": s.now.isoformat(),
                              "config": {"estimation_window": [cfg.est_start, cfg.est_end],
                                         "windows": [list(w) for w in cfg.windows],
                                         "benchmark": market.benchmark_symbol, "sector": market.sector_symbol,
                                         "min_est_obs": cfg.min_est_obs}}
    symbols = [market.benchmark_symbol, *([market.sector_symbol] if market.sector_symbol else []),
               *study.listed_symbols(market).values()]
    prices = {sym: px for sym in dict.fromkeys(symbols) if (px := load_prices(store, sym)) is not None}
    if market.benchmark_symbol not in prices:
        prev = store.read_json("eventstudy_status.json", None) or {}
        registered = (prev.get("preregistration") or {}).get("commit") == study.PREREGISTRATION_COMMIT
        if (prev.get("available") and registered and not prev.get("synthetic_prices")
                and (store.derived_dir / outputs[0]).exists()):
            log.info("eventstudy: no prices in this run; keeping the committed results of %s",
                     prev.get("generated_at"))
            return {**prev, "carried_over": True}
        if prev.get("available") and not prev.get("synthetic_prices") and not registered:
            # Results computed on real prices by code that predates the pre-registration
            # (an ingest run did this once, on 2026-12-15) are withdrawn, not carried.
            status["reason"] = "being recomputed under the pre-registered design"
            status["note"] = study.WITHDRAWN_NOTE
        elif prev.get("note") == study.WITHDRAWN_NOTE:
            status["reason"], status["note"] = prev.get("reason", ""), study.WITHDRAWN_NOTE
        else:
            status["reason"] = ("no price data: no price provider is available without configuration "
                                "(see docs/sources.md, 'Prices')")
        store.write_json("eventstudy_status.json", status)
        for name in outputs:
            (store.derived_dir / name).unlink(missing_ok=True)
        return status
    bench = prices[market.benchmark_symbol]
    synthetic = "provider" in bench and bench["provider"].astype(str).str.startswith("synthetic").any()
    out = study.run_study(store.read_events(), market, prices, cfg=cfg)
    coverage = {sym: {"resolved": True, "rows": len(px), "first": f"{px.index.min():%Y-%m-%d}",
                      "last": f"{px.index.max():%Y-%m-%d}"} for sym, px in prices.items()}
    for sym in dict.fromkeys(symbols):
        coverage.setdefault(sym, {"resolved": False})
    providers = sorted({str(v) for px in prices.values() if "provider" in px for v in px["provider"].dropna().unique()})
    status.update(out.status)
    status.update({"synthetic_prices": bool(synthetic),
                   "prices": {"providers": providers, "adjusted": True, "symbols": coverage,
                              "note": "raw prices are not committed or published; only derived statistics are"}})
    # Real prices: per-event series and model parameters stay on this machine
    # (eventstudy/publish.py). Synthetic demo prices: everything is written.
    event_rows, paths, results = out.event_rows, out.paths, out.results
    if not synthetic:
        event_rows, paths, results = publish.withhold_rows(event_rows), {}, publish.withhold_results(results)
        status["withheld"] = publish.status_note()
    pd.DataFrame(event_rows).to_csv(store.derived("eventstudy_events.csv"), index=False)
    summary_csv = out.summary.to_csv(index=False, lineterminator="\n")
    # ... and a robustness-model "mean" of one or two events is not an aggregate
    store.derived("eventstudy_summary.csv").write_text(
        summary_csv if synthetic else publish.withhold_summary_csv(summary_csv), "utf-8", newline="")
    if paths:
        store.write_json("eventstudy_paths.json", paths)
    else:
        (store.derived_dir / "eventstudy_paths.json").unlink(missing_ok=True)
    store.write_json("eventstudy_results.json", results)
    store.write_json("eventstudy_status.json", status)
    store.derived("eventstudy_report.md").write_text(study.render_report(results, status), "utf-8")
    log.info("eventstudy: %d subject observations (%d primary), %d rival", status["n_subject"],
             status["n_subject_unconfounded"], status["n_rival"])
    return status


# =========================================================================== score


def stage_score(s: Settings) -> dict[str, Any]:
    market, store = s.market(), s.store()
    events = store.read_events()
    car: dict[str, float] = {}
    path = store.derived_dir / "eventstudy_events.csv"
    if path.exists() and os.path.getsize(path) > 5:
        df = pd.read_csv(path)
        key = window_key((-1, 1))
        df = df[(df["window"] == key) & (df["role"] == "subject")]
        for eid, grp in df.groupby("event_id"):
            v = grp["car"].abs().max()
            if math.isfinite(v):
                car[str(eid)] = float(v)
        # a story's CAR belongs to every member of its cluster
        by_cluster = {e.cluster_id: car[e.event_id] for e in events if e.event_id in car}
        for e in events:
            if e.cluster_id in by_cluster:
                car.setdefault(e.event_id, by_cluster[e.cluster_id])
    score_events(events, market, car_by_event=car)
    store.write_events(events)
    scores = [e.importance.score for e in events if e.importance]
    return {"n": len(events), "with_car": len(car), "max": max(scores, default=0.0),
            "median": float(np.median(scores)) if scores else 0.0}
