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

A fourth route is an **aggregate of one**: the "mean CAR" of a group that holds a single
event is that event's CAR. For the registered model (M1) that value is published per
event anyway; for the robustness models (M2, M3) it is on the list above. So a summary
cell of a robustness model with fewer than three events shows its N and the words
``withheld (n<3)`` and no statistic (:func:`withhold_summary`; three, not two, because
with two events one of them can be recovered by whoever knows the other).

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

import csv
import io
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

# Aggregates of fewer than this many events are not shown for the robustness models.
ROBUSTNESS_MODELS: frozenset[str] = frozenset({"M2", "M3"})
MIN_ROBUSTNESS_CELL_N = 3
SMALL_CELL_NOTE = f"withheld (n<{MIN_ROBUSTNESS_CELL_N})"
SMALL_CELL_FIELD = "withheld"
# what identifies a summary row and how many events it holds; everything else is a statistic
SUMMARY_ID_FIELDS: frozenset[str] = frozenset({
    "sample", "model", "group", "window", "n", "n_dates", "inferential", "family", SMALL_CELL_FIELD,
})


def withhold_rows(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Per-event rows without the fields listed in :data:`WITHHELD_EVENT_FIELDS`."""
    return [{k: v for k, v in r.items() if k not in WITHHELD_EVENT_FIELDS} for r in rows]


def _count(value: Any) -> int | None:
    """``n`` of a summary row as an integer (CSV readers hand it over as text or float)."""
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def is_small_robustness_cell(row: Mapping[str, Any]) -> bool:
    """A summary row of M2 or M3 that aggregates fewer than three events."""
    n = _count(row.get("n"))
    return str(row.get("model")) in ROBUSTNESS_MODELS and n is not None and n < MIN_ROBUSTNESS_CELL_N


def withhold_summary(rows: Iterable[Mapping[str, Any]], *, blank: Any = None,
                     mark_all: bool = False) -> list[dict[str, Any]]:
    """Summary rows with the statistics of small robustness-model cells replaced by ``blank``.

    A row of M2 or M3 with ``n`` < 3 keeps what identifies it and its ``n`` and gets
    ``withheld = "withheld (n<3)"``; every other row passes through unchanged (with
    ``mark_all`` it gets the ``withheld`` key too, set to ``blank``, so that a table has
    one set of columns). Idempotent. Rows of the registered model are never touched.
    """
    out: list[dict[str, Any]] = []
    for r in rows:
        if is_small_robustness_cell(r):
            row = {k: (v if k in SUMMARY_ID_FIELDS else blank) for k, v in r.items()}
            row[SMALL_CELL_FIELD] = SMALL_CELL_NOTE
        else:
            row = dict(r)
            if mark_all and SMALL_CELL_FIELD not in row:
                row[SMALL_CELL_FIELD] = blank
        out.append(row)
    return out


def withhold_summary_csv(text: str) -> str:
    """The same rule applied to the text of ``eventstudy_summary.csv``.

    Works on the text so that an existing file can be rewritten without recomputing or
    reformatting anything: every cell that is not blanked comes out as it went in.
    """
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return text
    fields = list(reader.fieldnames)
    if SMALL_CELL_FIELD not in fields:
        fields.append(SMALL_CELL_FIELD)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(withhold_summary(reader, blank="", mark_all=True))
    return buf.getvalue()


def _withhold_tables(obj: Any) -> Any:
    """Apply :func:`withhold_summary` to every list of rows inside a nested table block."""
    if isinstance(obj, list):
        return withhold_summary(obj) if all(isinstance(r, Mapping) for r in obj) else obj
    if isinstance(obj, Mapping):
        return {k: _withhold_tables(v) for k, v in obj.items()}
    return obj


def withhold_results(results: Mapping[str, Any]) -> dict[str, Any]:
    """The results document without per-event fields that approximate a daily return.

    Lists of single events (``top_events``, ``sanity_checks``) lose the withheld fields,
    and the robustness tables lose the statistics of M2/M3 cells with fewer than three
    events (:func:`withhold_summary`). Every other aggregated table passes through
    untouched.
    """
    out = dict(results)
    for key in ("top_events", "sanity_checks"):
        if isinstance(out.get(key), list):
            out[key] = withhold_rows(out[key])
    if isinstance(out.get("robustness"), Mapping):
        out["robustness"] = _withhold_tables(out["robustness"])
    return out


def status_note() -> dict[str, Any]:
    """Block recorded in ``eventstudy_status.json`` so that every reader of the data sees the omission."""
    return {"since": WITHHELD_SINCE, "fields": sorted(WITHHELD_EVENT_FIELDS), "paths": True, "note": WITHHELD_NOTE,
            "small_cells": {"models": sorted(ROBUSTNESS_MODELS), "min_n": MIN_ROBUSTNESS_CELL_N,
                            "shown_as": SMALL_CELL_NOTE}}


def is_published_form(rows: Iterable[Mapping[str, Any]], paths: Mapping[str, Any] | None) -> bool:
    """True if nothing withheld is present (used by tests and by the site builder's guard)."""
    return not paths and not any(WITHHELD_EVENT_FIELDS & set(r) for r in rows)
