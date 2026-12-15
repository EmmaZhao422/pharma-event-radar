"""The pre-registered event study: sample, tests, spillovers, robustness, report.

Everything in this module implements ``docs/eventstudy_preregistration.md`` (commit
``PREREGISTRATION_COMMIT``). The rules live in :class:`StudyDesign`; changing a default
there is a deviation from the pre-registration and must be recorded in that file's
"Deviations" section and in the results.

The module is pure: it takes events, the market definition and price frames and
returns tables. It does not read or write files and never sees an API key.

Sample
    one observation per (story, firm) where the firm is a linked subject of the story;
    event date = first public timestamp of the story cluster; an observation is
    ``confounded`` if another story of the same firm has its day 0 within
    ``confound_days`` trading days, and is then left out of the primary sample.
Inference
    per event type: Patell Z, BMP t, Kolari-Pynnonen adjusted BMP (primary p-value),
    generalized sign and Corrado rank tests (``eventstudy.crosssection``), a
    calendar-clustered percentile bootstrap interval of the mean CAR, and
    Benjamini-Hochberg q-values across the event types of one family.
Robustness
    one-factor market model (M2), market-adjusted returns (M3), confounded events
    included, placebo dates before each event.
"""

from __future__ import annotations

import copy
import hashlib
import math
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from .eventstudy.core import (
    EventResult,
    EventStudyConfig,
    align_event_day,
    prepare_returns,
    run_event,
    window_key,
)
from .eventstudy.crosssection import cross_sectional_tests
from .market import MarketConfig
from .schema import Event
from .signals.disproportionality import benjamini_hochberg
from .taxonomy import EventType
from .textutil import is_after_close

PREREGISTRATION_PATH = "docs/eventstudy_preregistration.md"
# The commit that added the file, before any real price was fetched. It was `3b0f4e2` until
# the history rewrite of 2026-12-14/15 (docs/reviews/2026-12-14-round2.md has the table of old
# and new hashes); same commit, same content, same author date (2026-12-15T03:17:44Z).
PREREGISTRATION_COMMIT = "6e625b0"

WITHDRAWN_NOTE = ("An ingest run on 2026-12-15 (03:20 UTC) computed event-study numbers on real prices with the "
                  "code that predates the pre-registration (events flagged within one day instead of two, "
                  "unclustered bootstrap, prices from October 2025 only) and they were on this page for a short "
                  "time. They are withdrawn and not used. The registered analysis "
                  f"({PREREGISTRATION_PATH}) replaces them when its workflow has run.")

KP_NOTE = ("The registered Kolari–Pynnönen adjustment is very conservative in this sample: it measures "
           "cross-correlation from estimation-window residuals on common dates, and two events of the same firm "
           "share almost all of those residuals, so the correlation it finds (column mean_resid_corr of the summary file) "
           "mostly reflects repeated firms, not events that share a day. It is reported as registered; read the BMP statistic and "
           "the clustered bootstrap interval beside it.")
UNREGISTERED_RUN_NOTE = ("Disclosure: about two minutes after the pre-registration was committed, a routine ingest "
                         "run fetched real prices and published event-study numbers computed by the older, "
                         "unregistered code. They were withdrawn; the session that wrote this analysis did not "
                         "read them.")

EXCLUDED_TYPES = frozenset({EventType.OTHER, EventType.SCIENTIFIC_PUBLICATION})

DISCLAIMER = ("Event dates and event types are assigned automatically (rules and a text model written by an AI) "
              "and are not human-verified. An abnormal return is a market reaction, not a causal effect. "
              "This is not investment advice.")


@dataclass(frozen=True)
class SpilloverSet:
    """Events of ``subjects`` (company ids) measured on the shares of ``rivals``."""

    id: str
    label: str
    subjects: tuple[str, ...]
    rivals: tuple[str, ...]


@dataclass(frozen=True)
class SanityCheck:
    """A widely reported event and the publicly reported direction of the share price."""

    label: str
    event_date: date
    symbol: str
    title_pattern: str
    expected_sign: int


@dataclass(frozen=True)
class StudyDesign:
    """The pre-registered choices. Defaults are the registration; do not tune them."""

    confound_days: int = 2
    date_span_days: int = 5
    min_group_n: int = 5
    n_boot: int = 5000
    seed: int = 20261215
    placebo_shifts: tuple[int, ...] = (30, 60)
    q_level: float = 0.05
    top_n: int = 15
    spillover_sets: tuple[SpilloverSet, ...] = (
        SpilloverSet("S1", "Eli Lilly events → Novo Nordisk (NVO)", ("eli_lilly",), ("novo_nordisk",)),
        SpilloverSet("S2", "Novo Nordisk events → Eli Lilly (LLY)", ("novo_nordisk",), ("eli_lilly",)),
        SpilloverSet("S3", "Lilly or Novo events → pure-play challengers (VKTX, GPCR)",
                     ("eli_lilly", "novo_nordisk"), ("viking", "structure")),
    )
    sanity_checks: tuple[SanityCheck, ...] = (
        SanityCheck("Novo Nordisk: CagriSema REDEFINE 1 headline result", date(2024, 12, 20), "NVO",
                    r"cagrisema.*redefine", -1),
        SanityCheck("Novo Nordisk lowers its 2025 outlook", date(2025, 7, 29), "NVO", r"lowers .*outlook", -1),
        SanityCheck("Viking Therapeutics: oral VK2735 phase 2 result", date(2025, 8, 19), "VKTX", r"viking", -1),
    )


