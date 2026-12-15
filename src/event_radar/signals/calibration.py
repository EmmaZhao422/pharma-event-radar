"""Two sensitivity analyses that ask whether a disproportionality number means anything.

1. **Negative-control calibration** (Schuemie et al. 2014; Schuemie et al. 2018).
   Reactions with no plausible causal link to the drug class ("negative controls")
   should have ROR = 1. In spontaneous-report data they do not: a drug whose reports
   are dominated by product complaints, or by consumer reports that list a single
   event, shows ROR well below 1 for every unrelated clinical event, and a heavily
   publicised drug can show the opposite. The spread of the negative-control
   estimates is an empirical picture of the systematic error. It is summarised by an
   *empirical null* ``log ROR ~ Normal(mu, tau^2)`` fitted by maximum likelihood to

       theta_i ~ Normal(mu, tau^2 + s_i^2)        (theta_i = log ROR_i, s_i its Woolf s.e.)

   and a pair of interest is then judged against that null instead of against 1:

       z_cal   = (theta - mu) / sqrt(tau^2 + s^2)
       ROR_cal = exp(theta - mu),   CI: exp(theta - mu -/+ z * sqrt(tau^2 + s^2))

   The interval formula is the simplest form of confidence-interval calibration: it
   assumes the systematic error estimated at the null applies unchanged to non-null
   effects (no positive controls are available to check that).

2. **Class-excluded background** (masking / competition bias). The comparator "all
   other reports" contains the reports of the drug's own class. When the class
   dominates a reaction (most FAERS reports of impaired gastric emptying mention a
   GLP-1 drug), each class member raises the background rate for the others and hides
   their disproportionality. The remedy is to compare the drug with reports that
   mention *no* class member:

                        reaction R      not R
        drug D              a          n_D - a
        no class drug   n_R - a_C   (N - n_C) - (n_R - a_C)

   where ``n_C`` and ``a_C`` count reports mentioning at least one class member
   (queried directly, because a report can mention two class drugs and sums of
   per-drug counts would subtract it twice). Reports of other class members without D
   are in neither row.

3. **Sensitivity to the negative-control list** (review round 2). The list is a
   judgment (here: an AI reviewer's, not a clinician's), so every calibrated number is
   conditional on it. Two perturbations show how much:

   * *leave-one-out*: refit the null without each control in turn. The range of
     ``exp(mu)`` and the control whose removal moves ``mu`` most show whether one
     reaction carries the calibration;
   * *random half-lists*: refit on ``n_sub`` random subsets holding half of the controls
     (drawn without replacement) -- "what if the reviewer had written down half as many,
     any half". For a pair of interest the share of half-lists under which its calibrated
     lower bound stays above 1 is reported as ``cal_stability``; the pair's verdict is
     called *robust* when it is the same under the full list, under every leave-one-out
     list and under at least 95% of the half-lists.

   This measures dependence on *which* of the listed controls are used. It cannot detect
   a list that is wrong as a whole (for example, if every listed reaction were
   under-reported for one drug for the same reason): only an independent list can.

Both are still statistics of reports, not of patients; neither removes notoriety bias,
duplicates or confounding by indication.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy import optimize, stats

from .disproportionality import Contingency, Estimate

MIN_CONTROLS = 5


@dataclass(frozen=True)
class EmpiricalNull:
    """Normal(mu, tau^2) distribution of log ROR under no effect, from negative controls."""

    mu: float
    tau: float
    n: int

    @property
    def median_ror(self) -> float:
        return math.exp(self.mu)


def fit_empirical_null(log_ror: Sequence[float] | np.ndarray,
                       se: Sequence[float] | np.ndarray) -> EmpiricalNull | None:
    """ML fit of ``theta_i ~ N(mu, tau^2 + s_i^2)``; ``None`` with fewer than five controls.

    For a given ``tau`` the ML estimate of ``mu`` is the inverse-variance weighted
    mean, so the likelihood is profiled over ``tau`` alone (bounded scalar search).
    """
    theta = np.asarray(log_ror, dtype=float)
    s = np.asarray(se, dtype=float)
    ok = np.isfinite(theta) & np.isfinite(s) & (s > 0)
    theta, s = theta[ok], s[ok]
    if theta.size < MIN_CONTROLS:
        return None

    def mu_hat(tau: float) -> float:
        w = 1.0 / (tau * tau + s * s)
        return float(np.sum(w * theta) / np.sum(w))

    def nll(tau: float) -> float:
        v = tau * tau + s * s
        m = mu_hat(tau)
        return float(0.5 * np.sum(np.log(v) + (theta - m) ** 2 / v))

    upper = max(5.0 * float(np.std(theta)), 1e-3)
    res = optimize.minimize_scalar(nll, bounds=(0.0, upper), method="bounded", options={"xatol": 1e-10})
    tau = float(res.x) if nll(float(res.x)) < nll(0.0) else 0.0
    return EmpiricalNull(mu=mu_hat(tau), tau=tau, n=int(theta.size))


@dataclass(frozen=True)
class Calibrated:
    ror: Estimate  # calibrated ROR with calibrated interval
    z: float
    p_value: float  # two-sided, against the empirical null


def calibrate(log_ror: float, se: float, null: EmpiricalNull, level: float = 0.95) -> Calibrated:
    """Judge one estimate against the empirical null (formulas in the module docstring)."""
    sd = math.sqrt(null.tau ** 2 + se ** 2)
    z = (log_ror - null.mu) / sd
    q = float(stats.norm.ppf(0.5 + level / 2.0))
    centre = log_ror - null.mu
    return Calibrated(
        ror=Estimate(math.exp(centre), math.exp(centre - q * sd), math.exp(centre + q * sd)),
        z=float(z), p_value=float(2 * stats.norm.sf(abs(z))),
    )


# --------------------------------------------------------------------------- sensitivity to the control list

ROBUST_SHARE = 0.95


@dataclass(frozen=True)
class NullFamily:
    """The empirical null under the full control list and under perturbed lists."""

    full: EmpiricalNull
    names: tuple[str, ...]
    leave_one_out: tuple[EmpiricalNull, ...]  # i-th entry: fitted without names[i]
    half_lists: tuple[EmpiricalNull, ...]     # fitted on random halves of the list

    @property
    def loo_median_ror_range(self) -> tuple[float, float]:
        vals = [n.median_ror for n in self.leave_one_out] or [self.full.median_ror]
        return min(vals), max(vals)

    @property
    def most_influential(self) -> tuple[str, float]:
        """Control whose removal moves ``mu`` most, and that shift ``mu_without - mu_full``."""
        if not self.leave_one_out:
            return "", 0.0
        shifts = [n.mu - self.full.mu for n in self.leave_one_out]
        i = int(np.argmax(np.abs(shifts)))
        return self.names[i], float(shifts[i])

    @property
    def half_median_ror_interval(self) -> tuple[float, float]:
        if not self.half_lists:
            return float("nan"), float("nan")
        lo, hi = np.percentile([n.median_ror for n in self.half_lists], [2.5, 97.5])
        return float(lo), float(hi)


def null_family(names: Sequence[str], log_ror: Sequence[float], se: Sequence[float], *, n_sub: int = 500,
                seed: int = 0) -> NullFamily | None:
    """Fit the empirical null on the full list, on every leave-one-out list and on random halves.

    ``None`` when the full list has fewer than :data:`MIN_CONTROLS` usable controls. A
    perturbed list is used only if it still has :data:`MIN_CONTROLS` controls, so with
    exactly five controls there is no leave-one-out fit, and with fewer than ten there are
    no half-lists (half of nine would be below the minimum).
    """
    theta = np.asarray(log_ror, dtype=float)
    s = np.asarray(se, dtype=float)
    ok = np.isfinite(theta) & np.isfinite(s) & (s > 0)
    theta, s = theta[ok], s[ok]
    kept = tuple(n for n, good in zip(names, ok, strict=True) if good)
    full = fit_empirical_null(theta, s)
    if full is None:
        return None
    n = theta.size
    loo: list[EmpiricalNull] = []
    if n - 1 >= MIN_CONTROLS:
        for i in range(n):
            mask = np.arange(n) != i
            fit = fit_empirical_null(theta[mask], s[mask])
            assert fit is not None
            loo.append(fit)
    halves: list[EmpiricalNull] = []
    k = n // 2
    if k >= MIN_CONTROLS:
        rng = np.random.default_rng(seed)
        for _ in range(n_sub):
            idx = rng.choice(n, size=k, replace=False)
            fit = fit_empirical_null(theta[idx], s[idx])
            assert fit is not None
            halves.append(fit)
    return NullFamily(full=full, names=kept, leave_one_out=tuple(loo), half_lists=tuple(halves))


@dataclass(frozen=True)
class CalibrationStability:
    """How one pair's calibrated result moves when the control list is perturbed."""

    ror_cal_loo_min: float     # smallest / largest calibrated ROR over the leave-one-out lists
    ror_cal_loo_max: float
    lower_loo_min: float       # smallest calibrated lower bound over the leave-one-out lists
    exceeds_full: bool         # calibrated lower bound > 1 under the full list
    exceeds_all_loo: bool      # ... under every leave-one-out list
    stability: float           # share of half-lists under which the lower bound is > 1 (nan if none)
    robust: bool               # same verdict under the full list, every LOO list and >= 95% of half-lists


