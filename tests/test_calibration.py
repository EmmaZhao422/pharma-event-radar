"""Negative-control calibration and class-excluded background, against hand computations."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime

import numpy as np
import pytest
from scipy import stats

from event_radar.entities import EntityLinker
from event_radar.net import ReplayClient
from event_radar.pipeline import _pair_caveat
from event_radar.signals import (
    Contingency,
    EmpiricalNull,
    calibrate,
    class_excluded_table,
    fit_empirical_null,
    log_ror_se,
    ror,
)
from event_radar.sources import source_by_id
from event_radar.sources.base import FetchContext
from event_radar.storage import DataStore


def test_empirical_null_closed_form_with_equal_standard_errors() -> None:
    # With equal s the ML estimates are: mu = mean(theta), tau^2 = max(0, popvar(theta) - s^2).
    # theta = (-0.2, 0, 0.1, 0.3, 0.3): mean 0.1; squared deviations .09 .01 0 .04 .04 -> popvar 0.036
    # tau^2 = 0.036 - 0.1^2 = 0.026 -> tau = 0.161245
    null = fit_empirical_null([-0.2, 0.0, 0.1, 0.3, 0.3], [0.1] * 5)
    assert null is not None and null.n == 5
    assert null.mu == pytest.approx(0.1, abs=1e-6)
    assert null.tau == pytest.approx(math.sqrt(0.026), abs=1e-5)
    assert null.median_ror == pytest.approx(math.exp(0.1), abs=1e-5)


def test_empirical_null_has_no_extra_spread_when_sampling_error_explains_it() -> None:
    # popvar = 0.0002 < s^2 = 0.04 -> tau = 0; mu is the precision-weighted mean (equal weights here)
    null = fit_empirical_null([0.01, -0.01, 0.02, -0.02, 0.0, 0.0], [0.2] * 6)
    assert null is not None and null.tau == pytest.approx(0.0, abs=1e-4) and null.mu == pytest.approx(0.0, abs=1e-9)


def test_empirical_null_weights_precise_controls_more_and_needs_five() -> None:
    assert fit_empirical_null([0.1, 0.2, 0.3, 0.4], [0.1] * 4) is None
    assert fit_empirical_null([0.1, float("nan"), 0.3, 0.4, 0.2], [0.1] * 5) is None  # NaN dropped -> 4 left
    # tau = 0 by construction (identical values except one very imprecise outlier)
    null = fit_empirical_null([0.0, 0.0, 0.0, 0.0, 0.0, 3.0], [0.05, 0.05, 0.05, 0.05, 0.05, 5.0])
    assert null is not None and abs(null.mu) < 0.01  # the outlier with s = 5 barely moves the mean


def test_empirical_null_recovers_planted_parameters() -> None:
    rng = np.random.default_rng(7)  # SYNTHETIC negative controls: mu = -0.9, tau = 0.3
    s = rng.uniform(0.05, 0.25, 400)
    theta = rng.normal(-0.9, np.sqrt(0.3 ** 2 + s ** 2))
    null = fit_empirical_null(theta, s)
    assert null is not None
    assert null.mu == pytest.approx(-0.9, abs=0.05) and null.tau == pytest.approx(0.3, abs=0.04)


def test_calibrate_hand_computed() -> None:
    # null: median ROR 0.4, tau 0.3. Observed ROR 0.8 with s = 0.05.
    # sd = sqrt(0.09 + 0.0025) = 0.3041381; z = ln(0.8/0.4)/sd = 0.6931472/0.3041381 = 2.279054
    # calibrated ROR = 2.0; 1.959964*sd = 0.596100; exp(0.5961) = e^0.5 * e^0.0961 = 1.648721*1.100869 = 1.815026
    # CI = (2/1.815026, 2*1.815026) = (1.10191, 3.63005); p = 2*(1-Phi(2.279054))
    null = EmpiricalNull(mu=math.log(0.4), tau=0.3, n=20)
    c = calibrate(math.log(0.8), 0.05, null)
    assert c.z == pytest.approx(2.279054, abs=1e-5)
    assert c.ror.value == pytest.approx(2.0)
    assert c.ror.lower == pytest.approx(1.10191, abs=1e-4) and c.ror.upper == pytest.approx(3.63005, abs=1e-4)
    assert c.p_value == pytest.approx(2 * stats.norm.sf(2.279054), rel=1e-5) and 0.02 < c.p_value < 0.03
    # with a null centred on 1 and no extra spread, calibration changes nothing
    same = calibrate(math.log(0.8), 0.05, EmpiricalNull(0.0, 0.0, 20))
    assert same.ror.value == pytest.approx(0.8) and same.ror.lower == pytest.approx(0.8 * math.exp(-1.959964 * 0.05))


def test_class_excluded_table_hand_computed() -> None:
    # drug: 10 of 100 reports mention R. Database: N = 10000, 50 mention R.
    # usual comparator: c = 50-10 = 40, d = 10000-100-50+10 = 9860 -> ROR = 10*9860/(90*40) = 27.389
    # class (drug + relatives): 400 reports, 30 with R -> comparator without the class:
    #   c = 50-30 = 20, d = (10000-400) - 20 = 9580 -> ROR = 10*9580/(90*20) = 53.222
    usual = Contingency.from_margins(10, 100, 50, 10000)
    assert ror(usual).value == pytest.approx(27.3889, abs=1e-3)
    t = class_excluded_table(10, 100, 50, 10000, a_class=30, n_class=400)
    assert (t.a, t.b, t.c, t.d) == (10, 90, 20, 9580)
    assert ror(t).value == pytest.approx(53.2222, abs=1e-3)
    theta, se = log_ror_se(t)
    assert theta == pytest.approx(math.log(53.2222), abs=1e-4)
    assert se == pytest.approx(math.sqrt(1 / 10 + 1 / 90 + 1 / 20 + 1 / 9580))
    # a class that is only the drug itself reproduces the usual table
    assert class_excluded_table(10, 100, 50, 10000, a_class=10, n_class=100) == usual
    with pytest.raises(ValueError):
        class_excluded_table(10, 100, 50, 10000, a_class=5, n_class=400)   # class smaller than its member
    with pytest.raises(ValueError):
        class_excluded_table(10, 100, 50, 10000, a_class=60, n_class=400)  # more class reports of R than reports of R


def test_row_caveats() -> None:
    base = {"ror": 0.81, "ror_cal": 2.04, "ror_cal_lo": 1.17, "ror_cal_hi": 3.54, "signal": False}
    assert "not reassurance" in _pair_caveat(base)
    assert "neither a signal nor evidence of safety" in _pair_caveat({**base, "ror_cal": 0.42, "ror_cal_lo": 0.05})
    weak = {"ror": 1.4, "ror_cal": 1.15, "ror_cal_lo": 0.71, "ror_cal_hi": 1.86, "signal": True}
    assert "not distinguishable from unrelated reactions" in _pair_caveat(weak)
    jump = {"ror": 105.7, "cp_direction": "up", "cp_p_value": 0.002, "cp_q_value": 0.0025, "cp_quarter": "2024Q3"}
    assert "2024Q3" in _pair_caveat(jump) and "publicity" in _pair_caveat(jump)
    assert _pair_caveat({**jump, "cp_q_value": 0.2}) == ""          # does not survive FDR control
    assert _pair_caveat({"ror": 9.0, "ror_cal": 8.9, "ror_cal_lo": 5.4, "ror_cal_hi": 14.6, "signal": True}) == ""
    assert "negative-control" in _pair_caveat({"ror": 1.0, "is_negative_control": True})


def _faers_ctx(tmp_path, obesity, fixtures_dir) -> FetchContext:
    now = datetime(2026, 12, 12, tzinfo=UTC)
    return FetchContext(client=ReplayClient(fixtures_dir, now=now), market=obesity, store=DataStore(tmp_path),
                        now=now, since=date(2024, 12, 1), linker=EntityLinker(obesity), offline=True)


def test_faers_adapter_fetches_class_counts_and_tops_up_old_snapshots(tmp_path, obesity, fixtures_dir) -> None:
    ctx = _faers_ctx(tmp_path, obesity, fixtures_dir)
    adapter = source_by_id("faers")
    records = list(adapter.fetch(ctx))
    kinds = [r.kind for r in records]
    assert kinds.count("faers_class_dates") == 1
    assert kinds.count("faers_class_pair_dates") == len(obesity.safety.watchlist_reactions)
    cls = next(r for r in records if r.kind == "faers_class_dates")
    assert sum(x["count"] for x in cls.payload["results"]) == 315323  # real capture, FAERS version 2026-10-28
    ige = next(r for r in records if r.kind == "faers_class_pair_dates" and r.payload["reaction"] == "IMPAIRED GASTRIC EMPTYING")
    assert sum(x["count"] for x in ige.payload["results"]) == 5766
    full_requests = ctx.client.request_count
    assert list(adapter.fetch(ctx)) == []  # same version, schema 2: one version check, nothing else

    # a snapshot stored before class counts existed (no "schema" key) is topped up, not refetched
    ctx.store.save_state("faers/obesity.json", {"version": "2026-10-28", "start": "20180101"})
    before = ctx.client.request_count
    top_up = list(adapter.fetch(ctx))
    assert {r.kind for r in top_up} == {"faers_class_dates", "faers_class_pair_dates"}
    n_requests = ctx.client.request_count - before
    assert n_requests == 2 + len(obesity.safety.watchlist_reactions) < full_requests / 3
    assert ctx.store.load_state("faers/obesity.json")["schema"] == 2


# ---------------------------------------------------------------- sensitivity to the control list (round 2)


def test_null_family_leave_one_out_by_hand() -> None:
    """Equal standard errors and tau = 0: mu is the plain mean, so every leave-one-out mu is a mean of five."""
    from event_radar.signals import null_family

    theta = [0.10, 0.10, 0.10, 0.10, 0.10, 0.70]          # five identical controls and one outlier
    se = [1.0] * 6                                         # so large that the ML estimate of tau is 0
    fam = null_family(list("abcdef"), theta, se, n_sub=50, seed=1)
    assert fam is not None and fam.full.tau == pytest.approx(0.0, abs=1e-6)
    assert fam.full.mu == pytest.approx(0.2)               # (5 * 0.1 + 0.7) / 6
    mus = [n.mu for n in fam.leave_one_out]
    assert mus[:5] == pytest.approx([0.22] * 5)            # (4 * 0.1 + 0.7) / 5
    assert mus[5] == pytest.approx(0.10)                   # without the outlier
    name, shift = fam.most_influential
    assert name == "f" and shift == pytest.approx(-0.10)
    lo, hi = fam.loo_median_ror_range
    assert (lo, hi) == pytest.approx((math.exp(0.10), math.exp(0.22)))
    assert fam.half_lists == ()                            # half of six is below the five-control minimum
    # exactly five controls: a null, but nothing to leave out
    five = null_family(list("abcde"), theta[:5], se[:5])
    assert five is not None and five.leave_one_out == () and five.most_influential == ("", 0.0)
    assert null_family(list("abcd"), theta[:4], se[:4]) is None
    # unusable controls (non-finite estimate) are dropped together with their names
    odd = null_family(list("abcdefg"), [*theta, float("nan")], [*se, 1.0])
    assert odd is not None and odd.names == tuple("abcdef")


def test_half_lists_are_seeded_and_have_half_the_controls() -> None:
    from event_radar.signals import null_family

    rng = np.random.default_rng(0)
    theta = rng.normal(-0.9, 0.3, 20)
    se = np.full(20, 0.05)
    names = [f"c{i}" for i in range(20)]
    a, b = null_family(names, theta, se, n_sub=200, seed=7), null_family(names, theta, se, n_sub=200, seed=7)
    assert a is not None and b is not None
    assert [n.mu for n in a.half_lists] == [n.mu for n in b.half_lists] and len(a.half_lists) == 200
    assert {n.n for n in a.half_lists} == {10} and {n.n for n in a.leave_one_out} == {19}
    lo, hi = a.half_median_ror_interval
    assert lo < a.full.median_ror < hi                      # half-lists scatter around the full fit ...
    loo_lo, loo_hi = a.loo_median_ror_range
    assert lo < loo_lo and loo_hi < hi                      # ... more widely than leave-one-out does


def test_calibration_stability_separates_robust_from_fragile_verdicts() -> None:
    from event_radar.signals import calibration_stability, null_family

    rng = np.random.default_rng(1)
    theta = rng.normal(0.0, 0.25, 20)                       # controls centred on ROR 1 with real spread
    se = np.full(20, 0.05)
    fam = null_family([f"c{i}" for i in range(20)], theta, se, n_sub=400, seed=0)
    assert fam is not None
    strong = calibration_stability(math.log(8.0), 0.05, fam)        # far above the null
    assert strong.exceeds_full and strong.exceeds_all_loo and strong.stability == 1.0 and strong.robust
    assert strong.ror_cal_loo_min <= math.exp(math.log(8.0) - fam.full.mu) <= strong.ror_cal_loo_max
    null_like = calibration_stability(fam.full.mu, 0.05, fam)       # sits in the middle of the null
    assert not null_like.exceeds_full and null_like.stability == 0.0 and null_like.robust
    # an estimate placed exactly where the full-list lower bound is just above 1: fragile by construction
    sd = math.sqrt(fam.full.tau ** 2 + 0.05 ** 2)
    edge = calibration_stability(fam.full.mu + 1.959964 * sd + 0.01, 0.05, fam)
    assert edge.exceeds_full and 0.0 < edge.stability < 1.0 and not edge.robust


def test_signals_stage_reports_control_list_sensitivity(tmp_path, fixtures_dir, repo_root) -> None:
    """End to end on the real FAERS captures: columns, per-drug summary and the generated caveat."""
    import json

    import pandas as pd

    from event_radar.cli import main

    args = ["--offline", "--data-dir", str(tmp_path / "data"), "--site-out", str(tmp_path / "site"),
            "--markets-dir", str(repo_root / "markets"), "--fixtures", str(fixtures_dir),
            "--gold-dir", str(repo_root / "gold")]
    for stage in ("ingest", "signals"):
        assert main([stage, *args, *(["--only", "faers"] if stage == "ingest" else [])]) == 0
    table = pd.read_csv(tmp_path / "data" / "derived" / "signals.csv")
    assert {"ror_cal_loo_min", "ror_cal_loo_max", "cal_stability", "cal_robust"} <= set(table.columns)
    done = table[table["ror_cal"].notna()]
    assert len(done) and (done["ror_cal_loo_min"] <= done["ror_cal"] + 1e-9).all()
    assert (done["ror_cal"] <= done["ror_cal_loo_max"] + 1e-9).all()
    meta = json.loads((tmp_path / "data" / "derived" / "signals_meta.json").read_text("utf-8"))
    nc = meta["negative_controls"]
    assert "leave-one-out" in nc["sensitivity_method"]
    sens = [v["sensitivity"] for v in nc["per_drug"].values() if "sensitivity" in v]
    assert sens and all(s["loo_median_ror"][0] <= s["loo_median_ror"][1] for s in sens)
    assert all(s["watchlist_above_null_robust"] <= s["watchlist_above_null"] <= s["watchlist_pairs"] for s in sens)
    assert any("Sensitivity to that list" in c for c in meta["caveats"])