@dataclass
class Obs:
    """One (story, firm) observation, subject or rival."""

    event_id: str
    cluster_id: str
    company_id: str
    symbol: str
    role: str
    event_type: str
    polarity: int
    event_date: date
    after_close: bool
    is_earnings: bool = False
    n_co_events: int = 0
    title: str = ""
    url: str = ""
    pos: int | None = None  # day 0 on the factor calendar
    flags: list[str] = field(default_factory=list)
    subject_polarity: dict[str, int] = field(default_factory=dict)  # rivals: polarity of each subject firm
    subject_primary: dict[str, bool] = field(default_factory=dict)  # rivals: is that subject in the primary sample
    results: dict[str, EventResult] = field(default_factory=dict)  # by model id

    @property
    def primary(self) -> bool:
        return "M1" in self.results and not ({"confounded", "date_ambiguous", "rival_contaminated"} & set(self.flags))


@dataclass
class StudyOutput:
    status: dict[str, Any]
    event_rows: list[dict[str, Any]]
    summary: pd.DataFrame
    paths: dict[str, Any]
    results: dict[str, Any]


# --------------------------------------------------------------------------- sample


def first_public(members: Sequence[Event], span_days: int = 5) -> tuple[date, bool, bool]:
    """``(event date, after_close, ambiguous)`` of a story: its first public timestamp.

    The earliest member decides the date. Among the members on that date the earliest
    publication timestamp decides whether the news arrived after the 16:00 New York
    close (a date-only registry row cannot say, so a timestamped member on the same
    date wins). ``ambiguous`` is true when the members' dates span more than
    ``span_days`` calendar days: such a "story" is probably two.
    """
    dates = [m.event_date for m in members]
    first = min(dates)
    stamps = [m.published_at for m in members
              if m.event_date == first and m.published_at is not None and m.published_at.tzinfo is not None]
    after_close = is_after_close(min(stamps)) if stamps else False
    return first, after_close, (max(dates) - first).days > span_days


def build_subjects(events: Sequence[Event], market: MarketConfig, design: StudyDesign) -> list[Obs]:
    """Subject observations: one per (story, listed firm that is a linked subject of it)."""
    listed = listed_symbols(market)
    owner = {d.id: d.sponsor for d in market.drugs}
    clusters: dict[str, list[Event]] = defaultdict(list)
    for ev in events:
        clusters[ev.cluster_id or ev.event_id].append(ev)
    out: list[Obs] = []
    for ev in events:
        if not ev.is_canonical or ev.classification.event_type in EXCLUDED_TYPES or not ev.polarity:
            continue
        subj: dict[str, int] = {}
        for p in ev.polarity:
            cid = owner.get(p.entity_id, p.entity_id)
            if cid not in listed or p.role == "mentioned":
                continue  # a firm that is merely mentioned is not a subject
            if p.role == "subject" or cid not in subj:  # the subject role wins over comparator
                subj[cid] = int(p.polarity)
        if not subj:
            continue
        cid_key = ev.cluster_id or ev.event_id
        when, after_close, ambiguous = first_public(clusters[cid_key], design.date_span_days)
        for cid, pol in subj.items():
            out.append(Obs(
                event_id=ev.event_id, cluster_id=cid_key, company_id=cid, symbol=listed[cid], role="subject",
                event_type=ev.classification.event_type.value, polarity=pol, event_date=when,
                after_close=after_close, is_earnings=bool(ev.extra.get("is_earnings")),
                n_co_events=len(clusters[cid_key]) - 1, title=ev.title, url=ev.url or "",
                flags=["date_ambiguous"] if ambiguous else []))
    return sorted(out, key=lambda o: (o.event_date, o.symbol, o.event_id))


def listed_symbols(market: MarketConfig) -> dict[str, str]:
    out: dict[str, str] = {}
    for c in market.companies:
        lst = c.event_study_listing
        if lst is not None and lst.symbol:
            out[c.id] = lst.symbol
    return out


def flag_confounded(subjects: Sequence[Obs], confound_days: int) -> None:
    """Flag (in place) subjects with another story of the same firm within ``confound_days``."""
    by_symbol: dict[str, list[Obs]] = defaultdict(list)
    for o in subjects:
        if o.pos is not None:
            by_symbol[o.symbol].append(o)
    for group in by_symbol.values():
        for o in group:
            for other in group:
                if other is o or other.cluster_id == o.cluster_id or other.pos is None or o.pos is None:
                    continue
                if abs(other.pos - o.pos) <= confound_days:
                    if "confounded" not in o.flags:
                        o.flags.append("confounded")
                    if other.is_earnings and not o.is_earnings and "confounded_earnings" not in o.flags:
                        o.flags.append("confounded_earnings")


def sample_fingerprint(subjects: Sequence[Obs]) -> str:
    """SHA-256 of the subject sample (ids, dates, types, firms, polarity): which events were tested."""
    h = hashlib.sha256()
    for o in sorted(subjects, key=lambda o: (o.event_id, o.symbol)):
        h.update(f"{o.event_id}|{o.symbol}|{o.event_date}|{int(o.after_close)}|{o.event_type}|{o.polarity}\n".encode())
    return h.hexdigest()


# --------------------------------------------------------------------------- statistics


