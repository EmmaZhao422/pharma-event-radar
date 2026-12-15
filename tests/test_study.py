"""The pre-registered event-study design (event_radar.study). All prices here are SYNTHETIC."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from event_radar import study
from event_radar.eventstudy import prepare_returns, run_event
from event_radar.market import MarketConfig
from event_radar.pipeline import Settings, stage_eventstudy
from event_radar.schema import Classification, EntityPolarity, Event
from event_radar.taxonomy import EventType, Polarity, SourceTier

from .synth import synthetic_prices


def ev(eid: str, day: date, company: str = "eli_lilly", etype: EventType = EventType.REGULATORY_APPROVAL, *,
       pol: int = 1, cluster: str | None = None, canonical: bool = True, stamp: datetime | None = None,
       role: str = "subject") -> Event:
    return Event(
        event_id=eid, market="obesity", source_id="test", source_tier=SourceTier.REGULATOR,
        title=f"ILLUSTRATIVE test event {eid}", url=f"https://example.test/{eid}", published_at=stamp,
        event_date=day, fetched_at=datetime(2026, 12, 12, tzinfo=UTC), raw_uid=eid, synthetic=True,
        classification=Classification(event_type=etype, confidence=0.9, method="rules"),
        polarity=[EntityPolarity(entity_id=company, role=role, polarity=Polarity(pol), basis="test")],  # type: ignore[arg-type]
        cluster_id=cluster or f"c_{eid}", is_canonical=canonical)


def prices_for(market: MarketConfig, n: int = 520, jumps: dict[str, dict[int, float]] | None = None
               ) -> tuple[dict[str, pd.DataFrame], pd.DatetimeIndex]:
    """SYNTHETIC cached-price frames for every symbol of the market."""
    out: dict[str, pd.DataFrame] = {}
    _, fac = synthetic_prices(n, seed=1)
    out[market.benchmark_symbol] = pd.DataFrame({"close": fac["mkt"], "adj_close": fac["mkt"], "volume": 1e6})
    if market.sector_symbol:
        _, sec = synthetic_prices(n, seed=2)
        out[market.sector_symbol] = pd.DataFrame({"close": sec["mkt"], "adj_close": sec["mkt"], "volume": 1e6})
    for i, sym in enumerate(sorted(study.listed_symbols(market).values())):
        firm, _ = synthetic_prices(n, seed=1, sigma=0.01 + 0.001 * i, jumps=(jumps or {}).get(sym))
        rng = np.random.default_rng(100 + i)  # own noise so that firms are not copies of each other
        close = firm["close"] * np.exp(np.cumsum(rng.normal(0, 0.004, n)))
        out[sym] = pd.DataFrame({"close": close, "adj_close": close, "volume": 1e6})
    return out, pd.DatetimeIndex(fac.index)


# ----------------------------------------------------------------------------- sample rules


def test_first_public_timestamp_decides_date_and_session() -> None:
    d = date(2025, 3, 10)
    late = datetime(2025, 3, 10, 21, 30, tzinfo=UTC)  # 17:30 New York: after the close
    registry = ev("a", d)  # date only
    pr = ev("b", d, stamp=late, canonical=False, cluster="c_a")
    later = ev("c", d + timedelta(days=1), stamp=datetime(2025, 3, 11, 14, tzinfo=UTC), canonical=False)
    assert study.first_public([registry]) == (d, False, False)
    assert study.first_public([registry, pr, later]) == (d, True, False)  # the same-day timestamp decides
    assert study.first_public([later, registry])[0] == d  # earliest member, not the canonical one
    far = ev("z", d + timedelta(days=44))
    assert study.first_public([registry, far]) == (d, False, True)  # more than 5 days apart: ambiguous


def test_subject_must_be_linked_and_listed(obesity: MarketConfig) -> None:
    d = date(2025, 6, 2)
    events = [
        ev("s", d), ev("m", d, role="mentioned"), ev("drug", d, company="tirzepatide"),
        ev("private", d, company="boehringer"), ev("pub", d, etype=EventType.SCIENTIFIC_PUBLICATION),
        ev("dup", d, canonical=False, cluster="c_s"),
    ]
    subj = study.build_subjects(events, obesity, study.StudyDesign())
    assert sorted((o.event_id, o.symbol) for o in subj) == [("drug", "LLY"), ("s", "LLY")]
    assert next(o for o in subj if o.event_id == "s").n_co_events == 1


def test_confounding_is_two_trading_days_and_ignores_the_same_story() -> None:
    mk = lambda i, pos, cluster=None, sym="LLY", earn=False: study.Obs(  # noqa: E731
        event_id=i, cluster_id=cluster or i, company_id="x", symbol=sym, role="subject", event_type="t", polarity=0,
        event_date=date(2025, 1, 1), after_close=False, is_earnings=earn, pos=pos)
    a, b, c, d, e = mk("a", 100), mk("b", 102, earn=True), mk("c", 105), mk("d", 100, cluster="a"), mk("e", 101, sym="NVO")
    study.flag_confounded([a, b, c, d, e], 2)
    assert a.flags == ["confounded", "confounded_earnings"] and "confounded" in b.flags
    assert c.flags == [] and e.flags == []  # three days away; another firm
    assert "confounded" in d.flags  # same story as a, but b is another story within two days


# ----------------------------------------------------------------------------- statistics


def test_cluster_bootstrap_hand_check() -> None:
    # Two clusters, sums 2 and 10, sizes 2 and 1. Draws of 2 clusters with replacement:
    # (A,A) -> 4/4 = 1, (A,B),(B,A) -> 12/3 = 4, (B,B) -> 20/2 = 10: support {1, 4, 10}.
    lo, hi = study.cluster_bootstrap_ci([1.0, 1.0, 10.0], ["d1", "d1", "d2"], n_boot=4000, seed=1)
    assert (lo, hi) == (1.0, 10.0)
    lo80, hi80 = study.cluster_bootstrap_ci([1.0, 1.0, 10.0], ["d1", "d1", "d2"], n_boot=4000, seed=1, level=0.4)
    assert (lo80, hi80) == (4.0, 4.0)  # the middle 40% is the mixed draw (probability 1/2)
    assert all(np.isnan(study.cluster_bootstrap_ci([1.0, 2.0], ["d", "d"], n_boot=100, seed=1)))  # one cluster


def test_clustered_interval_is_wider_than_iid_when_days_share_a_shock() -> None:
    rng = np.random.default_rng(3)
    day = np.repeat(np.arange(12), 5)
    vals = rng.normal(0, 0.03, 12)[day] + rng.normal(0, 0.005, 60)  # strong common daily component
    lo, hi = study.cluster_bootstrap_ci(vals, day, n_boot=4000, seed=2)
    ilo, ihi = study.cluster_bootstrap_ci(vals, np.arange(60), n_boot=4000, seed=2)  # every event its own cluster
    assert (hi - lo) > 1.5 * (ihi - ilo)


def test_market_adjusted_returns_hand_check() -> None:
    firm, fac = synthetic_prices(seed=11, jumps={320: 0.08})
    ret = prepare_returns(firm, fac)
    day = ret.index[319].date()  # prices index 320 is returns row 319
    r = run_event("e", "X", ret, day, market_adjusted=True)
    assert r is not None and r.alpha == 0.0 and r.betas == {"mkt": 1.0}
    ar = ret["r"] - ret["mkt"]
    w = r.windows["[-1,+1]"]
    assert w.car == pytest.approx(float(ar.iloc[318:321].sum()), abs=1e-12)
    est = ar.iloc[319 - 250 : 319 - 10]
    assert r.sigma == pytest.approx(float(est.std(ddof=1)), rel=1e-12)
    assert w.se == pytest.approx(r.sigma * np.sqrt(3), rel=1e-12)  # no estimation-error term
    fitted = run_event("e", "X", ret, day)
    assert fitted is not None and abs(fitted.windows["[-1,+1]"].car - 0.08) < 0.03 and abs(w.car - 0.08) < 0.04


def test_small_groups_are_not_tested_and_all_is_outside_the_family(obesity: MarketConfig) -> None:
    prices, cal = prices_for(obesity)
    days = [cal[i].date() for i in range(300, 480, 12)]
    events = [ev(f"a{i}", d, etype=EventType.REGULATORY_APPROVAL) for i, d in enumerate(days[:8])]
    events += [ev(f"r{i}", d, etype=EventType.RECALL, pol=-1) for i, d in enumerate(days[8:14])]
    events += [ev(f"d{i}", d, etype=EventType.DEAL_LICENSING_MNA, pol=0) for i, d in enumerate(days[14:])]
    out = study.run_study(events, obesity, prices)
    rows = {r["group"]: r for r in out.results["by_type"]["raw_primary"]}
    assert rows["regulatory_approval"]["n"] == 8 and rows["recall"]["n"] == 6
    assert rows["deal_licensing_mna"]["n"] == 1 and rows["deal_licensing_mna"]["inferential"] is False
    assert rows["deal_licensing_mna"]["kp_p"] is None and rows["deal_licensing_mna"]["q_value"] is None
    assert study.verdict(rows["deal_licensing_mna"]) == "too few events to test"
    assert rows["ALL"]["q_value"] is None and rows["ALL"]["n"] == 15
    p = sorted([rows["regulatory_approval"]["kp_p"], rows["recall"]["kp_p"]])
    q = sorted([rows["regulatory_approval"]["q_value"], rows["recall"]["q_value"]])
    assert q == pytest.approx([min(2 * p[0], p[1]), p[1]])  # Benjamini-Hochberg with m = 2, by hand
    signed = {r["group"] for r in out.results["by_type"]["signed_primary"]}
    assert "deal_licensing_mna" not in signed  # polarity 0 is left out of the signed tables


def test_verdict_wording() -> None:
    assert study.verdict({"inferential": True, "q_value": 0.01, "kp_p": 0.004}) == "significant"
    assert study.verdict({"inferential": True, "q_value": 0.2, "kp_p": 0.03}).startswith("nominal")
    assert study.verdict({"inferential": True, "q_value": 0.6, "kp_p": 0.5}) == "not significant"


def test_study_end_to_end_on_synthetic_prices(obesity: MarketConfig) -> None:
    jump = {"LLY": {400: 0.09}}
    prices, cal = prices_for(obesity, jumps=jump)
    d0 = cal[400].date()
    events = [ev(f"l{i}", cal[i].date()) for i in range(300, 480, 20) if i != 400]
    events += [ev("big", d0), ev("near", cal[402].date(), etype=EventType.RECALL, pol=-1),
               ev("old", cal[40].date()), ev("novo", cal[330].date(), company="novo_nordisk", pol=-1),
               ev("late", cal[-2].date())]
    out = study.run_study(events, obesity, prices)
    flow = out.results["flow"]
    assert flow["skipped"] == {"insufficient_history_or_window_incomplete": 2}  # "old" and "late"
    assert flow["confounded"] == 2 and flow["primary"] == flow["analysed"] - 2
    big = next(r for r in out.event_rows if r["event_id"] == "big" and r["role"] == "subject" and r["window"] == "[-1,+1]")
    assert "confounded" in big["flags"] and big["in_primary"] is False and 0.06 < big["car"] < 0.12
    assert big["car_m2"] is not None and big["car_m3"] is not None
    assert out.results["top_events"][0]["event_id"] == "big" and out.results["top_events"][0]["url"]
    # rivals: every other listed firm once per story; LLY is contaminated as a rival of the Novo story
    # only if it has its own event within two days (it has not: 330 vs 320/340)
    rv = [r for r in out.event_rows if r["role"] == "rival" and r["window"] == "[-1,+1]"]
    assert {r["symbol"] for r in rv if r["event_id"] == "novo"} == set(study.listed_symbols(obesity).values()) - {"NVO"}
    sets = {r["group"]: r for r in out.results["spillovers"]["rows"]}
    assert sets["S2 raw"]["n"] == 1 and sets["S1 raw"]["n"] == flow["primary"] - 1
    assert sets["S1 raw"]["inferential"] and not sets["S2 raw"]["inferential"]
    # placebo dates near a real event are dropped; the report renders and carries the registration
    assert all(v["n"] > 0 for v in flow["placebo"].values())
    assert out.status["preregistration"]["commit"] == study.PREREGISTRATION_COMMIT
    text = study.render_report(out.results, {**out.status, "generated_at": "test", "synthetic_prices": True})
    assert "SYNTHETIC" in text and "not investment advice" in text and study.PREREGISTRATION_COMMIT in text
    json.dumps(out.results, allow_nan=False)  # strict JSON: no NaN reaches the site
    again = study.run_study(events, obesity, prices)
    assert again.results == out.results  # deterministic (seeded bootstrap)


def test_sanity_checks_report_direction_only(obesity: MarketConfig) -> None:
    prices, cal = prices_for(obesity, jumps={"NVO": {400: -0.15}})
    e = ev("x", cal[400].date(), company="novo_nordisk", etype=EventType.TRIAL_READOUT_POSITIVE)
    e.title = "ILLUSTRATIVE: CagriSema result in the REDEFINE 1 trial"
    design = study.StudyDesign(sanity_checks=(
        study.SanityCheck("planted fall", cal[400].date(), "NVO", r"cagrisema.*redefine", -1),
        study.SanityCheck("absent", date(2020, 1, 1), "NVO", r"nothing", 1)))
    out = study.run_study([e], obesity, prices, design=design)
    hit, miss = out.results["sanity_checks"]
    assert hit["found"] and hit["observed"] == "down" and hit["agrees"] is True and hit["polarity"] == 1
    assert miss["found"] is False and "car" not in miss


# ----------------------------------------------------------------------------- stage behaviour without prices


def _settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path, now=datetime(2026, 12, 15, tzinfo=UTC))


def test_stage_keeps_registered_results_when_the_run_has_no_prices(tmp_path: Path) -> None:
    s = _settings(tmp_path)
    store = s.store()
    store.write_events([])
    registered = {"available": True, "synthetic_prices": False, "generated_at": "earlier",
                  "preregistration": {"commit": study.PREREGISTRATION_COMMIT}}
    store.write_json("eventstudy_status.json", registered)
    store.derived("eventstudy_events.csv").write_text("event_id\n", "utf-8")
    out = stage_eventstudy(s)
    assert out["carried_over"] is True and store.derived("eventstudy_events.csv").exists()
    assert store.read_json("eventstudy_status.json") == registered  # untouched on disk


def test_stage_withdraws_real_price_results_that_are_not_registered(tmp_path: Path) -> None:
    s = _settings(tmp_path)
    store = s.store()
    store.write_events([])
    store.write_json("eventstudy_status.json", {"available": True, "synthetic_prices": False})  # old code's output
    store.derived("eventstudy_events.csv").write_text("event_id\n", "utf-8")
    out = stage_eventstudy(s)
    assert out["available"] is False and "pre-registered" in out["reason"] and out["note"] == study.WITHDRAWN_NOTE
    assert not store.derived("eventstudy_events.csv").exists()
    assert stage_eventstudy(s)["note"] == study.WITHDRAWN_NOTE  # the note survives the next price-less rebuild
