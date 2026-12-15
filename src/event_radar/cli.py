"""``radar`` command-line interface.

    radar ingest | normalize | classify | dedup | signals | eventstudy | score | brief | build-site | run-all
    radar events --entity retatrutide --from 2026-07-01 --to 2026-09-30     (query the stored events)
    radar sources                                                           (adapters and their status)

Common options: ``--market obesity``, ``--data-dir data``, ``--offline`` (replay
fixtures, write to ``build/demo-data`` unless ``--data-dir`` is given),
``--since YYYY-MM-DD`` (ingest lookback; default 30 days), ``--now`` (freeze the clock).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import yaml

from . import __version__
from .pipeline import (
    Settings,
    stage_classify,
    stage_dedup,
    stage_eventstudy,
    stage_ingest,
    stage_normalize,
    stage_score,
    stage_signals,
)

STAGES = ["ingest", "normalize", "classify", "dedup", "signals", "eventstudy", "score", "brief", "build-site"]


def _stage_brief(s: Settings) -> Any:
    from .brief import stage_brief

    return stage_brief(s)


def _stage_site(s: Settings) -> Any:
    from .site.builder import stage_build_site

    return stage_build_site(s)


RUNNERS: dict[str, Callable[[Settings], Any]] = {
    "ingest": stage_ingest,
    "normalize": stage_normalize,
    "classify": stage_classify,
    "dedup": stage_dedup,
    "signals": stage_signals,
    "eventstudy": stage_eventstudy,
    "score": stage_score,
    "brief": _stage_brief,
    "build-site": _stage_site,
}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="radar", description="Pharma Event Radar pipeline")
    p.add_argument("--version", action="version", version=f"radar {__version__}")
    p.add_argument("command", choices=[*STAGES, "run-all", "sources", "events"])
    p.add_argument("--market", default="obesity")
    p.add_argument("--data-dir", type=Path, default=None)
    p.add_argument("--markets-dir", type=Path, default=Path("markets"))
    p.add_argument("--gold-dir", type=Path, default=Path("gold"))
    p.add_argument("--site-out", type=Path, default=None,
                   help="site output folder (default: site/dist, or build/demo-site with --offline)")
    p.add_argument("--fixtures", type=Path, default=Path("tests/fixtures"))
    p.add_argument("--offline", action="store_true", help="replay fixtures instead of using the network")
    p.add_argument("--since", type=date.fromisoformat, default=None, help="ingest lookback start (YYYY-MM-DD)")
    p.add_argument("--now", type=datetime.fromisoformat, default=None, help="freeze the clock (ISO timestamp)")
    p.add_argument("--only", action="append", default=None, metavar="SOURCE_ID", help="ingest only this source")
    p.add_argument("--from-stage", choices=STAGES, default=None, help="run-all: resume from this stage")
    p.add_argument("--skip", action="append", choices=STAGES, default=None, metavar="STAGE",
                   help="run-all: leave this stage out and keep its committed output (repeatable). The site "
                        "workflow skips 'eventstudy': prices are not in the repository, so only the ingest "
                        "run can recompute it")
    p.add_argument("--llm", action="store_true", help="enable the optional LLM hook (needs ANTHROPIC_API_KEY)")
    p.add_argument("-v", "--verbose", action="store_true")
    q = p.add_argument_group("events query (radar events ...)")
    q.add_argument("--entity", default=None, help="market-config id or name of a drug or company (e.g. retatrutide)")
    q.add_argument("--type", dest="event_type", default=None, help="event type (e.g. regulatory_approval)")
    q.add_argument("--from", dest="date_from", type=date.fromisoformat, default=None, help="first event date")
    q.add_argument("--to", dest="date_to", type=date.fromisoformat, default=None, help="last event date")
    q.add_argument("--grep", default=None, help="case-insensitive text in title or summary")
    q.add_argument("--limit", type=int, default=50)
    q.add_argument("--all-items", action="store_true", help="include duplicate reports of the same story")
    q.add_argument("--format", choices=["text", "md", "tsv", "json"], default="text")
    return p


def query_events(s: Settings, a: argparse.Namespace) -> list[dict[str, Any]]:
    """Stored events matching the ``radar events`` filters, most important first within a date."""
    market, store = s.market(), s.store()
    wanted: str | None = None
    if a.entity:
        key = a.entity.strip().casefold()
        names = {c.id: c.name for c in market.companies} | {d.id: (d.inn or d.id) for d in market.drugs}
        hits = [i for i, n in names.items() if key in (i.casefold(), n.casefold())]
        hits = hits or [i for i, n in names.items() if key in i.casefold() or key in n.casefold()]
        if not hits:
            raise SystemExit(f"unknown entity {a.entity!r}; known ids: {', '.join(sorted(names))}")
        wanted = hits[0]
    needle = a.grep.casefold() if a.grep else None
    rows: list[dict[str, Any]] = []
    for ev in store.read_events():
        if not (a.all_items or ev.is_canonical):
            continue
        if wanted and not any(m.entity_id == wanted for m in ev.entities):
            continue
        if a.event_type and ev.classification.event_type.value != a.event_type:
            continue
        if (a.date_from and ev.event_date < a.date_from) or (a.date_to and ev.event_date > a.date_to):
            continue
        if needle and needle not in f"{ev.title} {ev.summary}".casefold():
            continue
        pol = next((int(p.polarity) for p in ev.polarity if p.entity_id == wanted), None) if wanted else None
        rows.append({"date": ev.event_date.isoformat(), "type": ev.classification.event_type.value,
                     "importance": round(ev.importance.score) if ev.importance else None,
                     "polarity": pol, "sources": ev.cluster_size, "publisher": ev.publisher or ev.source_id,
                     "title": ev.title, "url": ev.url})
    rows.sort(key=lambda r: (r["date"], r["importance"] or 0), reverse=True)
    return rows[: max(a.limit, 0)]


def print_events(rows: list[dict[str, Any]], fmt: str) -> None:
    if fmt == "json":
        print(json.dumps(rows, indent=1, ensure_ascii=False))
        return
    if fmt == "tsv":
        print("\t".join(["date", "type", "importance", "polarity", "sources", "publisher", "title", "url"]))
        for r in rows:
            print("\t".join("" if r[k] is None else str(r[k]) for k in
                            ("date", "type", "importance", "polarity", "sources", "publisher", "title", "url")))
        return
    sign = {1: "+", -1: "-", 0: "0", None: " "}
    for r in rows:
        imp = "--" if r["importance"] is None else f"{r['importance']:>2}"
        if fmt == "md":
            print(f"- **{r['date']}** · {r['type'].replace('_', ' ')} · importance {imp.strip()} · "
                  f"[{r['title']}]({r['url']}) ({r['publisher']})")
        else:
            print(f"{r['date']}  {imp}  {sign[r['polarity']]}  {r['type']:<24.24}  {r['title'][:110]}\n"
                  f"{'':16}{r['url']}")
    if fmt == "text":
        print(f"[radar] {len(rows)} stories (labels are automatic; follow the links). Not investment advice.")


def settings_from_args(a: argparse.Namespace) -> Settings:
    now = a.now
    if now is None and a.offline:
        manifest = a.fixtures / "manifest.yaml"
        if manifest.exists():
            captured = (yaml.safe_load(manifest.read_text("utf-8")) or {}).get("captured_at")
            if captured:
                now = datetime.fromisoformat(str(captured))
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    data_dir = a.data_dir or (Path("build/demo-data") if a.offline else Path("data"))
    # The demo never touches the tracked real build in site/dist (review round 1, O1).
    site_out = a.site_out or (Path("build/demo-site") if a.offline else Path("site/dist"))
    if a.offline and a.since is None:
        a.since = date(2024, 12, 1)  # the demo replays everything the fixtures contain
    return Settings(market_id=a.market, data_dir=data_dir, markets_dir=a.markets_dir, gold_dir=a.gold_dir,
                    site_out=site_out, offline=a.offline, fixtures_dir=a.fixtures, now=now, since=a.since,
                    only_sources=a.only, use_llm=a.llm)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(asctime)s %(levelname)s %(message)s")
    s = settings_from_args(args)
    if args.command == "sources":
        from .sources import ALL_SOURCES

        for cls in ALL_SOURCES:
            print(f"{cls.id:22s} {cls.status:15s} {cls.name}")
        return 0
    if args.command == "events":
        print_events(query_events(s, args), args.format)
        return 0
    todo = STAGES if args.command == "run-all" else [args.command]
    if args.command == "run-all" and args.from_stage:
        todo = STAGES[STAGES.index(args.from_stage):]
    if args.command == "run-all" and args.skip:
        todo = [name for name in todo if name not in args.skip]
    for name in todo:
        try:
            result = RUNNERS[name](s)
        except Exception as exc:
            print(f"[radar] stage {name} FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
            if args.verbose:
                raise
            return 1
        print(f"[radar] {name}: {_brief(result)}")
    if "build-site" in todo:
        kind = "DEMO site (saved fixtures, synthetic prices)" if s.offline else "site"
        print(f"[radar] {kind} written to {s.site_out}/ - preview with:\n"
              f"        python -m http.server 8000 --bind 127.0.0.1 --directory {s.site_out}\n"
              f"        then open http://127.0.0.1:8000")
    return 0


def _brief(result: Any) -> str:
    if isinstance(result, dict) and result and all(hasattr(v, "ok") for v in result.values()):
        ok = sum(1 for v in result.values() if v.ok)
        new = sum(v.records_new for v in result.values())
        bad = [k for k, v in result.items() if v.error]
        skipped = [k for k, v in result.items() if v.skipped_reason]
        return f"{ok}/{len(result)} sources ok, {new} new records, failed={bad}, skipped={skipped}"
    if isinstance(result, list):
        return f"{len(result)} items"
    if isinstance(result, dict):
        slim = {k: v for k, v in result.items() if isinstance(v, int | float | str | bool) and k != "generated_at"}
        return json.dumps(slim, default=str)[:300]
    return str(result)[:300]


if __name__ == "__main__":
    raise SystemExit(main())