def cluster_bootstrap_ci(values: Sequence[float], clusters: Sequence[Any], *, n_boot: int, seed: int,
                         level: float = 0.95) -> tuple[float, float]:
    """Percentile interval of the mean, resampling whole clusters (calendar days).

    Events that share day 0 share that day's market-wide and sector-wide shocks, so
    they are resampled together: draw G clusters with replacement from the G observed,
    and take the mean over all events in the drawn clusters (ratio of sums).
    Returns ``(nan, nan)`` with fewer than two clusters.
    """
    v = np.asarray(values, dtype=float)
    codes, uniques = pd.factorize(pd.Series(list(clusters)))
    g = len(uniques)
    if g < 2 or v.size == 0:
        return float("nan"), float("nan")
    sums = np.bincount(codes, weights=v, minlength=g)
    counts = np.bincount(codes, minlength=g).astype(float)
    draw = np.random.default_rng(seed).integers(0, g, size=(n_boot, g))
    means = sums[draw].sum(axis=1) / counts[draw].sum(axis=1)
    lo, hi = np.percentile(means, [100 * (1 - level) / 2, 100 * (1 + level) / 2])
    return float(lo), float(hi)


def signed_result(r: EventResult, sign: int) -> EventResult:
    """Copy of a result with every abnormal return multiplied by ``sign`` (+1 or -1)."""
    out = copy.copy(r)
    out.windows = {k: copy.copy(w) for k, w in r.windows.items()}
    for w in out.windows.values():
        w.car, w.scar, w.t_stat = w.car * sign, w.scar * sign, w.t_stat * sign
    out.event_resid = {t: v * sign for t, v in r.event_resid.items()}
    out.est_resid = np.asarray(r.est_resid) * sign
    return out


_TEST_FIELDS = ("patell_z", "patell_p", "bmp_t", "bmp_p", "kp_t", "kp_p", "sign_z", "sign_p", "rank_z", "rank_p")


def group_tables(
    items: Sequence[tuple[str, EventResult]],
    windows: Sequence[tuple[int, int]],
    design: StudyDesign,
    *,
    sample: str,
    model: str = "M1",
    family: str | None = None,
    with_all: bool = True,
) -> list[dict[str, Any]]:
    """Cross-sectional rows per group and window, with clustered interval and BH q-values.

    ``items`` are ``(group label, result)``. Groups with fewer than
    ``design.min_group_n`` events are descriptive: N and means only, test statistics
    blank. q-values are Benjamini-Hochberg over the Kolari-Pynnonen p-values of the
    inferential groups of one window; the pooled ``ALL`` row is never in the family.
    """
    rows: list[dict[str, Any]] = []
    labels = sorted({g for g, _ in items})
    groups: list[tuple[str, list[EventResult]]] = [(g, [r for gg, r in items if gg == g]) for g in labels]
    if with_all and items:
        groups.append(("ALL", [r for _, r in items]))
    for wdw in windows:
        key = window_key(wdw)
        block: list[dict[str, Any]] = []
        for label, res in groups:
            cs = cross_sectional_tests(res, wdw, n_boot=500, seed=design.seed)
            if cs is None:
                continue
            row: dict[str, Any] = {"sample": sample, "model": model, "group": label, **cs.to_dict()}
            used = [r for r in res if key in r.windows and math.isfinite(r.windows[key].car)]
            lo, hi = cluster_bootstrap_ci([r.windows[key].car for r in used], [r.day0 for r in used],
                                          n_boot=design.n_boot, seed=design.seed)
            row.update(ci_lo=lo, ci_hi=hi, n_dates=len({r.day0 for r in used}),
                       inferential=bool(cs.n >= design.min_group_n), q_value=float("nan"),
                       family=f"{family or sample} {key}")
            if not row["inferential"]:
                for f in _TEST_FIELDS:
                    row[f] = float("nan")
            block.append(row)
        fam = [r for r in block if r["inferential"] and r["group"] != "ALL" and math.isfinite(r["kp_p"])]
        if fam:
            for r, q in zip(fam, benjamini_hochberg([r["kp_p"] for r in fam]), strict=True):
                r["q_value"] = float(q)
        rows.extend(block)
    return rows


# --------------------------------------------------------------------------- the study


def _close_frame(df: pd.DataFrame) -> pd.DataFrame:
    px = df["adj_close"].where(df["adj_close"].notna(), df["close"]) if "adj_close" in df else df["close"]
    out = pd.DataFrame({"close": px.astype(float)})
    if "volume" in df:
        out["volume"] = pd.to_numeric(df["volume"], errors="coerce")
    return out


