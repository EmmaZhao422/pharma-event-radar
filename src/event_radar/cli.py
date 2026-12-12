"""``radar`` command-line interface.

    radar ingest | normalize | classify | dedup | signals | eventstudy | score | brief | build-site | run-all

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
    p.add_argument("command", choices=[*STAGES, "run-all", "sources"])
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
    p.add_argument("--llm", action="store_true", help="enable the optional LLM hook (needs ANTHROPIC_API_KEY)")
    p.add_argument("-v", "--verbose", action="store_true")
    return p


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
    todo = STAGES if args.command == "run-all" else [args.command]
    if args.command == "run-all" and args.from_stage:
        todo = STAGES[STAGES.index(args.from_stage):]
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
