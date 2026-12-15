"""What of the event study may leave the machine that holds the prices.

The study is computed on daily prices from a commercial provider. The prices
themselves are never committed or published (``DATA_LICENSE.md``). Some *derived*
per-event outputs, however, are close enough to the prices to rebuild them from:

* the daily abnormal-return and CAR **paths** around an event (21 days each), together
  with the event's market-model **alpha and betas** and the public index returns, give
  the stock's daily returns back;
* the **day-0 abnormal return** of a single event does the same for one day;
* the per-event CARs of the robustness models: the market-adjusted CAR (M3) is the
  stock's window return minus the public benchmark's, with nothing estimated.

Since 2026-12-14 these are **withheld from every committed or published output**
pending a check of the provider's licence terms (its individual plans are described as
internal use only). The analysis is unchanged and still computes all of them; this
module is applied where results are written (``pipeline.stage_eventstudy``) and again
where the site is built (``site.builder``), so a file written by older code cannot
leak them either. Kept: per-event CAR of the registered model with its standard
error, t, p and placebo p; every aggregate (N, mean and median CAR by group and
window, test statistics, intervals, q-values).

Synthetic demo prices are not anybody's data: demo builds keep everything, so the
demo still shows the chart of one event (labelled SYNTHETIC).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

WITHHELD_SINCE = "2026-12-14"
# per-event model parameters and one-step transforms of the stock's own window return
WITHHELD_EVENT_FIELDS: frozenset[str] = frozenset({
    "alpha", "beta_mkt", "beta_sector", "sigma", "r2", "car_m2", "car_m3", "ar_day0", "ar", "ar_path", "car_path",
})
WITHHELD_NOTE = ("Per-event paths withheld pending a licence check of the price provider's terms; 2026-12-14. "
                 "Also withheld: each event's market-model alpha, betas and residual volatility, its day-0 abnormal "
                 "return and its robustness-model CARs. The analysis is unchanged; aggregates and each event's "
                 "registered CAR with its test statistics are shown.")


def withhold_rows(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Per-event rows without the fields listed in :data:`WITHHELD_EVENT_FIELDS`."""
    return [{k: v for k, v in r.items() if k not in WITHHELD_EVENT_FIELDS} for r in rows]


def withhold_results(results: Mapping[str, Any]) -> dict[str, Any]:
    """The results document without per-event fields that approximate a daily return.

    Aggregated tables pass through untouched; lists of single events (``top_events``,
    ``sanity_checks``) lose the withheld fields.
    """
    out = dict(results)
    for key in ("top_events", "sanity_checks"):
        if isinstance(out.get(key), list):
            out[key] = withhold_rows(out[key])
    return out


def status_note() -> dict[str, Any]:
    """Block recorded in ``eventstudy_status.json`` so that every reader of the data sees the omission."""
    return {"since": WITHHELD_SINCE, "fields": sorted(WITHHELD_EVENT_FIELDS), "paths": True, "note": WITHHELD_NOTE}


def is_published_form(rows: Iterable[Mapping[str, Any]], paths: Mapping[str, Any] | None) -> bool:
    """True if nothing withheld is present (used by tests and by the site builder's guard)."""
    return not paths and not any(WITHHELD_EVENT_FIELDS & set(r) for r in rows)