def run_study(
    events: Sequence[Event],
    market: MarketConfig,
    prices: dict[str, pd.DataFrame],
    *,
    cfg: EventStudyConfig | None = None,
    design: StudyDesign | None = None,
) -> StudyOutput:
    """Run the whole pre-registered analysis. ``prices`` maps symbol -> cached frame."""
    cfg, design = cfg or EventStudyConfig(), design or StudyDesign()
    windows = list(cfg.windows)
    w0 = window_key(windows[0])
    bench = prices[market.benchmark_symbol]
    factors = pd.DataFrame({"mkt": _close_frame(bench)["close"]})
    if market.sector_symbol and market.sector_symbol in prices:
        factors["sector"] = _close_frame(prices[market.sector_symbol])["close"]
    factors = factors.dropna()
    calendar = pd.DatetimeIndex(factors.index)
    listed = listed_symbols(market)

    subjects_all = build_subjects(events, market, design)
    skipped: Counter[str] = Counter()
    missing = sorted({s for s in listed.values() if s not in prices})
    subjects: list[Obs] = []
    for o in subjects_all:
        if o.symbol not in prices:
            skipped["no_prices_for_symbol"] += 1
            continue
        aligned = align_event_day(calendar, o.event_date, after_close=o.after_close)
        if aligned is None:
            skipped["event_after_last_price"] += 1
            continue
        o.pos = aligned[0]
        subjects.append(o)
    flag_confounded(subjects, design.confound_days)

    ret1: dict[str, pd.DataFrame] = {}
    ret2: dict[str, pd.DataFrame] = {}
    for sym in sorted(set(listed.values()) & set(prices)):
        firm = _close_frame(prices[sym])
        ret1[sym] = prepare_returns(firm, factors, log_returns=cfg.log_returns)
        ret2[sym] = prepare_returns(firm, factors[["mkt"]], log_returns=cfg.log_returns)
    own_pos: dict[str, list[int]] = defaultdict(list)
    for o in subjects:
        if o.pos is not None:
            own_pos[o.symbol].append(o.pos)
    own_days = {sym: {calendar[p].date() for p in pos} for sym, pos in own_pos.items()}

    def estimate(o: Obs, when: date, after_close: bool, models: Sequence[str] = ("M1",)) -> dict[str, EventResult]:
        out: dict[str, EventResult] = {}
        exclude = own_days.get(o.symbol, set()) - {when}
        for m in models:
            ret = ret1[o.symbol] if m == "M1" else ret2[o.symbol]
            r = run_event(o.event_id, o.symbol, ret, when, cfg, after_close=after_close, exclude_dates=exclude,
                          market_adjusted=(m == "M3"))
            if r is not None:
                out[m] = r
        return out

    analysed: list[Obs] = []
    for o in subjects:
        o.results = estimate(o, o.event_date, o.after_close, ("M1", "M2", "M3"))
        if "M1" not in o.results:
            skipped["insufficient_history_or_window_incomplete"] += 1
            continue
        analysed.append(o)
    primary = [o for o in analysed if o.primary]

    # ---- rivals: every other listed firm, once per story
    by_story: dict[str, list[Obs]] = defaultdict(list)
    for o in analysed:
        by_story[o.cluster_id].append(o)
    rivals: list[Obs] = []
    n_contaminated = 0
    for story in by_story.values():
        lead = story[0]
        subject_ids = {o.company_id for o in story}
        for cid, sym in listed.items():
            if cid in subject_ids or sym not in prices or lead.pos is None:
                continue
            rv = Obs(event_id=lead.event_id, cluster_id=lead.cluster_id, company_id=cid, symbol=sym, role="rival",
                     event_type=lead.event_type, polarity=0, event_date=lead.event_date,
                     after_close=lead.after_close, title=lead.title, url=lead.url, pos=lead.pos,
                     subject_polarity={o.company_id: o.polarity for o in story},
                     subject_primary={o.company_id: o.primary for o in story})
            if any(abs(p - lead.pos) <= design.confound_days for p in own_pos.get(sym, [])):
                rv.flags.append("rival_contaminated")
                n_contaminated += 1
            rv.results = estimate(rv, rv.event_date, rv.after_close)
            if "M1" in rv.results:
                rivals.append(rv)

    # ---- per-observation rows and paths
    event_rows: list[dict[str, Any]] = []
    paths: dict[str, Any] = {}
    for o in [*analysed, *rivals]:
        r = o.results["M1"]
        flags = sorted(set(r.flags) | set(o.flags))
        for key, w in r.windows.items():
            event_rows.append({
                "event_id": o.event_id, "cluster_id": o.cluster_id, "company_id": o.company_id, "symbol": o.symbol,
                "role": o.role, "event_type": o.event_type, "polarity": o.polarity, "event_date": o.event_date,
                "day0": r.day0, "shifted": r.shifted, "window": key, "car": w.car, "se": w.se, "t_stat": w.t_stat,
                "p_value": w.p_value, "placebo_p": w.placebo_p, "scar": w.scar, "alpha": r.alpha,
                "beta_mkt": r.betas.get("mkt"), "beta_sector": r.betas.get("sector"), "sigma": r.sigma,
                "r2": r.r2, "n_est": r.n_est, "thin_share": r.thin_share, "flags": "|".join(flags),
                "n_co_events": o.n_co_events, "in_primary": o.primary,
                "car_m2": o.results["M2"].windows[key].car if "M2" in o.results else None,
                "car_m3": o.results["M3"].windows[key].car if "M3" in o.results else None,
                "subjects": "|".join(sorted(o.subject_polarity)),
            })
        if o.role == "subject":
            paths[f"{o.event_id}:{o.symbol}"] = {
                "event_id": o.event_id, "symbol": o.symbol, "day0": r.day0.isoformat(),
                "days": sorted(r.car_path), "car": [round(r.car_path[t], 6) for t in sorted(r.car_path)],
                "ar": [round(r.ar_path[t], 6) for t in sorted(r.ar_path)], "sigma": r.sigma,
            }

    # ---- cross-sections
    def typed(obs: Sequence[Obs], model: str = "M1", signed: bool = False) -> list[tuple[str, EventResult]]:
        out: list[tuple[str, EventResult]] = []
        for o in obs:
            if model not in o.results or (signed and o.polarity == 0):
                continue
            out.append((o.event_type, signed_result(o.results[model], o.polarity) if signed else o.results[model]))
        return out

    rows: list[dict[str, Any]] = []
    rows += group_tables(typed(primary), windows, design, sample="subject_unconfounded")
    rows += group_tables(typed(primary, signed=True), windows, design,
                         sample="subject_unconfounded_signed_by_polarity")
    rows += group_tables(typed(analysed), windows, design, sample="subject_all")
    rows += group_tables(typed(analysed, signed=True), windows, design, sample="subject_signed_by_polarity")
    for m in ("M2", "M3"):
        rows += group_tables(typed(primary, m), windows, design, sample="subject_unconfounded", model=m)
        rows += group_tables(typed(primary, m, signed=True), windows, design,
                             sample="subject_unconfounded_signed_by_polarity", model=m)

    clean_rivals = [rv for rv in rivals if "rival_contaminated" not in rv.flags and any(rv.subject_primary.values())]
    rows += group_tables(typed(clean_rivals), windows, design, sample="rival_spillover")

    spill_items: list[tuple[str, EventResult]] = []
    spill_n: dict[str, dict[str, int]] = {}
    for sp in design.spillover_sets:
        if not (set(sp.subjects) | set(sp.rivals)) <= set(listed):
            continue
        n_raw = n_signed = 0
        for rv in clean_rivals:
            if rv.company_id not in sp.rivals:
                continue
            pols = {rv.subject_polarity[c] for c in sp.subjects if rv.subject_primary.get(c)}
            if not pols:
                continue
            spill_items.append((f"{sp.id} raw", rv.results["M1"]))
            n_raw += 1
            if len(pols) == 1 and 0 not in pols:  # one unambiguous subject direction
                spill_items.append((f"{sp.id} signed by subject polarity", signed_result(rv.results["M1"], pols.pop())))
                n_signed += 1
        spill_n[sp.id] = {"raw": n_raw, "signed": n_signed}
    rows += group_tables(spill_items, windows, design, sample="spillover_sets", with_all=False)

    placebo_n: dict[str, dict[str, int]] = {}
    for shift in design.placebo_shifts:
        items: list[tuple[str, EventResult]] = []
        dropped = short = 0
        for o in primary:
            if o.pos is None:
                continue
            p = o.pos - shift
            if p < 0 or any(abs(q - p) <= design.confound_days for q in own_pos.get(o.symbol, [])):
                dropped += 1
                continue
            res = estimate(o, calendar[p].date(), False)
            if "M1" not in res:
                short += 1
                continue
            items.append((o.event_type, res["M1"]))
        placebo_n[str(shift)] = {"n": len(items), "dropped_near_real_event": dropped, "insufficient_history": short}
        rows += group_tables(items, windows, design, sample=f"placebo_minus{shift}")
    summary = pd.DataFrame(rows)

    # ---- structured results
    def pick(sample: str, model: str = "M1", window: str = w0) -> list[dict[str, Any]]:
        if summary.empty:
            return []
        sel = summary[(summary["sample"] == sample) & (summary["model"] == model) & (summary["window"] == window)]
        return [_clean(r) for r in sel.to_dict("records")]

    top = sorted(analysed, key=lambda o: -abs(o.results["M1"].windows[w0].car))[: design.top_n]
    top_rows = []
    for o in top:
        r = o.results["M1"]
        w = r.windows[w0]
        top_rows.append(_clean({
            "event_id": o.event_id, "event_date": o.event_date.isoformat(), "day0": r.day0.isoformat(),
            "symbol": o.symbol, "event_type": o.event_type, "polarity": o.polarity, "car": w.car, "t_stat": w.t_stat,
            "p_value": w.p_value, "placebo_p": w.placebo_p, "flags": sorted(set(r.flags) | set(o.flags)),
            "in_primary": o.primary, "title": o.title, "url": o.url}))

    sanity = []
    for chk in design.sanity_checks:
        hit = next((o for o in analysed if o.symbol == chk.symbol and o.event_date == chk.event_date
                    and re.search(chk.title_pattern, o.title, re.I)), None)
        entry: dict[str, Any] = {"label": chk.label, "event_date": chk.event_date.isoformat(), "symbol": chk.symbol,
                                 "expected": "down" if chk.expected_sign < 0 else "up", "found": hit is not None}
        if hit is not None:
            w = hit.results["M1"].windows[w0]
            entry.update(_clean({
                "car": w.car, "t_stat": w.t_stat, "ar_day0": hit.results["M1"].ar_path.get(0),
                "observed": "down" if w.car < 0 else "up", "agrees": bool((w.car < 0) == (chk.expected_sign < 0)),
                "event_type": hit.event_type, "polarity": hit.polarity, "in_primary": hit.primary,
                "flags": sorted(hit.flags), "title": hit.title, "url": hit.url}))
        sanity.append(entry)

    flags_n = Counter(f for o in analysed for f in set(o.flags))
    flow = {
        "subject_observations": len(subjects_all), "skipped": dict(skipped), "analysed": len(analysed),
        "confounded": int(flags_n.get("confounded", 0)), "date_ambiguous": int(flags_n.get("date_ambiguous", 0)),
        "dropped_from_primary": len(analysed) - len(primary), "primary": len(primary),
        "primary_by_symbol": dict(Counter(o.symbol for o in primary).most_common()),
        "analysed_by_symbol": dict(Counter(o.symbol for o in analysed).most_common()),
        "rival_observations": len(rivals), "rival_contaminated": n_contaminated,
        "rival_used": len(clean_rivals), "spillover_sets": spill_n, "placebo": placebo_n,
    }
    results: dict[str, Any] = {
        "preregistration": {"path": PREREGISTRATION_PATH, "commit": PREREGISTRATION_COMMIT},
        "design": {"confound_days": design.confound_days, "date_span_days": design.date_span_days,
                   "min_group_n": design.min_group_n, "n_boot": design.n_boot, "seed": design.seed,
                   "placebo_shifts": list(design.placebo_shifts), "q_level": design.q_level,
                   "estimation_window": [cfg.est_start, cfg.est_end], "windows": [list(w) for w in windows],
                   "models": {"M1": "market model on " + " + ".join(factors.columns),
                              "M2": "one-factor market model on mkt", "M3": "market-adjusted (R - R_mkt)"}},
        "sample_sha256": sample_fingerprint(subjects_all),
        "flow": flow,
        "by_type": {
            "raw_primary": pick("subject_unconfounded"),
            "signed_primary": pick("subject_unconfounded_signed_by_polarity"),
            "raw_secondary": pick("subject_unconfounded", window=window_key(windows[-1])),
            "signed_secondary": pick("subject_unconfounded_signed_by_polarity", window=window_key(windows[-1])),
        },
        "top_events": top_rows,
        "spillovers": {"sets": [{"id": sp.id, "label": sp.label} for sp in design.spillover_sets],
                       "rows": pick("spillover_sets"), "rows_secondary": pick("spillover_sets",
                                                                             window=window_key(windows[-1])),
                       "by_type": pick("rival_spillover")},
        "robustness": {
            "M2": pick("subject_unconfounded", "M2"), "M3": pick("subject_unconfounded", "M3"),
            "M2_signed": pick("subject_unconfounded_signed_by_polarity", "M2"),
            "M3_signed": pick("subject_unconfounded_signed_by_polarity", "M3"),
            "including_confounded": pick("subject_all"),
            "including_confounded_signed": pick("subject_signed_by_polarity"),
            "placebo": {str(s): pick(f"placebo_minus{s}") for s in design.placebo_shifts},
        },
        "sanity_checks": sanity,
        "disclaimer": DISCLAIMER,
    }
    results["statements"] = statements(results)
    status = {
        "available": bool(analysed), "n_observations": len(analysed) + len(rivals), "n_subject": len(analysed),
        "n_subject_unconfounded": len(primary), "n_rival": len(rivals), "skipped": dict(skipped),
        "symbols_without_prices": missing, "factors": list(factors.columns),
        "price_range": [f"{calendar.min():%Y-%m-%d}", f"{calendar.max():%Y-%m-%d}"] if len(calendar) else [],
        "preregistration": results["preregistration"], "sample_sha256": results["sample_sha256"],
    }
    if not analysed:
        status["reason"] = "no event had enough price history around it"
    return StudyOutput(status=status, event_rows=event_rows, summary=summary, paths=paths, results=results)


