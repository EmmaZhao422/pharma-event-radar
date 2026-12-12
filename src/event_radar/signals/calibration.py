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


def fit_empirical_null(log_ror: Sequence[float], se: Sequence[float]) -> EmpiricalNull | None:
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
