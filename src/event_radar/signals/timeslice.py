"""Time-sliced disproportionality: quarterly IC, emerging-signal flags, change points."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from .disproportionality import Contingency, information_component


def to_quarter(daily: Mapping[str, float] | Sequence[Mapping[str, object]]) -> pd.Series:
    """Aggregate daily counts to calendar quarters.

    Accepts either ``{"YYYYMMDD": count}`` or the openFDA shape
    ``[{"time": "YYYYMMDD", "count": n}, ...]``. Returns a Series indexed by quarter
    label (``"2026Q3"``), sorted chronologically.
    """
    items: list[tuple[str, Any]]
    if isinstance(daily, Mapping):
        items = list(daily.items())
    else:
        items = [(str(r["time"]), r["count"]) for r in daily]
    if not items:
        return pd.Series(dtype=float)
    idx = pd.to_datetime([k for k, _ in items], format="%Y%m%d")
    s = pd.Series([float(v) for _, v in items], index=idx)
    q = s.groupby(idx.to_period("Q")).sum()
    q.index = [str(p) for p in q.index]
    return q.sort_index()


def sliced_ic(
    a: pd.Series, n_drug: pd.Series, n_reaction: pd.Series, n_total: pd.Series
) -> pd.DataFrame:
    """Per-quarter and cumulative IC for one drug-reaction pair.

    All inputs are Series indexed by quarter label. Quarters missing from ``a`` are
    treated as zero reports; quarters missing from a margin are dropped.
    """
    quarters = sorted(set(n_drug.index) & set(n_reaction.index) & set(n_total.index))
    rows = []
    cum = np.zeros(4)
    for q in quarters:
        cur = np.array([float(a.get(q, 0.0)), float(n_drug[q]), float(n_reaction[q]), float(n_total[q])])
        cum = cum + cur
        row: dict[str, object] = {"quarter": q, "a": cur[0], "n_drug": cur[1],
                                  "n_reaction": cur[2], "n_total": cur[3], "a_cum": cum[0]}
        for prefix, vals in (("", cur), ("cum_", cum)):
            try:
                t = Contingency.from_margins(*vals)
                if t.n <= 0 or vals[1] <= 0:
                    raise ValueError
                est = information_component(t)
                row[f"{prefix}ic"], row[f"{prefix}ic025"], row[f"{prefix}ic975"] = est.value, est.lower, est.upper
            except ValueError:
                row[f"{prefix}ic"] = row[f"{prefix}ic025"] = row[f"{prefix}ic975"] = np.nan
        rows.append(row)
    return pd.DataFrame(rows)


def classify_trend(sliced: pd.DataFrame, recent_quarters: int = 4) -> str:
    """Label the trajectory of the cumulative IC025.

    * ``newly_emerging``: cumulative IC025 is > 0 in the latest quarter and first
      crossed zero within the last ``recent_quarters`` quarters;
    * ``established``: > 0 now and already > 0 before that;
    * ``receded``: was > 0 at some point, is <= 0 now;
    * ``none``: never > 0 (or no data).
    """
    s = sliced["cum_ic025"].dropna() if "cum_ic025" in sliced else pd.Series(dtype=float)
    if s.empty:
        return "none"
    pos = (s > 0).to_numpy()
    if not pos.any():
        return "none"
    if not pos[-1]:
        return "receded"
    # start of the current uninterrupted positive run
    run_start = len(pos) - 1
    while run_start > 0 and pos[run_start - 1]:
        run_start -= 1
    if run_start == 0 and len(pos) > recent_quarters:
        return "established"
    return "newly_emerging" if (len(pos) - run_start) <= recent_quarters and run_start > 0 else "established"


@dataclass(frozen=True)
class ChangePoint:
    """Single change point in a reporting proportion."""

    index: int  # first position of the "after" segment
    label: str | None
    p_before: float
    p_after: float
    lr_stat: float
    p_value: float

    @property
    def increased(self) -> bool:
        return self.p_after > self.p_before


def _binom_ll(k: float, n: float) -> float:
    if n <= 0:
        return 0.0
    p = k / n
    out = 0.0
    if k > 0:
        out += k * np.log(p)
    if n - k > 0:
        out += (n - k) * np.log(1 - p)
    return float(out)


def _max_lr(k: np.ndarray, n: np.ndarray, min_seg: int) -> tuple[float, int]:
    ll0 = _binom_ll(k.sum(), n.sum())
    best, best_tau = 0.0, -1
    for tau in range(min_seg, len(k) - min_seg + 1):
        ll1 = _binom_ll(k[:tau].sum(), n[:tau].sum()) + _binom_ll(k[tau:].sum(), n[tau:].sum())
        lr = 2 * (ll1 - ll0)
        if lr > best:
            best, best_tau = lr, tau
    return best, best_tau


def binomial_changepoint(
    k: Sequence[float],
    n: Sequence[float],
    *,
    labels: Sequence[str] | None = None,
    min_segment: int = 2,
    n_boot: int = 999,
    seed: int = 0,
) -> ChangePoint | None:
    """Most likely single change point in the proportion ``k_t / n_t``.

    Scans all split points, maximizing the binomial likelihood-ratio statistic. Because
    the maximum over split points is not chi-square distributed, the p-value comes
    from a parametric bootstrap under the no-change null (``k_t ~ Bin(n_t, p_hat)``).
    Returns ``None`` when the series is too short.
    """
    k_arr, n_arr = np.asarray(k, dtype=float), np.asarray(n, dtype=float)
    if len(k_arr) != len(n_arr):
        raise ValueError("k and n must have the same length")
    if len(k_arr) < 2 * min_segment or n_arr.sum() <= 0:
        return None
    stat, tau = _max_lr(k_arr, n_arr, min_segment)
    if tau < 0:
        return None
    rng = np.random.default_rng(seed)
    p0 = k_arr.sum() / n_arr.sum()
    n_int = n_arr.astype(int)
    exceed = 0
    for _ in range(n_boot):
        sim = rng.binomial(n_int, p0).astype(float)
        s, _t = _max_lr(sim, n_arr, min_segment)
        exceed += s >= stat
    p_value = (exceed + 1) / (n_boot + 1)
    nb, na = n_arr[:tau].sum(), n_arr[tau:].sum()
    return ChangePoint(
        index=tau,
        label=labels[tau] if labels is not None else None,
        p_before=float(k_arr[:tau].sum() / nb) if nb else float("nan"),
        p_after=float(k_arr[tau:].sum() / na) if na else float("nan"),
        lr_stat=float(stat),
        p_value=float(p_value),
    )