def _clean(row: dict[str, Any]) -> dict[str, Any]:
    """JSON-safe copy: NaN/inf -> None, numpy scalars -> Python."""
    out: dict[str, Any] = {}
    for k, v in row.items():
        if isinstance(v, np.generic):
            v = v.item()
        if isinstance(v, float) and not math.isfinite(v):
            v = None
        out[str(k)] = v
    return out


# --------------------------------------------------------------------------- wording


def _pct(v: Any, digits: int = 2) -> str:
    return "–" if v is None else f"{100 * float(v):+.{digits}f}%"


def _num(v: Any, digits: int = 2) -> str:
    return "–" if v is None else f"{float(v):.{digits}f}"


def _label(s: str) -> str:
    return s.replace("_", " ")


def verdict(row: dict[str, Any], q_level: float = 0.05) -> str:
    """The pre-registered wording for one group row."""
    if not row.get("inferential"):
        return "too few events to test"
    q, p = row.get("q_value"), row.get("kp_p")
    if q is not None and q < q_level:
        return "significant"
    if p is not None and p < 0.05:
        return "nominal, does not survive correction"
    return "not significant"


def statements(res: dict[str, Any]) -> list[str]:
    """Plain sentences generated from the numbers (so the text cannot drift from them)."""
    q_level = float(res["design"]["q_level"])
    flow = res["flow"]
    out = [f"{flow['analysed']} subject observations could be analysed; {flow['dropped_from_primary']} were dropped "
           f"from the primary sample ({flow['confounded']} confounded by another story of the same firm within "
           f"±{res['design']['confound_days']} trading days, {flow['date_ambiguous']} with an ambiguous date), "
           f"leaving {flow['primary']}."]
    for fam, name in (("raw_primary", "Mean CAR[-1,+1] by event type"),
                      ("signed_primary", "Polarity-signed CAR[-1,+1] by event type")):
        rows = [r for r in res["by_type"][fam] if r["group"] != "ALL"]
        tested = [r for r in rows if r.get("inferential")]
        sig = [r for r in tested if verdict(r, q_level) == "significant"]
        nominal = [r for r in tested if verdict(r, q_level).startswith("nominal")]
        if not tested:
            out.append(f"{name}: no event type has the {res['design']['min_group_n']} events needed "
                       "for a test.")
            continue
        text = f"{name}: {len(tested)} event types tested. "
        if sig:
            text += ("Significant after Benjamini–Hochberg correction: " + "; ".join(
                f"{_label(r['group'])} (N={r['n']}, mean {_pct(r['mean_car'])}, q={_num(r['q_value'], 3)})"
                for r in sig) + ". ")
        else:
            text += "None is significant after Benjamini–Hochberg correction. "
        if nominal:
            text += ("Nominal only (p<0.05 before correction): " + "; ".join(
                f"{_label(r['group'])} (N={r['n']}, mean {_pct(r['mean_car'])}, p={_num(r['kp_p'], 3)}, "
                f"q={_num(r['q_value'], 3)})" for r in nominal) + ".")
        bmp = [r for r in tested if r.get("bmp_p") is not None and r["bmp_p"] < 0.05]
        ci = [r for r in tested if r.get("ci_lo") is not None and (r["ci_lo"] > 0 or r["ci_hi"] < 0)]
        text += (f" Without the cross-correlation adjustment, {len(bmp)} of {len(tested)} reach p<0.05 on the BMP "
                 f"test, and the clustered bootstrap interval excludes zero for {len(ci)} of {len(tested)} "
                 "(both uncorrected for the number of types).")
        out.append(text.strip())
    out.append(KP_NOTE)
    sp = res["spillovers"]["rows"]
    tested = [r for r in sp if r.get("inferential")]
    sig = [r for r in tested if verdict(r, q_level) == "significant"]
    if not tested:
        out.append("Rival spillovers: no pre-specified set has enough events for a test.")
    elif sig:
        out.append("Rival spillovers significant after correction: " + "; ".join(
            f"{r['group']} (N={r['n']}, mean {_pct(r['mean_car'])}, q={_num(r['q_value'], 3)})" for r in sig) + ".")
    else:
        out.append(f"Rival spillovers: none of the {len(tested)} testable pre-specified sets is significant after "
                   "correction.")
    for shift, rows in res["robustness"]["placebo"].items():
        tested = [r for r in rows if r.get("inferential") and r["group"] != "ALL"]
        hits = [r for r in tested if r.get("kp_p") is not None and r["kp_p"] < 0.05]
        allrow = next((r for r in rows if r["group"] == "ALL"), None)
        if allrow:
            out.append(f"Placebo dates {shift} trading days earlier: pooled mean {_pct(allrow['mean_car'])} "
                       f"(N={allrow['n']}); {len(hits)} of {len(tested)} event types reach p<0.05 uncorrected.")
    agree = [c for c in res["sanity_checks"] if c.get("found")]
    if agree:
        out.append(f"Direction check against public reporting: {sum(1 for c in agree if c['agrees'])} of "
                   f"{len(agree)} pre-named events have the reported sign.")
    out.append(UNREGISTERED_RUN_NOTE)
    out.append(DISCLAIMER)
    return out


