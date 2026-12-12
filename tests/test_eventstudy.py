"""Event-study tests on SYNTHETIC price series with planted jumps."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from event_radar.eventstudy import (
    EventStudyConfig,
    StudyEvent,
    align_event_day,
    cross_sectional_tests,
    flag_overlaps_and_confounds,
    prepare_returns,
    run_event,
    summarize,
)
from event_radar.eventstudy.design import collapse_same_day

from .synth import synthetic_prices

CFG = EventStudyConfig()


def _event(seed: int, jump: float, day: int = 320, **kw):
    firm, fac = synthetic_prices(seed=seed, jumps={day: jump} if jump else None, **kw)
    rets = prepare_returns(firm, fac)
    return run_event(f"e{seed}", "SYN", rets, firm.index[day].date(), CFG), firm, fac


def test_prepare_returns_basic() -> None:
    firm, fac = synthetic_prices(50)
    rets = prepare_returns(firm, fac)
    assert list(rets.columns) == ["r", "mkt", "span"]
    assert len(rets) == 49 and (rets["span"] == 1).all()
    assert rets["r"].iloc[0] == pytest.approx(np.log(firm["close"].iloc[1] / firm["close"].iloc[0]))


def test_planted_jump_is_recovered() -> None:
    res, _, _ = _event(seed=1, jump=0.08)
    assert res is not None
    assert res.betas["mkt"] == pytest.approx(1.2, abs=0.2)
    assert res.sigma == pytest.approx(0.012, rel=0.2)
    w = res.car((-1, 1))
    assert abs(w.car - 0.08) < 3 * w.se  # within sampling error of the planted jump
    assert w.t_stat > 3 and w.p_value < 0.01
    assert w.placebo_p is not None and w.placebo_p < 0.05
    assert res.ar_path[0] == pytest.approx(0.08, abs=0.03)
    assert res.car_path[10] == pytest.approx(sum(res.ar_path.values()))
    assert not res.shifted and res.n_est == 240


def test_no_jump_is_not_significant() -> None:
    res, _, _ = _event(seed=2, jump=0.0)
    assert res is not None
    assert abs(res.car((-1, 1)).t_stat) < 2.5
    assert res.car((-1, 1)).p_value > 0.01


def test_car_variance_includes_estimation_error() -> None:
    res, _, _ = _event(seed=3, jump=0.0)
    w = res.car((-1, 1))
    # se must exceed the naive sigma*sqrt(L) because alpha/beta are estimated
    assert w.se > res.sigma * np.sqrt(3)
    assert w.se < res.sigma * np.sqrt(3) * 1.1


def test_alignment_weekend_and_after_close() -> None:
    days = pd.bdate_range("2025-01-06", periods=10)  # Mon 6 Jan ...
    assert align_event_day(days, date(2025, 1, 8)) == (2, False)
    assert align_event_day(days, date(2025, 1, 11)) == (5, True)  # Saturday -> Monday
    assert align_event_day(days, date(2025, 1, 8), after_close=True) == (3, True)
    assert align_event_day(days, date(2025, 3, 1)) is None


def test_event_on_weekend_maps_to_next_trading_day() -> None:
    firm, fac = synthetic_prices(seed=4, jumps={320: 0.1})
    rets = prepare_returns(firm, fac)
    # find a planted day that is a Monday so the Saturday before maps onto it
    mondays = [i for i in range(300, 340) if firm.index[i].day_of_week == 0]
    i = mondays[0]
    firm, fac = synthetic_prices(seed=4, jumps={i: 0.1})
    rets = prepare_returns(firm, fac)
    saturday = (firm.index[i] - pd.Timedelta(days=2)).date()
    res = run_event("e", "SYN", rets, saturday, CFG)
    assert res is not None and res.shifted and res.day0 == firm.index[i].date()
    assert res.ar_path[0] == pytest.approx(0.1, abs=0.03)


def test_insufficient_history_returns_none() -> None:
    firm, fac = synthetic_prices(120, seed=5)
    rets = prepare_returns(firm, fac)
    assert run_event("e", "SYN", rets, firm.index[60].date(), CFG) is None
    # event too recent: window not complete
    assert run_event("e", "SYN", rets, firm.index[-1].date(), CFG) is None


def test_thin_trading_trade_to_trade() -> None:
    """Every third day has zero volume: returns span multiple days, beta still recovered."""
    firm, fac = synthetic_prices(seed=6, jumps={321: 0.09})
    firm = firm.copy()
    mask = np.arange(len(firm)) % 3 == 0
    mask[315:330] = False  # keep the event neighbourhood traded
    firm.loc[mask, "volume"] = 0
    rets = prepare_returns(firm, fac)
    assert (rets["span"] == 2).mean() > 0.25
    res = run_event("e", "SYN", rets, firm.index[321].date(), CFG)
    assert res is not None
    assert "thin_trading" in res.flags
    assert res.betas["mkt"] == pytest.approx(1.2, abs=0.25)
    assert res.car((-1, 1)).car == pytest.approx(0.09, abs=0.035)


def test_foreign_calendar_holidays_are_bridged() -> None:
    """Firm misses master-calendar days (foreign holiday): prices are NaN there."""
    firm, fac = synthetic_prices(seed=7)
    firm = firm.drop(firm.index[[100, 101, 200]])
    rets = prepare_returns(firm["close"], fac)
    assert rets["span"].max() == 3
    assert rets["span"].sum() == len(fac) - 1


def test_two_factor_model() -> None:
    rng = np.random.default_rng(12345)
    firm, fac = synthetic_prices(seed=8, jumps={320: 0.06})
    sector = rng.normal(0, 0.01, len(fac))
    fac = fac.assign(sector=300 * np.exp(np.cumsum(sector)))
    rets = prepare_returns(firm, fac)
    res = run_event("e", "SYN", rets, firm.index[320].date(), CFG)
    assert res is not None and res.n_params == 3
    assert set(res.betas) == {"mkt", "sector"}
    assert abs(res.betas["sector"]) < 0.3


def test_exclude_dates_shrinks_estimation_window() -> None:
    firm, fac = synthetic_prices(seed=9)
    rets = prepare_returns(firm, fac)
    excl = {d.date() for d in firm.index[100:110]}
    res = run_event("e", "SYN", rets, firm.index[320].date(), CFG, exclude_dates=excl)
    assert res is not None and res.n_est == 230


def _many(jump: float, n: int = 30, seed0: int = 100):
    out = []
    for s in range(n):
        res, _, _ = _event(seed=seed0 + s, jump=jump, start=f"20{10 + s % 12}-01-04")
        assert res is not None
        out.append(res)
    return out


def test_cross_sectional_tests_detect_planted_effect() -> None:
    cs = cross_sectional_tests(_many(0.03), (-1, 1), n_boot=500)
    assert cs is not None and cs.n == 30
    assert cs.mean_car == pytest.approx(0.03, abs=0.012)
    assert cs.patell_z > 4 and cs.bmp_t > 4 and cs.kp_t > 3
    assert cs.sign_z > 2 and cs.rank_z > 2
    assert cs.boot_lo > 0 and cs.boot_lo < cs.mean_car < cs.boot_hi
    assert cs.share_positive > 0.7


def test_cross_sectional_tests_under_null() -> None:
    cs = cross_sectional_tests(_many(0.0, seed0=500), (-1, 1), n_boot=500)
    assert cs is not None
    for z in (cs.patell_z, cs.bmp_t, cs.sign_z, cs.rank_z):
        assert abs(z) < 2.6
    assert cs.boot_lo < 0 < cs.boot_hi


def test_kp_adjustment_deflates_clustered_events() -> None:
    """Same calendar dates + a common omitted factor -> positive residual correlation."""
    rng = np.random.default_rng(0)
    n_days = 400
    common = rng.normal(0, 0.012, n_days)
    results = []
    for s in range(12):
        firm, fac = synthetic_prices(n_days, seed=900 + s)
        firm = firm.assign(close=firm["close"] * np.exp(np.cumsum(common)))
        rets = prepare_returns(firm, fac)
        results.append(run_event(f"e{s}", f"S{s}", rets, firm.index[320].date(), CFG))
    cs = cross_sectional_tests(results, (-1, 1), n_boot=200)
    assert cs is not None and cs.mean_resid_corr > 0.2
    assert abs(cs.kp_t) < abs(cs.bmp_t)


def test_summarize_by_group() -> None:
    res = _many(0.03, n=10) + _many(0.0, n=10, seed0=700)
    groups = ["approval"] * 10 + ["other"] * 10
    df = summarize(res, groups, [(-1, 1), (0, 5)], n_boot=200)
    assert set(df["group"]) == {"approval", "other"}
    assert len(df) == 4
    a = df[(df.group == "approval") & (df.window == "[-1,+1]")].iloc[0]
    assert a["n"] == 10 and a["mean_car"] > 0.015


def test_overlap_and_confound_flags() -> None:
    cal = pd.bdate_range("2025-01-06", periods=30)

    def ev(i: int, day: int, cluster: str, **kw) -> StudyEvent:
        return StudyEvent(event_id=f"e{i}", cluster_id=cluster, company_id="c", symbol="AAA",
                          event_date=cal[day].date(), event_type="other", **kw)

    events = [ev(1, 5, "A"), ev(2, 6, "B", is_earnings=True), ev(3, 7, "C"), ev(4, 20, "D"),
              ev(5, 5, "A")]
    flag_overlaps_and_confounds(events, cal, window=(-1, 1), confound_days=1)
    by = {e.event_id: e for e in events}
    assert {"overlapping", "confounded", "confounded_earnings"} <= set(by["e1"].flags)
    assert "confounded" in by["e2"].flags and "confounded_earnings" not in by["e2"].flags
    assert "overlapping" in by["e3"].flags  # 2 days from e1, windows intersect
    assert by["e4"].flags == []
    collapsed = collapse_same_day(events)
    assert len(collapsed) == 4
    assert any(c.co_events for c in collapsed)


def test_config_validation() -> None:
    with pytest.raises(ValueError):
        EventStudyConfig(est_end=-1, windows=((-1, 1),))
