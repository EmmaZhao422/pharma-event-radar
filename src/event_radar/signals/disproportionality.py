"""Disproportionality analysis for drug-reaction pairs.

Everything is computed from the classic 2x2 table of *reports*::

                      reaction R    not R
        drug D            a           b        a + b = reports mentioning D
        all other drugs   c           d        c + d = reports not mentioning D
                         a + c       b + d     N

Implemented measures (formulas and references in ``docs/methodology.md``):

* PRR with log-normal 95% CI (Evans et al. 2001)
* ROR with log-normal 95% CI (van Puijenbroek et al. 2002)
* Pearson chi-square with Yates continuity correction
* Information Component with shrinkage and exact gamma credibility interval
  (Bate et al. 1998; Norén, Hopstadius & Bate 2013)
* Gamma-Poisson shrinkage (single-gamma empirical Bayes, a simplified relative of
  DuMouchel's MGPS): EBGM and EB05
* Benjamini-Hochberg false-discovery-rate control across pairs

These are hypothesis-*generating* statistics on spontaneous reports. They do not
estimate incidence or risk; see the caveats in ``CAVEATS``.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import optimize, special, stats

CAVEATS: list[str] = [
    "A reporting ratio of 100 does not mean a 100-fold risk, and no number on this page shows that a drug caused "
    "a reaction. This is not medical advice: do not start, stop or change a medicine because of it.",
    "Publicity generates reports (stimulated reporting): after a widely covered study, a regulator's statement or "
    "litigation advertising, reports naming that drug and reaction rise sharply although nothing about the drug changed.",
    "Spontaneous reports have no exposure denominator: disproportionality is not incidence or relative risk.",
    "Reporting is voluntary and biased: notoriety (media/regulatory attention), litigation and the Weber "
    "effect (reporting peaks in the first years after launch) inflate counts independent of true risk.",
    "FAERS contains duplicate and follow-up reports; openFDA counts are not de-duplicated at case level.",
    "A report lists suspect *and* concomitant drugs and does not establish causation; indication "
    "symptoms are often reported as reactions (confounding by indication).",
    "Drug-name matching relies on openFDA harmonization; compounded and misattributed products are mixed in.",
    "Masking: a very frequently reported drug-reaction pair in the background can hide signals for other drugs.",
    "Many pairs are tested; q-values control the false discovery rate under assumptions that correlated "
    "reaction terms only approximately satisfy.",
]


@dataclass(frozen=True)
class Contingency:
    """2x2 report-count table for one drug-reaction pair."""

    a: float
    b: float
    c: float
    d: float

    def __post_init__(self) -> None:
        if min(self.a, self.b, self.c, self.d) < 0:
            raise ValueError(f"negative cell in contingency table: {self}")

    @classmethod
    def from_margins(cls, a: float, n_drug: float, n_reaction: float, n_total: float) -> Contingency:
        """Build the table from the pair count and the three marginal totals."""
        b = n_drug - a
        c = n_reaction - a
        d = n_total - n_drug - n_reaction + a
        return cls(a, b, c, d)

    @property
    def n(self) -> float:
        return self.a + self.b + self.c + self.d

    @property
    def expected(self) -> float:
        """Expected count of the pair under independence."""
        return (self.a + self.b) * (self.a + self.c) / self.n if self.n > 0 else float("nan")

    def corrected(self) -> Contingency:
        """Haldane-Anscombe correction: add 0.5 to every cell if any cell is zero."""
        if min(self.a, self.b, self.c, self.d) > 0:
            return self
        return Contingency(self.a + 0.5, self.b + 0.5, self.c + 0.5, self.d + 0.5)


@dataclass(frozen=True)
class Estimate:
    """Point estimate with a confidence/credibility interval."""

    value: float
    lower: float
    upper: float


def _z(level: float) -> float:
    return float(stats.norm.ppf(0.5 + level / 2.0))


def prr(t: Contingency, level: float = 0.95) -> Estimate:
    """Proportional reporting ratio ``[a/(a+b)] / [c/(c+d)]`` with log-normal CI."""
    t = t.corrected()
    value = (t.a / (t.a + t.b)) / (t.c / (t.c + t.d))
    se = math.sqrt(1 / t.a - 1 / (t.a + t.b) + 1 / t.c - 1 / (t.c + t.d))
    z = _z(level)
    return Estimate(value, value * math.exp(-z * se), value * math.exp(z * se))


def ror(t: Contingency, level: float = 0.95) -> Estimate:
    """Reporting odds ratio ``ad/bc`` with Woolf log-normal CI."""
    t = t.corrected()
    value = (t.a * t.d) / (t.b * t.c)
    se = math.sqrt(1 / t.a + 1 / t.b + 1 / t.c + 1 / t.d)
    z = _z(level)
    return Estimate(value, value * math.exp(-z * se), value * math.exp(z * se))


def log_ror_se(t: Contingency) -> tuple[float, float]:
    """``(log ROR, Woolf standard error)`` with the same zero-cell correction as :func:`ror`."""
    t = t.corrected()
    return math.log((t.a * t.d) / (t.b * t.c)), math.sqrt(1 / t.a + 1 / t.b + 1 / t.c + 1 / t.d)


def chi_square(t: Contingency, yates: bool = True) -> tuple[float, float]:
    """Pearson chi-square (1 df) for the 2x2 table; returns ``(statistic, p_value)``."""
    n = t.n
    r1, r2, c1, c2 = t.a + t.b, t.c + t.d, t.a + t.c, t.b + t.d
    denom = r1 * r2 * c1 * c2
    if denom == 0:
        return 0.0, 1.0
    diff = abs(t.a * t.d - t.b * t.c)
    if yates:
        diff = max(0.0, diff - n / 2.0)
    stat = n * diff * diff / denom
    return float(stat), float(stats.chi2.sf(stat, df=1))


def neg_log10_p_chi2(stat: float) -> float:
    """``-log10`` of the 1-df chi-square tail probability, accurate for huge statistics.

    Uses ``P(chi2_1 > x) = 2 * Phi(-sqrt(x))`` in log space, so it stays finite where
    the ordinary p-value underflows to zero.
    """
    return float(-(math.log(2.0) + special.log_ndtr(-math.sqrt(max(stat, 0.0)))) / math.log(10.0))


def information_component(t: Contingency, level: float = 0.95) -> Estimate:
    """Shrunk Information Component ``log2((O + 1/2) / (E + 1/2))``.

    The interval is the exact credibility interval of Norén et al. (2013): the
    observed-to-expected ratio has posterior ``Gamma(O + 1/2, rate = E + 1/2)``.
    ``lower`` is the widely used IC025 when ``level=0.95``.
    """
    o, e = t.a, t.expected
    value = math.log2((o + 0.5) / (e + 0.5))
    lo_q, hi_q = (1 - level) / 2, 1 - (1 - level) / 2
    lo = stats.gamma.ppf(lo_q, o + 0.5, scale=1.0 / (e + 0.5))
    hi = stats.gamma.ppf(hi_q, o + 0.5, scale=1.0 / (e + 0.5))
    return Estimate(value, math.log2(lo), math.log2(hi))


# --------------------------------------------------------------------------- EBGM


@dataclass(frozen=True)
class GammaPoissonPrior:
    """Gamma(shape=alpha, rate=beta) prior on the relative reporting rate lambda."""

    alpha: float
    beta: float
    converged: bool = True
    n_pairs: int = 0

    @property
    def mean(self) -> float:
        return self.alpha / self.beta


def _nb_logpmf(o: np.ndarray, e: np.ndarray, alpha: float, beta: float) -> np.ndarray:
    """log P(O=o) when O|lambda ~ Poisson(lambda*E), lambda ~ Gamma(alpha, rate=beta)."""
    p = beta / (beta + e)
    return (
        special.gammaln(alpha + o)
        - special.gammaln(alpha)
        - special.gammaln(o + 1)
        + alpha * np.log(p)
        + o * np.log1p(-p)
    )


def fit_gamma_poisson(
    observed: Sequence[float] | np.ndarray,
    expected: Sequence[float] | np.ndarray,
    *,
    truncated: bool = True,
) -> GammaPoissonPrior:
    """Maximum-likelihood fit of a single-gamma prior to all pairs (empirical Bayes).

    ``truncated=True`` uses the zero-truncated likelihood, which is appropriate when
    only pairs with at least one report are observed (always the case for count
    queries against FAERS).
    """
    o = np.asarray(observed, dtype=float)
    e = np.asarray(expected, dtype=float)
    keep = (e > 0) & np.isfinite(e) & np.isfinite(o)
    if truncated:
        keep &= o >= 1
    o, e = o[keep], e[keep]
    if o.size < 5:
        # Not enough pairs to estimate a prior: fall back to a weak prior centred on 1.
        return GammaPoissonPrior(alpha=0.5, beta=0.5, converged=False, n_pairs=int(o.size))

    def nll(theta: np.ndarray) -> float:
        alpha, beta = np.exp(theta)
        ll = _nb_logpmf(o, e, alpha, beta)
        if truncated:
            p0 = np.exp(alpha * np.log(beta / (beta + e)))
            ll = ll - np.log1p(-np.clip(p0, 0.0, 1 - 1e-12))
        return float(-np.sum(ll))

    best = None
    for start in ([0.0, 0.0], [-1.0, -1.0], [1.0, 1.0], [-2.0, -3.0]):
        res = optimize.minimize(nll, np.array(start), method="Nelder-Mead",
                                options={"xatol": 1e-6, "fatol": 1e-8, "maxiter": 4000})
        if best is None or res.fun < best.fun:
            best = res
    assert best is not None
    alpha, beta = np.exp(best.x)
    return GammaPoissonPrior(float(alpha), float(beta), bool(best.success), int(o.size))


def ebgm(o: float, e: float, prior: GammaPoissonPrior, level: float = 0.90) -> Estimate:
    """Empirical-Bayes geometric mean of the posterior ``Gamma(alpha+O, beta+E)``.

    ``lower`` is EB05 and ``upper`` EB95 at the default ``level=0.90``.
    """
    shape, rate = prior.alpha + o, prior.beta + e
    value = math.exp(float(special.digamma(shape)) - math.log(rate))
    lo = float(stats.gamma.ppf((1 - level) / 2, shape, scale=1 / rate))
    hi = float(stats.gamma.ppf(1 - (1 - level) / 2, shape, scale=1 / rate))
    return Estimate(value, lo, hi)


# --------------------------------------------------------------------------- FDR


def benjamini_hochberg(p_values: Iterable[float]) -> np.ndarray:
    """Benjamini-Hochberg adjusted p-values (q-values), NaN-preserving."""
    p = np.asarray(list(p_values), dtype=float)
    q = np.full_like(p, np.nan)
    ok = np.isfinite(p)
    m = int(ok.sum())
    if m == 0:
        return q
    idx = np.flatnonzero(ok)
    order = idx[np.argsort(p[idx], kind="mergesort")]
    ranked = p[order] * m / np.arange(1, m + 1)
    ranked = np.minimum.accumulate(ranked[::-1])[::-1]
    q[order] = np.clip(ranked, 0.0, 1.0)
    return q


# --------------------------------------------------------------------------- table API

SIGNAL_COLUMNS = [
    "drug", "reaction", "a", "b", "c", "d", "n_drug", "n_reaction", "n_total", "expected",
    "prr", "prr_lo", "prr_hi", "ror", "ror_lo", "ror_hi", "chi2", "p_value", "neg_log10_p", "q_value",
    "ic", "ic025", "ic975", "ebgm", "eb05", "eb95",
    "flag_evans", "flag_ror", "flag_ic", "flag_eb05", "n_flags", "signal",
]


def analyze_pairs(
    pairs: pd.DataFrame,
    *,
    min_reports: int = 3,
    fdr: float = 0.05,
    prior_pairs: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Compute all disproportionality measures for a table of pairs.

    ``prior_pairs`` (columns ``a, n_drug, n_reaction, n_total``) is the set of pairs
    the Gamma-Poisson prior is fitted to. It should be as wide and as unselected as
    the data allow: fitting the prior to the displayed pairs themselves, which were
    chosen for being frequently reported, centres it far above 1 and weakens the
    shrinkage (review round 1, S4). Without it the displayed pairs are used.

    ``pairs`` needs columns ``drug, reaction, a, n_drug, n_reaction, n_total``.
    Pairs with an impossible table (negative cell, e.g. because marginal totals come
    from a different data snapshot) are dropped.

    A pair is called a ``signal`` when it has at least ``min_reports`` reports, the
    lower IC bound is above zero (IC025 > 0), and the BH q-value of the chi-square
    test is below ``fdr``. The individual conventional criteria are kept as columns
    so users can apply their own rule:

    * ``flag_evans``: PRR >= 2, chi-square >= 4, a >= 3 (Evans et al. 2001)
    * ``flag_ror``:   lower 95% bound of ROR > 1 and a >= 3
    * ``flag_ic``:    IC025 > 0
    * ``flag_eb05``:  EB05 >= 2 (DuMouchel / FDA convention)
    """
    rows: list[dict[str, object]] = []
    for r in pairs.itertuples(index=False):
        try:
            t = Contingency.from_margins(float(r.a), float(r.n_drug), float(r.n_reaction), float(r.n_total))
        except ValueError:
            continue
        if t.a <= 0 or t.n <= 0:
            continue
        p_, r_, ic_ = prr(t), ror(t), information_component(t)
        chi2, pval = chi_square(t)
        rows.append({
            "drug": r.drug, "reaction": r.reaction, "a": t.a, "b": t.b, "c": t.c, "d": t.d,
            "n_drug": float(r.n_drug), "n_reaction": float(r.n_reaction), "n_total": float(r.n_total),
            "expected": t.expected,
            "prr": p_.value, "prr_lo": p_.lower, "prr_hi": p_.upper,
            "ror": r_.value, "ror_lo": r_.lower, "ror_hi": r_.upper,
            "chi2": chi2, "p_value": pval,
            # log-space tail probability: stays finite when p underflows to 0 (used for plotting)
            "neg_log10_p": neg_log10_p_chi2(chi2),
            "ic": ic_.value, "ic025": ic_.lower, "ic975": ic_.upper,
        })
    if not rows:
        return pd.DataFrame(columns=SIGNAL_COLUMNS)
    df = pd.DataFrame(rows)
    df["q_value"] = benjamini_hochberg(df["p_value"])
    if prior_pairs is not None and len(prior_pairs) >= 5:
        pp = prior_pairs
        exp_prior = pp["n_drug"].to_numpy(float) * pp["n_reaction"].to_numpy(float) / pp["n_total"].to_numpy(float)
        prior = fit_gamma_poisson(pp["a"].to_numpy(float), exp_prior, truncated=True)
    else:
        prior = fit_gamma_poisson(df["a"].to_numpy(), df["expected"].to_numpy(), truncated=True)
    eb = [ebgm(o, e, prior) for o, e in zip(df["a"], df["expected"], strict=True)]
    df["ebgm"] = [x.value for x in eb]
    df["eb05"] = [x.lower for x in eb]
    df["eb95"] = [x.upper for x in eb]
    enough = df["a"] >= min_reports
    df["flag_evans"] = (df["prr"] >= 2) & (df["chi2"] >= 4) & enough
    df["flag_ror"] = (df["ror_lo"] > 1) & enough
    df["flag_ic"] = df["ic025"] > 0
    df["flag_eb05"] = df["eb05"] >= 2
    df["n_flags"] = df[["flag_evans", "flag_ror", "flag_ic", "flag_eb05"]].sum(axis=1).astype(int)
    df["signal"] = enough & df["flag_ic"] & (df["q_value"] < fdr)
    df.attrs["prior"] = prior
    return df[SIGNAL_COLUMNS].sort_values(["signal", "ic025"], ascending=[False, False]).reset_index(drop=True)
