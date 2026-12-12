"""Study design helpers: which events to analyse, and which are contaminated."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd


@dataclass
class StudyEvent:
    """One (event, firm) observation entering the event study."""

    event_id: str
    cluster_id: str
    company_id: str
    symbol: str
    event_date: date
    event_type: str
    role: str = "subject"  # "subject" or "rival"
    polarity: int = 0
    after_close: bool = False
    is_earnings: bool = False
    importance: float = 0.0
    flags: list[str] = field(default_factory=list)
    co_events: list[str] = field(default_factory=list)


def collapse_same_day(events: list[StudyEvent]) -> list[StudyEvent]:
    """Keep one observation per (symbol, role, event_date, cluster).

    Several documents about the same story must not enter the cross-section as
    independent observations. Different stories on the same day are kept (and will be
    flagged as confounded by :func:`flag_overlaps_and_confounds`).
    """
    best: dict[tuple[str, str, date, str], StudyEvent] = {}
    for ev in sorted(events, key=lambda e: -e.importance):
        key = (ev.symbol, ev.role, ev.event_date, ev.cluster_id)
        if key in best:
            best[key].co_events.append(ev.event_id)
        else:
            best[key] = ev
    return sorted(best.values(), key=lambda e: (e.event_date, e.symbol, e.event_id))


def flag_overlaps_and_confounds(
    events: list[StudyEvent],
    calendar: pd.DatetimeIndex,
    *,
    window: tuple[int, int] = (-1, 1),
    confound_days: int = 1,
) -> list[StudyEvent]:
    """Annotate events (in place) with ``overlapping`` / ``confounded`` flags.

    * ``overlapping``: another *different-story* event of the same firm has an event
      window that intersects this one (measured in trading days on ``calendar``).
    * ``confounded``: another different-story event of the same firm falls within
      ``confound_days`` trading days; ``confounded_earnings`` if that event is an
      earnings/guidance release.

    Flags are informational; the cross-sectional summary is reported both with and
    without flagged events.
    """
    def pos(d: date) -> int:
        return int(calendar.searchsorted(pd.Timestamp(d), side="left"))

    by_symbol: dict[str, list[StudyEvent]] = {}
    for ev in events:
        by_symbol.setdefault(ev.symbol, []).append(ev)
    width = window[1] - window[0]
    for evs in by_symbol.values():
        p = np.array([pos(e.event_date) for e in evs])
        for i, e in enumerate(evs):
            for j, o in enumerate(evs):
                if i == j or o.cluster_id == e.cluster_id:
                    continue
                gap = abs(int(p[i] - p[j]))
                if gap <= width and "overlapping" not in e.flags:
                    e.flags.append("overlapping")
                if gap <= confound_days:
                    if "confounded" not in e.flags:
                        e.flags.append("confounded")
                    if o.is_earnings and not e.is_earnings and "confounded_earnings" not in e.flags:
                        e.flags.append("confounded_earnings")
    return events
