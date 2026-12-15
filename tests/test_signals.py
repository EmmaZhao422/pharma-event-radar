"""Disproportionality statistics checked against hand-computed values.

Worked example used throughout (hand computation in the comments):

              reaction   other
    drug          20       80      | 100
    others       100     9800      | 9900
                 120     9880      | 10000
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from event_radar.signals import (
    Contingency,
    analyze_pairs,
    benjamini_hochberg,
    binomial_changepoint,
    chi_square,
    classify_trend,
    ebgm,
    fit_gamma_poisson,
    information_component,
    prr,
    ror,
    sliced_ic,
    to_quarter,
)
from event_radar.signals.disproportionality import GammaPoissonPrior

T = Contingency(20, 80, 100, 9800)


def test_from_margins_matches_cells() -> None:
    assert Contingency.from_margins(20, 100, 120, 10000) == T
    assert T.expected == pytest.approx(100 * 120 / 10000)  # 1.2


def test_negative_cell_rejected() -> None:
    with pytest.raises(ValueError):
        Contingency.from_margins(5, 4, 10, 100)


def test_prr_hand_computed() -> None:
    # PRR = (20/100) / (100/9900) = 19.8
    # SE(ln PRR) = sqrt(1/20 - 1/100 + 1/100 - 1/9900) = sqrt(0.0498990) = 0.223381
    est = prr(T)
    assert est.value == pytest.approx(19.8)
    se = 0.223381
    assert est.lower == pytest.approx(19.8 * math.exp(-1.959964 * se), rel=1e-4)  # 12.78
    assert est.upper == pytest.approx(19.8 * math.exp(1.959964 * se), rel=1e-4)  # 30.68
    assert 12.7 < est.lower < 12.9 and 30.5 < est.upper < 30.8


def test_ror_hand_computed() -> None:
    # ROR = 20*9800 / (80*100) = 24.5
    # SE(ln ROR) = sqrt(1/20 + 1/80 + 1/100 + 1/9800) = sqrt(0.0726020) = 0.269448
    est = ror(T)
    assert est.value == pytest.approx(24.5)
    assert est.lower == pytest.approx(24.5 * math.exp(-1.959964 * 0.269448), rel=1e-4)  # 14.45
    assert est.upper == pytest.approx(24.5 * math.exp(1.959964 * 0.269448), rel=1e-4)  # 41.54


def test_chi_square_matches_formula_and_scipy() -> None:
    # Yates: N (|ad - bc| - N/2)^2 / (r1 r2 c1 c2)
    #      = 10000 * (188000 - 5000)^2 / (100 * 9900 * 120 * 9880) = 285.32
    stat, p = chi_square(T, yates=True)
    assert stat == pytest.approx(10000 * 183000**2 / (100 * 9900 * 120 * 9880))
    ref = stats.chi2_contingency([[20, 80], [100, 9800]], correction=True)
    assert stat == pytest.approx(ref.statistic)
    assert p == pytest.approx(ref.pvalue)
    stat_nc, _ = chi_square(T, yates=False)
    assert stat_nc == pytest.approx(stats.chi2_contingency([[20, 80], [100, 9800]], correction=False).statistic)


def test_information_component_hand_computed() -> None:
    # E = 1.2 ; IC = log2((20 + .5) / (1.2 + .5)) = log2(12.0588) = 3.5920
    est = information_component(T)
    assert est.value == pytest.approx(math.log2(20.5 / 1.7))
    assert est.value == pytest.approx(3.592, abs=1e-3)
    # exact gamma interval: posterior Gamma(20.5, rate 1.7)
    lo = stats.gamma.ppf(0.025, 20.5, scale=1 / 1.7)
    assert est.lower == pytest.approx(math.log2(lo))
    assert est.lower < est.value < est.upper
    assert est.lower > 0


def test_ic_shrinks_small_counts_toward_zero() -> None:
    # one report where 0.01 were expected: raw log2(O/E) = 6.6, shrunk IC = log2(1.5/0.51) = 1.56
    t = Contingency.from_margins(1, 10, 10, 10000)
    est = information_component(t)
    assert est.value == pytest.approx(math.log2(1.5 / 0.51))
    assert est.lower < 0  # not a signal on one report


def test_null_table_gives_no_association() -> None:
    t = Contingency(10, 90, 1000, 9000)  # identical proportions
    assert prr(t).value == pytest.approx(1.0)
    assert ror(t).value == pytest.approx(1.0)
    assert chi_square(t, yates=False)[0] == pytest.approx(0.0)
    assert abs(information_component(t).value) < 0.1


def test_zero_cell_uses_haldane_correction() -> None:
    t = Contingency(5, 95, 0, 900)
    est = ror(t)
    assert math.isfinite(est.value)
    assert est.value == pytest.approx((5.5 * 900.5) / (95.5 * 0.5))


def test_benjamini_hochberg_hand_computed() -> None:
    # p sorted: .01 .02 .03 .04 .05 ; m=5 ; p*m/rank = .05 .05 .05 .05 .05
    assert benjamini_hochberg([0.01, 0.02, 0.03, 0.04, 0.05]) == pytest.approx([0.05] * 5)
    # classic example: (.005, .01, .03, .04) -> (.02, .02, .04, .04)
    q = benjamini_hochberg([0.04, 0.005, 0.03, 0.01])
    assert q == pytest.approx([0.04, 0.02, 0.04, 0.02])
    q = benjamini_hochberg([0.5, float("nan"), 0.01])
    assert math.isnan(q[1]) and q[2] == pytest.approx(0.02)


def test_ebgm_posterior_formula() -> None:
    prior = GammaPoissonPrior(alpha=2.0, beta=2.0)
    est = ebgm(20, 1.2, prior)
    # posterior Gamma(22, rate 3.2); geometric mean = exp(digamma(22)) / 3.2
    from scipy.special import digamma

    assert est.value == pytest.approx(math.exp(digamma(22.0)) / 3.2)
    assert est.lower == pytest.approx(stats.gamma.ppf(0.05, 22, scale=1 / 3.2))
    assert est.lower < est.value < est.upper
    # shrinkage: EBGM is below the raw O/E of 16.7
    assert est.value < 20 / 1.2


def test_gamma_poisson_fit_recovers_planted_prior() -> None:
    """SYNTHETIC data: lambda ~ Gamma(2, rate 2), O ~ Poisson(lambda * E)."""
    rng = np.random.default_rng(42)
    e = rng.uniform(0.5, 30, size=6000)
    lam = rng.gamma(shape=2.0, scale=1 / 2.0, size=e.size)
    o = rng.poisson(lam * e)
    full = fit_gamma_poisson(o, e, truncated=False)
    assert full.alpha == pytest.approx(2.0, rel=0.12)
    assert full.beta == pytest.approx(2.0, rel=0.12)
    trunc = fit_gamma_poisson(o[o >= 1], e[o >= 1], truncated=True)
    assert trunc.alpha == pytest.approx(2.0, rel=0.2)
    assert trunc.mean == pytest.approx(1.0, rel=0.1)


def test_gamma_poisson_fit_falls_back_with_few_pairs() -> None:
    prior = fit_gamma_poisson([3, 4], [1.0, 2.0])
    assert not prior.converged and prior.alpha == 0.5


def test_analyze_pairs_flags_planted_signal() -> None:
    """SYNTHETIC table: one strongly disproportionate pair among null pairs."""
    rng = np.random.default_rng(1)
    n_total, n_drug = 1_000_000, 20_000
    rows = []
    for i in range(40):
        n_reac = int(rng.integers(2_000, 40_000))
        a = rng.poisson(n_drug * n_reac / n_total)
        rows.append({"drug": "D", "reaction": f"R{i}", "a": max(a, 1), "n_drug": n_drug,
                     "n_reaction": n_reac, "n_total": n_total})
    rows.append({"drug": "D", "reaction": "PLANTED", "a": 400, "n_drug": n_drug,
                 "n_reaction": 5_000, "n_total": n_total})  # expected 100
    out = analyze_pairs(pd.DataFrame(rows))
    top = out.iloc[0]
    assert top["reaction"] == "PLANTED" and bool(top["signal"])
    assert top["n_flags"] == 4
    assert out["signal"].sum() <= 3  # FDR control keeps false positives rare
    assert set(out.columns) >= {"prr", "ror", "ic025", "eb05", "q_value"}


def test_analyze_pairs_drops_impossible_rows_and_handles_empty() -> None:
    bad = pd.DataFrame([{"drug": "D", "reaction": "R", "a": 50, "n_drug": 10, "n_reaction": 60, "n_total": 100}])
    assert analyze_pairs(bad).empty


def test_to_quarter_from_openfda_shape() -> None:
    q = to_quarter([{"time": "20260630", "count": 5}, {"time": "20260701", "count": 2},
                    {"time": "20260930", "count": 3}])
    assert q.to_dict() == {"2026Q2": 5.0, "2026Q3": 5.0}


def _sliced(a_vals: list[int]) -> pd.DataFrame:
    qs = [f"{y}Q{k}" for y in (2024, 2025) for k in (1, 2, 3, 4)][: len(a_vals)]
    a = pd.Series(a_vals, index=qs, dtype=float)
    n_drug = pd.Series(1000.0, index=qs)
    n_reac = pd.Series(2000.0, index=qs)
    n_tot = pd.Series(400_000.0, index=qs)
    return sliced_ic(a, n_drug, n_reac, n_tot)  # expected 5 per quarter


def test_sliced_ic_and_trend_labels() -> None:
    """SYNTHETIC quarterly counts; expected count is 5 per quarter."""
    emerging = _sliced([4, 5, 6, 5, 4, 6, 30, 45])
    assert list(emerging.columns)[:2] == ["quarter", "a"]
    assert emerging["cum_ic025"].iloc[0] < 0 < emerging["cum_ic025"].iloc[-1]
    assert classify_trend(emerging) == "newly_emerging"
    assert classify_trend(_sliced([30, 30, 30, 30, 30, 30, 30, 30])) == "established"
    assert classify_trend(_sliced([5, 4, 6, 5, 5, 4, 6, 5])) == "none"
    assert classify_trend(_sliced([40, 5, 1, 1, 1, 1, 1, 1])) == "receded"


def test_changepoint_detects_planted_shift() -> None:
    """SYNTHETIC: proportion jumps from 1% to 3% at index 6."""
    rng = np.random.default_rng(7)
    n = np.full(12, 5000)
    k = np.concatenate([rng.binomial(5000, 0.01, 6), rng.binomial(5000, 0.03, 6)])
    cp = binomial_changepoint(k, n, labels=[f"q{i}" for i in range(12)], n_boot=299)
    assert cp is not None and cp.index == 6 and cp.label == "q6"
    assert cp.increased and cp.p_value < 0.01
    assert cp.p_before == pytest.approx(0.01, abs=0.004)


def test_changepoint_null_is_not_significant() -> None:
    """SYNTHETIC: constant proportion; bootstrap p-value should be unremarkable."""
    rng = np.random.default_rng(3)
    n = np.full(12, 5000)
    k = rng.binomial(5000, 0.02, 12)
    cp = binomial_changepoint(k, n, n_boot=299)
    assert cp is None or cp.p_value > 0.05


def test_changepoint_too_short() -> None:
    assert binomial_changepoint([1, 2, 3], [10, 10, 10]) is None


def test_neg_log10_p_matches_p_value_and_survives_underflow() -> None:
    from event_radar.signals.disproportionality import neg_log10_p_chi2

    stat, p = chi_square(Contingency(12, 88, 100, 9800), yates=False)
    assert neg_log10_p_chi2(stat) == pytest.approx(-math.log10(p), rel=1e-9)
    assert neg_log10_p_chi2(0.0) == pytest.approx(0.0)
    big = neg_log10_p_chi2(200_000.0)  # the plain p-value is exactly 0.0 here
    assert math.isfinite(big) and big > 40_000


def test_prior_fitted_on_a_wider_set_shrinks_more_than_on_selected_pairs() -> None:
    """Review round 1, S4: a prior fitted to pairs chosen for being frequent is centred too high."""
    rng = np.random.default_rng(5)
    n_total, n_drug = 1_000_000.0, 20_000.0
    n_reaction = rng.integers(200, 20_000, size=600).astype(float)
    lam = rng.gamma(shape=1.0, scale=1.0, size=600)                 # true relative reporting rates, mean 1
    a = rng.poisson(lam * n_drug * n_reaction / n_total).astype(float)
    wide = pd.DataFrame({"drug": "d", "reaction": [f"r{i}" for i in range(600)], "a": a, "n_drug": n_drug,
                         "n_reaction": n_reaction, "n_total": n_total})
    wide = wide[wide["a"] > 0]
    shown = wide.sort_values("a", ascending=False).head(60)         # "top reactions": selected on the outcome
    selected = analyze_pairs(shown)
    widened = analyze_pairs(shown, prior_pairs=wide)
    p_sel, p_wide = selected.attrs["prior"], widened.attrs["prior"]
    assert p_wide.n_pairs == len(wide) and p_sel.n_pairs == 60
    assert p_wide.mean == pytest.approx(1.0, abs=0.25)              # recovers the generating mean
    assert p_sel.mean > p_wide.mean                                 # selection pushes the prior up
    # the other columns do not depend on the prior
    cols = ["prr", "ror", "ic", "ic025", "q_value", "signal"]
    pd.testing.assert_frame_equal(selected[cols], widened[cols])
    # fewer than five prior pairs: fall back to the displayed pairs
    assert analyze_pairs(shown, prior_pairs=wide.head(3)).attrs["prior"].n_pairs == 60
