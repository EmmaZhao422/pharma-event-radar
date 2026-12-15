"""Single-event machinery: returns, alignment, market model, abnormal returns.

Notation follows MacKinlay (1997). Day 0 is the first trading day on which the market
could react to the event. Normal returns come from a (multi-)factor market model
estimated by least squares on an estimation window that ends before the event window:

    R_it = alpha_i + beta_i' F_t + e_it,      t in [est_start, est_end]
    AR_it = R_it - alpha_i_hat - beta_i_hat' F_t
    CAR_i(t1, t2) = sum_{t = t1..t2} AR_it

The variance of a CAR includes the estimation error of alpha and beta:

    Var(CAR_i) = sigma_i^2 * ( L + s' (X'X)^{-1} s ),   s = sum of regressor rows in the window

Thin trading is handled with trade-to-trade returns (Maynes & Rumsey 1993): returns
are measured between consecutive days on which the stock actually traded, the factor
returns are accumulated over the same span, and each observation is weighted by
1/sqrt(span length) in the regression.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd
from scipy import stats


@dataclass(frozen=True)
class EventStudyConfig:
    est_start: int = -250
    est_end: int = -11
    min_est_obs: int = 100
    windows: tuple[tuple[int, int], ...] = ((-1, 1), (0, 5))
    path_window: tuple[int, int] = (-10, 10)
    thin_trading_threshold: float = 0.10
    confound_days: int = 1
    log_returns: bool = True

    def __post_init__(self) -> None:
        if self.est_end >= min(w[0] for w in (*self.windows, self.path_window)):
            raise ValueError("estimation window must end before every event window starts")
        if self.est_start >= self.est_end:
            raise ValueError("est_start must be < est_end")


@dataclass
class WindowResult:
    window: tuple[int, int]
    car: float
    se: float
    t_stat: float
    p_value: float  # two-sided, Student t with T-k df
    scar: float  # Patell standardized CAR (sum of SARs, scaled)
    n_days: int
    placebo_p: float | None = None  # SQ-test: share of estimation-window placebo CARs at least as extreme


@dataclass
class EventResult:
    event_id: str
    symbol: str
    event_date: date
    day0: date
    shifted: bool
    alpha: float
    betas: dict[str, float]
    sigma: float
    r2: float
    n_est: int
    n_params: int
    thin_share: float
    windows: dict[str, WindowResult] = field(default_factory=dict)
    ar_path: dict[int, float] = field(default_factory=dict)
    car_path: dict[int, float] = field(default_factory=dict)
    est_resid: np.ndarray = field(default_factory=lambda: np.empty(0), repr=False)
    est_dates: list[date] = field(default_factory=list, repr=False)
    event_resid: dict[int, float] = field(default_factory=dict, repr=False)
    flags: list[str] = field(default_factory=list)

    def car(self, window: tuple[int, int]) -> WindowResult:
        return self.windows[window_key(window)]


def window_key(window: tuple[int, int]) -> str:
    return f"[{window[0]:+d},{window[1]:+d}]"


# --------------------------------------------------------------------------- returns


def prepare_returns(
    firm: pd.DataFrame | pd.Series,
    factors: pd.DataFrame,
    *,
    log_returns: bool = True,
) -> pd.DataFrame:
    """Trade-to-trade firm returns with factor returns accumulated over the same span.

    Parameters
    ----------
    firm : price series, or DataFrame with ``close`` and optional ``volume`` columns,
        indexed by date. A day counts as *not traded* if the close is missing or the
        volume is reported as zero.
    factors : DataFrame of factor *price levels* (e.g. benchmark ETF close), indexed
        by date. Its index is the master trading calendar.

    Returns
    -------
    DataFrame indexed by the master calendar (traded days of the firm only) with
    columns ``r`` (firm return), one column per factor, and ``span`` (number of master
    calendar days the return covers; 1 for a normally traded stock).
    """
    if isinstance(firm, pd.Series):
        firm = firm.to_frame("close")
    fac = factors.sort_index()
    fac = fac[~fac.index.duplicated()].dropna(how="any")
    cal = fac.index
    f = firm.sort_index()
    f = f[~f.index.duplicated()].reindex(cal)
    traded = f["close"].notna() & (f["close"] > 0)
    if "volume" in f:
        traded &= ~(f["volume"] == 0)
    pos = np.flatnonzero(traded.to_numpy())
    if len(pos) < 2:
        return pd.DataFrame(columns=["r", *fac.columns, "span"])
    close = f["close"].to_numpy(dtype=float)[pos]
    facv = fac.to_numpy(dtype=float)[pos]
    if log_returns:
        r = np.diff(np.log(close))
        fr = np.diff(np.log(facv), axis=0)
    else:
        r = close[1:] / close[:-1] - 1
        fr = facv[1:] / facv[:-1] - 1
    out = pd.DataFrame(fr, index=cal[pos[1:]], columns=list(fac.columns))
    out.insert(0, "r", r)
    out["span"] = np.diff(pos)
    return out


def align_event_day(
    trading_days: pd.DatetimeIndex, event_date: date, *, after_close: bool = False
) -> tuple[int, bool] | None:
    """Position of day 0 in ``trading_days`` and whether it differs from the event date.

    Day 0 is the first trading day on or after the event date; if the news arrived
    after the close (``after_close=True``) it is the first trading day strictly after.
    Returns ``None`` if the event lies beyond the available calendar.
    """
    ts = pd.Timestamp(event_date)
    side = "right" if after_close else "left"
    pos = int(trading_days.searchsorted(ts, side=side))
    if pos >= len(trading_days):
        return None
    return pos, bool(trading_days[pos].date() != event_date)


# --------------------------------------------------------------------------- one event


def run_event(
    event_id: str,
    symbol: str,
    returns: pd.DataFrame,
    event_date: date,
    cfg: EventStudyConfig | None = None,
    *,
    after_close: bool = False,
    exclude_dates: set[date] | None = None,
    market_adjusted: bool = False,
) -> EventResult | None:
    """Estimate the market model and abnormal returns for one event.

    With ``market_adjusted=True`` nothing is estimated: the normal return is the first
    factor's return (alpha = 0, beta = 1, other factors ignored), ``AR = R - R_m``, and
    sigma is the standard deviation of ``AR`` in the estimation window (n - 1 degrees
    of freedom), so ``Var(CAR) = L * sigma^2`` (Brown & Warner 1985, market-adjusted
    returns).

    ``returns`` is the output of :func:`prepare_returns`. ``exclude_dates`` removes
    days (e.g. other known events of the same firm) from the estimation window.
    Returns ``None`` when the event cannot be analysed (no price history around it or
    too few estimation observations).
    """
    cfg = cfg or EventStudyConfig()
    if returns.empty:
        return None
    idx = pd.DatetimeIndex(returns.index)
    aligned = align_event_day(idx, event_date, after_close=after_close)
    if aligned is None:
        return None
    p0, shifted = aligned
    factor_cols = [c for c in returns.columns if c not in ("r", "span")]
    k = 1 + len(factor_cols)

    last_needed = max(max(w[1] for w in cfg.windows), cfg.path_window[1])
    flags: list[str] = []
    if p0 + max(w[1] for w in cfg.windows) >= len(idx):
        return None  # event window not yet complete
    if p0 + last_needed >= len(idx):
        flags.append("path_truncated")

    lo, hi = p0 + cfg.est_start, p0 + cfg.est_end
    lo = max(lo, 0)
    if hi <= lo:
        return None
    est = returns.iloc[lo : hi + 1]
    if exclude_dates:
        keep = np.array([d.date() not in exclude_dates for d in pd.DatetimeIndex(est.index)])
        est = est[keep]
    est = est.dropna()
    n = len(est)
    if n < max(cfg.min_est_obs, k + 3):
        return None
    if n < (cfg.est_end - cfg.est_start + 1) * 0.8:
        flags.append("short_estimation_window")

    span = est["span"].to_numpy(dtype=float)
    w = 1.0 / np.sqrt(span)
    X = np.column_stack([span, est[factor_cols].to_numpy(dtype=float)])  # intercept scales with span
    y = est["r"].to_numpy(dtype=float)
    Xw, yw = X * w[:, None], y * w
    if market_adjusted:
        coef = np.zeros(k)
        coef[1] = 1.0
        xtx_inv = np.zeros((k, k))
        resid_w = yw - Xw @ coef
        dof = n - 1
        sigma2 = float(np.var(resid_w, ddof=1))
    else:
        xtx_inv = np.linalg.pinv(Xw.T @ Xw)
        coef = xtx_inv @ Xw.T @ yw
        resid_w = yw - Xw @ coef
        dof = n - k
        sigma2 = float(resid_w @ resid_w / dof)
    sigma = math.sqrt(sigma2)
    tss = float(((yw - yw.mean()) ** 2).sum())
    r2 = 1 - float(resid_w @ resid_w) / tss if tss > 0 else float("nan")
    thin_share = float((span > 1).mean())
    if thin_share > cfg.thin_trading_threshold:
        flags.append("thin_trading")

    def rows(t1: int, t2: int) -> pd.DataFrame:
        a, b = max(p0 + t1, 0), min(p0 + t2, len(idx) - 1)
        return returns.iloc[a : b + 1]

    def abnormal(block: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        sp = block["span"].to_numpy(dtype=float)
        Xe = np.column_stack([sp, block[factor_cols].to_numpy(dtype=float)])
        ar = block["r"].to_numpy(dtype=float) - Xe @ coef
        return ar, Xe, sp

    result = EventResult(
        event_id=event_id, symbol=symbol, event_date=event_date, day0=idx[p0].date(), shifted=shifted,
        alpha=float(coef[0]), betas={c: float(b) for c, b in zip(factor_cols, coef[1:], strict=True)},
        sigma=sigma, r2=r2, n_est=n, n_params=k, thin_share=thin_share,
        est_resid=resid_w, est_dates=[d.date() for d in pd.DatetimeIndex(est.index)], flags=flags,
    )

    path = rows(*cfg.path_window)
    ar_p, _, _ = abnormal(path)
    rel = [int(idx.get_loc(d)) - p0 for d in path.index]
    cum = 0.0
    for t, a in zip(rel, ar_p, strict=True):
        cum += float(a)
        result.ar_path[t] = float(a)
        result.car_path[t] = cum

    for win in cfg.windows:
        block = rows(*win)
        ar, Xe, sp = abnormal(block)
        L = float(sp.sum())  # calendar length in trading days, robust to multi-day spans
        s = Xe.sum(axis=0)
        var_car = sigma2 * (L + float(s @ xtx_inv @ s))
        car = float(ar.sum())
        se = math.sqrt(var_car)
        t_stat = car / se if se > 0 else float("nan")
        # Patell: standardize each day's AR by its own forecast s.e., then sum
        c_t = sp + np.einsum("ij,jk,ik->i", Xe, xtx_inv, Xe)
        sar = ar / (sigma * np.sqrt(c_t))
        n_days = len(ar)
        scar = float(sar.sum() / math.sqrt(n_days * dof / (dof - 2))) if dof > 2 and n_days else float("nan")
        # SQ test (Gelbach, Helland & Klick 2013): placebo CARs from the estimation residuals
        placebo_p = None
        if n_days and len(resid_w) >= n_days + 30:
            roll = np.convolve(resid_w, np.ones(n_days), mode="valid")
            placebo_p = float((np.sum(np.abs(roll) >= abs(car)) + 1) / (len(roll) + 1))
        result.windows[window_key(win)] = WindowResult(
            window=win, car=car, se=se, t_stat=t_stat,
            p_value=float(2 * stats.t.sf(abs(t_stat), dof)) if math.isfinite(t_stat) else float("nan"),
            scar=scar, n_days=n_days, placebo_p=placebo_p,
        )
        for d, a in zip(block.index, ar, strict=True):
            result.event_resid[int(idx.get_loc(d)) - p0] = float(a)
    return result
