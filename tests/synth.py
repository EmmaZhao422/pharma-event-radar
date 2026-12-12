"""SYNTHETIC data generators for tests. Nothing here is real market data."""

from __future__ import annotations

import numpy as np
import pandas as pd


def synthetic_prices(
    n_days: int = 400,
    *,
    seed: int = 0,
    alpha: float = 0.0002,
    beta: float = 1.2,
    sigma: float = 0.012,
    market_sigma: float = 0.009,
    jumps: dict[int, float] | None = None,
    start: str = "2024-01-02",
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return ``(firm, factors)`` price frames on a business-day calendar.

    Firm log returns follow ``alpha + beta * market + noise`` plus planted jumps
    (``{day_index: log_return}``). SYNTHETIC.
    """
    rng = np.random.default_rng(seed)
    days = pd.bdate_range(start, periods=n_days)
    rm = rng.normal(0.0004, market_sigma, n_days)
    r = alpha + beta * rm + rng.normal(0, sigma, n_days)
    for i, j in (jumps or {}).items():
        r[i] += j
    firm = pd.DataFrame(
        {"close": 100 * np.exp(np.cumsum(r)), "volume": rng.integers(1_000_000, 5_000_000, n_days)},
        index=days,
    )
    factors = pd.DataFrame({"mkt": 400 * np.exp(np.cumsum(rm))}, index=days)
    return firm, factors
