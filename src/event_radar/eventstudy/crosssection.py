"""Cross-sectional inference over many events.

Tests implemented for the mean CAR of a group of events over one window:

* **Patell (1976) Z** — aggregates standardized CARs; assumes cross-sectional
  independence and no event-induced variance.
* **BMP t** (Boehmer, Musumeci & Poulsen 1991) — cross-sectional t-test on
  standardized CARs; robust to event-induced variance.
* **Kolari-Pynnonen (2010) adjusted BMP** — corrects BMP for cross-correlation of
  abnormal returns, which matters when events cluster in calendar time (always the
  case for rival-spillover analysis, where several firms share one event date).
* **Generalized sign test** (Cowan 1992) — non-parametric; compares the share of
  positive CARs with the share of positive abnormal returns in the estimation window.
* **Corrado (1989) rank test**, multi-day version — non-parametric; ranks each
  event's abnormal returns over the pooled estimation + event period.
* **Percentile bootstrap CI** of the mean CAR, resampling events.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd
from scipy import stats

from .core import EventResult, window_key


@dataclass
class CrossSection:
    window: str
    n: int
    mean_car: float
    median_car: float
    share_positive: float
    patell_z: float
    patell_p: float
    bmp_t: float
    bmp_p: float
    kp_t: float
    kp_p: float
    mean_resid_corr: float
    sign_z: float
    sign_p: float
    rank_z: float
    rank_p: float
    boot_lo: float
    boot_hi: float

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _two_sided_norm(z: float) -> float:
    return float(2 * stats.norm.sf(abs(z))) if math.isfinite(z) else float("nan")


def mean_residual_correlation(results: Sequence[EventResult], min_overlap: int = 30, max_series: int = 400) -> float:
    """Average pairwise correlation of estimation-window residuals on common dates.

    Residual series are aligned by calendar date in one matrix; pairs with fewer than
    ``min_overlap`` common dates are ignored. With more than ``max_series`` events an
    evenly spaced subsample is used (the mean correlation is a nuisance parameter and
    does not need every pair).
    """
    res = list(results)
    if len(res) > max_series:
        step = len(res) / max_series
        res = [res[int(i * step)] for i in range(max_series)]
    if len(res) < 2:
        return 0.0
    frame = pd.DataFrame({i: pd.Series(np.asarray(r.est_resid, dtype=float), index=pd.Index(r.est_dates))
                          for i, r in enumerate(res)})
    corr = frame.corr(min_periods=min_overlap).to_numpy()
    upper = corr[np.triu_indices_from(corr, k=1)]
    upper = upper[np.isfinite(upper)]
    return float(upper.mean()) if upper.size else 0.0


def _rank_test(results: Sequence[EventResult], window: tuple[int, int]) -> float:
    """Corrado rank statistic for a multi-day window."""
    day_sum: dict[int, float] = {}
    day_n: dict[int, int] = {}
    for r in results:
        ev_days = [t for t in sorted(r.event_resid) if window[0] <= t <= window[1]]
        if not ev_days:
            continue
        est = np.asarray(r.est_resid, dtype=float)
        vals = np.concatenate([est, [r.event_resid[t] for t in ev_days]])
        ranks = stats.rankdata(vals)
        u = ranks / (len(vals) + 1) - 0.5
        # pseudo relative days for the estimation part: unique negative keys per position
        keys = [-(10_000 + i) for i in range(len(est))] + ev_days
        for key, val in zip(keys, u, strict=True):
            day_sum[key] = day_sum.get(key, 0.0) + float(val)
            day_n[key] = day_n.get(key, 0) + 1
    if not day_sum:
        return float("nan")
    mean_u = {k: day_sum[k] / day_n[k] for k in day_sum}
    s_u = math.sqrt(float(np.mean([v * v for v in mean_u.values()])))
    ev_keys = [k for k in mean_u if k > -10_000]
    if s_u == 0 or not ev_keys:
        return float("nan")
    return float(sum(mean_u[k] for k in ev_keys) / (math.sqrt(len(ev_keys)) * s_u))


def cross_sectional_tests(
    results: Sequence[EventResult],
    window: tuple[int, int],
    *,
    n_boot: int = 2000,
    seed: int = 0,
) -> CrossSection | None:
    """All cross-sectional tests for one window; ``None`` if there are no events."""
    key = window_key(window)
    res = [r for r in results if key in r.windows and math.isfinite(r.windows[key].car)]
    n = len(res)
    if n == 0:
        return None
    cars = np.array([r.windows[key].car for r in res])
    scars = np.array([r.windows[key].scar for r in res])
    nan = float("nan")

    patell_z = float(np.nansum(scars) / math.sqrt(n))
    if n >= 2 and np.nanstd(scars, ddof=1) > 0:
        bmp_t = float(math.sqrt(n) * np.nanmean(scars) / np.nanstd(scars, ddof=1))
        bmp_p = float(2 * stats.t.sf(abs(bmp_t), n - 1))
        rbar = mean_residual_correlation(res)
        denom = 1 + (n - 1) * rbar
        kp_t = bmp_t * math.sqrt((1 - rbar) / denom) if denom > 0 and rbar < 1 else nan
        kp_p = float(2 * stats.t.sf(abs(kp_t), n - 1)) if math.isfinite(kp_t) else nan
    else:
        bmp_t = bmp_p = kp_t = kp_p = nan
        rbar = 0.0

    p_hat = float(np.mean([np.mean(np.asarray(r.est_resid) > 0) for r in res]))
    w = int(np.sum(cars > 0))
    sign_z = (w - n * p_hat) / math.sqrt(n * p_hat * (1 - p_hat)) if 0 < p_hat < 1 else nan

    rank_z = _rank_test(res, window)

    if n >= 2:
        rng = np.random.default_rng(seed)
        boots = rng.choice(cars, size=(n_boot, n), replace=True).mean(axis=1)
        boot_lo, boot_hi = (float(x) for x in np.percentile(boots, [2.5, 97.5]))
    else:
        boot_lo = boot_hi = nan

    return CrossSection(
        window=key, n=n, mean_car=float(cars.mean()), median_car=float(np.median(cars)),
        share_positive=float(w / n),
        patell_z=patell_z, patell_p=_two_sided_norm(patell_z),
        bmp_t=bmp_t, bmp_p=bmp_p, kp_t=kp_t, kp_p=kp_p, mean_resid_corr=rbar,
        sign_z=float(sign_z), sign_p=_two_sided_norm(sign_z),
        rank_z=rank_z, rank_p=_two_sided_norm(rank_z),
        boot_lo=boot_lo, boot_hi=boot_hi,
    )


def summarize(
    results: Sequence[EventResult],
    groups: Sequence[str],
    windows: Sequence[tuple[int, int]],
    *,
    min_n: int = 1,
    n_boot: int = 2000,
    seed: int = 0,
) -> pd.DataFrame:
    """Cross-sectional summary per group label (e.g. event type) and window."""
    if len(results) != len(groups):
        raise ValueError("results and groups must have equal length")
    rows: list[dict[str, object]] = []
    for g in sorted(set(groups)):
        sub = [r for r, gg in zip(results, groups, strict=True) if gg == g]
        if len(sub) < min_n:
            continue
        for wdw in windows:
            cs = cross_sectional_tests(sub, wdw, n_boot=n_boot, seed=seed)
            if cs is not None:
                rows.append({"group": g, **cs.to_dict()})
    return pd.DataFrame(rows)