def calibration_stability(log_ror: float, se: float, family: NullFamily, level: float = 0.95) -> CalibrationStability:
    """Judge one estimate against every null of ``family`` (formulas in the module docstring)."""
    full = calibrate(log_ror, se, family.full, level)
    exceeds = full.ror.lower > 1.0
    loo = [calibrate(log_ror, se, n, level).ror for n in family.leave_one_out]
    half = [calibrate(log_ror, se, n, level).ror.lower > 1.0 for n in family.half_lists]
    vals = [e.value for e in loo] or [full.ror.value]
    lowers = [e.lower for e in loo] or [full.ror.lower]
    all_loo = all(lo > 1.0 for lo in lowers)
    any_loo = any(lo > 1.0 for lo in lowers)
    share = float(np.mean(half)) if half else float("nan")
    if exceeds:
        robust = all_loo and (not half or share >= ROBUST_SHARE)
    else:
        robust = (not any_loo) and (not half or share <= 1.0 - ROBUST_SHARE)
    return CalibrationStability(min(vals), max(vals), min(lowers), exceeds, all_loo, share, bool(robust))


def class_excluded_table(a: float, n_drug: float, n_reaction: float, n_total: float,
                         a_class: float, n_class: float) -> Contingency:
    """2x2 table of drug D against reports that mention no member of D's class.

    Raises ``ValueError`` when the class counts are inconsistent with the drug's
    (``a_class < a`` or ``n_class < n_drug``), which signals mismatched snapshots.
    """
    if a_class < a or n_class < n_drug:
        raise ValueError("class counts are smaller than the drug's own counts")
    c = n_reaction - a_class
    d = (n_total - n_class) - c
    return Contingency(a, n_drug - a, c, d)