def _table(rows: Sequence[dict[str, Any]], q_level: float, with_q: bool = True) -> list[str]:
    head = ["Group", "N", "Days", "Mean CAR", "95% interval (clustered bootstrap)", "Median", "BMP t", "KP t",
            "KP p", "Sign p", "Rank p"] + (["BH q", "Reading"] if with_q else [])
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        if r.get("withheld"):
            # a robustness-model cell of one or two events (eventstudy/publish.py): N and the note, no statistic
            cells = [_label(str(r["group"])), str(r["n"]), str(r.get("n_dates", "")), str(r["withheld"])]
            cells += ["–"] * (len(head) - len(cells))
            out.append("| " + " | ".join(cells) + " |")
            continue
        ci = "–" if r.get("ci_lo") is None else f"{_pct(r['ci_lo'])} to {_pct(r['ci_hi'])}"
        cells = [_label(str(r["group"])), str(r["n"]), str(r.get("n_dates", "")), _pct(r["mean_car"]), ci,
                 _pct(r["median_car"]), _num(r.get("bmp_t")), _num(r.get("kp_t")), _num(r.get("kp_p"), 3),
                 _num(r.get("sign_p"), 3), _num(r.get("rank_p"), 3)]
        if with_q:
            cells += [_num(r.get("q_value"), 3) if r["group"] != "ALL" else "n/a",
                      "pooled, not in the family" if r["group"] == "ALL" else verdict(r, q_level)]
        out.append("| " + " | ".join(cells) + " |")
    return out


def render_report(res: dict[str, Any], status: dict[str, Any]) -> str:
    """Markdown report of one run (written to ``data/derived/eventstudy_report.md``)."""
    d, flow, q = res["design"], res["flow"], float(res["design"]["q_level"])
    pre = res["preregistration"]
    px = status.get("prices") or {}
    source = ("SYNTHETIC demo series" if status.get("synthetic_prices")
              else "real daily adjusted closes, " + ("/".join(px.get("providers", [])) or "provider not recorded"))
    lines = [
        "# Event study: results of the latest run", "",
        "*Generated by `radar eventstudy`; do not edit. The reading of the first real run, written by hand, is in "
        "`docs/eventstudy_results.md`.*", "",
        f"Run at {status.get('generated_at', '?')}. Prices {' to '.join(status.get('price_range', []))} ({source}). "
        f"Pre-registration: `{pre['path']}` at commit `{pre['commit']}`. Sample fingerprint "
        f"`{res['sample_sha256'][:16]}`.", "",
        f"> {res['disclaimer']}", "",
        "## In plain words", "", *[f"* {s}" for s in res["statements"]], "",
        "## Sample", "",
        f"* Subject observations (story × listed firm): {flow['subject_observations']}; "
        f"not analysable: {flow['skipped'] or 'none'}; analysed: {flow['analysed']} "
        f"({', '.join(f'{k} {v}' for k, v in flow['analysed_by_symbol'].items())}).",
        f"* Confounded (another story of the same firm within ±{d['confound_days']} trading days): "
        f"{flow['confounded']}; ambiguous date: {flow['date_ambiguous']}; **primary sample: {flow['primary']}** "
        f"({', '.join(f'{k} {v}' for k, v in flow['primary_by_symbol'].items())}).",
        f"* Model {d['models']['M1']}; estimation window {d['estimation_window']}; groups with fewer than "
        f"{d['min_group_n']} events are not tested; q is Benjamini–Hochberg within each table.", "",
    ]
    cov = px.get("symbols") or {}
    if cov:
        lines += ["Symbols: " + "; ".join(
            f"{s} ({v['first']} to {v['last']}, {v['rows']} days)" if v.get("resolved") else f"{s} UNRESOLVED"
            for s, v in sorted(cov.items())) + ".", ""]
    bt = res["by_type"]
    lines += ["## By event type, CAR[-1,+1], primary sample (primary family)", "", *_table(bt["raw_primary"], q), "",
              "## By event type, polarity-signed CAR[-1,+1]", "",
              "CAR × the polarity assigned before prices were seen; events with polarity 0 are left out.", "",
              *_table(bt["signed_primary"], q), "",
              "## By event type, CAR[0,+5] (secondary)", "", *_table(bt["raw_secondary"], q), "",
              "### Signed, CAR[0,+5]", "", *_table(bt["signed_secondary"], q), "",
              f"## Largest individual moves (top {len(res['top_events'])} by |CAR[-1,+1]|, confounded included)", "",
              "Single-event p-values are unadjusted; with this many events some large t values are expected by "
              "chance.", "",
              "| Date | Symbol | Type | Polarity | CAR | t | p | Placebo p | Flags | Event |", "|---|---|---|---|---|---|---|---|---|---|"]
    for e in res["top_events"]:
        title = str(e["title"]).replace("|", "/")[:110]
        link = f"[{title}]({e['url']})" if e.get("url") else title
        lines.append(f"| {e['event_date']} | {e['symbol']} | {_label(e['event_type'])} | {e['polarity']:+d} | "
                     f"{_pct(e['car'])} | {_num(e['t_stat'])} | {_num(e['p_value'], 3)} | {_num(e['placebo_p'], 3)} | "
                     f"{', '.join(e['flags']) or '–'} | {link} |")
    sp = res["spillovers"]
    lines += ["", "## Rival spillovers (pre-specified sets), CAR[-1,+1]", "",
              "; ".join(f"**{s['id']}** {s['label']}" for s in sp["sets"]) + ". Signed = rival CAR × the subject's "
              "polarity (negative reads as competitive, positive as class-wide). "
              f"Rival observations: {flow['rival_observations']}, of which {flow['rival_contaminated']} dropped "
              "because the rival had its own event within the confounding distance.", "",
              *_table(sp["rows"], q), "", "### All rivals by event type (descriptive)", "",
              *_table(sp["by_type"], q, with_q=False), "",
              "## Robustness", "", "### One-factor market model (M2)", "", *_table(res["robustness"]["M2"], q), "",
              "### Market-adjusted returns (M3)", "", *_table(res["robustness"]["M3"], q), "",
              "### Confounded and date-ambiguous events included (M1)", "",
              *_table(res["robustness"]["including_confounded"], q), "",
              "### Same, polarity-signed", "", *_table(res["robustness"]["including_confounded_signed"], q), ""]
    for shift, rows in res["robustness"]["placebo"].items():
        n = flow["placebo"].get(shift, {})
        lines += [f"### Placebo: {shift} trading days before each primary event", "",
                  f"{n.get('n', 0)} placebo dates ({n.get('dropped_near_real_event', 0)} dropped for being near a "
                  f"real event, {n.get('insufficient_history', 0)} without enough history).", "",
                  *_table(rows, q, with_q=False), ""]
    # The day-0 abnormal return of a single event is withheld from published results on
    # real prices (eventstudy/publish.py); the column is shown only when the values are there.
    day0 = any("ar_day0" in c for c in res["sanity_checks"])
    lines += ["## Direction checks named in the pre-registration", "",
              "| Event | Reported direction | CAR[-1,+1] | " + ("Abnormal return on day 0 | " if day0 else "")
              + "Agrees | Label and flags |",
              "|---|---|---|---|---|" + ("---|" if day0 else "")]
    for c in res["sanity_checks"]:
        if not c.get("found"):
            lines.append(f"| {c['label']} ({c['event_date']}, {c['symbol']}) | {c['expected']} | not in the sample | "
                         + ("– | " if day0 else "") + "– | – |")
            continue
        lines.append(f"| {c['label']} ({c['event_date']}, {c['symbol']}) | {c['expected']} | {_pct(c['car'])} | "
                     + (f"{_pct(c.get('ar_day0'))} | " if day0 else "")
                     + f"{'yes' if c['agrees'] else 'NO'} | {_label(c['event_type'])}, "
                     f"polarity {c['polarity']:+d}{', ' + ', '.join(c['flags']) if c['flags'] else ''} |")
    if not day0 and res["sanity_checks"]:
        lines += ["", "Per-event paths and day-0 abnormal returns are withheld pending a licence check of the price "
                  "provider's terms (2026-12-14); the CAR over the window is shown."]
    lines += ["", "The reported directions are the AI author's recollection of public reporting; the magnitudes "
              "above are this study's estimates and were not compared with any published figure.", ""]
    return "\n".join(lines)
