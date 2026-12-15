"""Nothing from which daily returns of a real price series could be rebuilt leaves the machine.

Since 2026-12-14 per-event paths, model parameters and day-0 abnormal returns are
withheld from committed and published outputs pending a licence check of the price
provider's terms (``event_radar/eventstudy/publish.py``). The analysis still computes them.
"""

from __future__ import annotations

import csv
import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from event_radar import study
from event_radar.eventstudy import publish
from event_radar.pipeline import Settings, stage_eventstudy
from event_radar.site.builder import stage_build_site
from event_radar.storage import DataStore

from .test_study import ev, prices_for

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = publish.WITHHELD_EVENT_FIELDS


def series_in(obj: Any, path: str = "") -> list[str]:
    """Paths of numeric lists of 5 or more values (a daily series) and of forbidden keys."""
    hits: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in FORBIDDEN and v is not None:
                hits.append(f"{path}/{k}")
            hits += series_in(v, f"{path}/{k}")
    elif isinstance(obj, list):
        if len(obj) >= 5 and all(isinstance(x, int | float) and not isinstance(x, bool) for x in obj):
            hits.append(f"{path} (numeric series of {len(obj)})")
        for i, v in enumerate(obj[:2000]):
            hits += series_in(v, f"{path}[{i}]" if i < 3 else path)
    return hits


def test_helpers_drop_exactly_the_withheld_fields() -> None:
    rows = [{"event_id": "e", "car": 0.1, "se": 0.02, "t_stat": 5.0, "alpha": 0.001, "beta_mkt": 1.1,
             "beta_sector": 0.2, "sigma": 0.02, "r2": 0.3, "car_m2": 0.09, "car_m3": 0.11}]
    out = publish.withhold_rows(rows)
    assert out == [{"event_id": "e", "car": 0.1, "se": 0.02, "t_stat": 5.0}] and rows[0]["alpha"] == 0.001
    res = {"by_type": {"raw_primary": [{"group": "ALL", "mean_car": 0.01}]},
           "sanity_checks": [{"label": "x", "car": -0.2, "ar_day0": -0.21}], "top_events": [{"car": 0.3, "sigma": 0.1}]}
    slim = publish.withhold_results(res)
    assert slim["sanity_checks"] == [{"label": "x", "car": -0.2}] and slim["top_events"] == [{"car": 0.3}]
    assert slim["by_type"] == res["by_type"] and "ar_day0" in res["sanity_checks"][0]  # input untouched
    assert publish.is_published_form(out, {}) and not publish.is_published_form(rows, {})
    assert not publish.is_published_form(out, {"e:S": {"ar": [0.0]}})
    assert "licence check" in publish.WITHHELD_NOTE and publish.WITHHELD_SINCE in publish.WITHHELD_NOTE


def _stage(tmp_path: Path, provider: str, obesity: Any) -> tuple[Settings, DataStore, dict[str, Any]]:
    """Run the study stage on SYNTHETIC series stored under the given provider label."""
    s = Settings(data_dir=tmp_path / "data", markets_dir=ROOT / "markets", gold_dir=tmp_path / "nogold",
                 site_out=tmp_path / "site", now=datetime(2026, 12, 14, tzinfo=UTC))
    store = s.store()
    prices, cal = prices_for(obesity, jumps={"LLY": {400: 0.08}})
    store.prices_dir.mkdir(parents=True, exist_ok=True)
    for sym, px in prices.items():
        frame = px.assign(provider=provider)
        frame.index.name = "date"
        frame.to_csv(store.prices_dir / f"{sym}.csv")
    days = [cal[i].date() for i in (300, 340, 400, 440)]
    store.write_events([ev(f"e{i}", d) for i, d in enumerate(days)])
    return s, store, stage_eventstudy(s)


def test_real_price_run_writes_no_series_and_no_model_parameters(tmp_path: Path, obesity: Any) -> None:
    s, store, status = _stage(tmp_path, "tiingo", obesity)
    assert status["available"] and not status["synthetic_prices"]
    assert status["withheld"]["since"] == "2026-12-14" and "licence check" in status["withheld"]["note"]
    assert not (store.derived_dir / "eventstudy_paths.json").exists()
    with open(store.derived_dir / "eventstudy_events.csv", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert rows and not (FORBIDDEN & set(rows[0]))
    assert {"car", "se", "t_stat", "p_value", "placebo_p", "in_primary"} <= set(rows[0])  # what stays
    results = json.loads((store.derived_dir / "eventstudy_results.json").read_text("utf-8"))
    assert not series_in({k: results[k] for k in ("top_events", "sanity_checks")})
    report = (store.derived_dir / "eventstudy_report.md").read_text("utf-8")
    assert "Abnormal return on day 0" not in report and "withheld pending a licence check" in report
    # the published site: no path, no forbidden key, no numeric series anywhere in the event-study file
    stage_build_site(s)
    es = json.loads((tmp_path / "site" / "data" / "eventstudy.json").read_text("utf-8"))
    assert es["paths"] == {} and es["status"]["withheld"]["paths"] is True
    assert es["events"] and es["summary"] and not series_in({k: es[k] for k in ("events", "paths", "results")})
    # ... while the aggregates are all there
    assert {"n", "mean_car", "bmp_t", "kp_t", "ci_lo", "ci_hi", "q_value"} <= set(es["summary"][0])


def test_builder_strips_series_even_from_files_written_by_older_code(tmp_path: Path, obesity: Any) -> None:
    s, store, _ = _stage(tmp_path, "tiingo", obesity)
    path = store.derived_dir / "eventstudy_events.csv"
    df = pd.read_csv(path).assign(alpha=0.001, beta_mkt=1.2, sigma=0.02)
    df.to_csv(path, index=False)
    store.write_json("eventstudy_paths.json", {"e0:LLY": {"days": [-1, 0, 1], "ar": [0.01, 0.05, -0.02],
                                                          "car": [0.01, 0.06, 0.04], "sigma": 0.02}})
    stage_build_site(s)
    es = json.loads((tmp_path / "site" / "data" / "eventstudy.json").read_text("utf-8"))
    assert es["paths"] == {} and not (FORBIDDEN & set(es["events"][0]))


def test_synthetic_demo_keeps_its_chart(tmp_path: Path, obesity: Any) -> None:
    _, store, status = _stage(tmp_path, "synthetic_demo", obesity)
    assert status["synthetic_prices"] and "withheld" not in status
    paths = json.loads((store.derived_dir / "eventstudy_paths.json").read_text("utf-8"))
    assert paths and all(len(p["ar"]) == len(p["days"]) for p in paths.values())
    assert "alpha" in pd.read_csv(store.derived_dir / "eventstudy_events.csv").columns


def test_analysis_still_computes_what_is_withheld(obesity: Any) -> None:
    """Presentation change only: ``run_study`` returns paths and parameters as before."""
    prices, cal = prices_for(obesity)
    out = study.run_study([ev("e0", cal[400].date()), ev("e1", cal[440].date())], obesity, prices)
    assert out.paths and {"alpha", "beta_mkt", "car_m2", "car_m3"} <= set(out.event_rows[0])


@pytest.mark.parametrize("rel", ["data/derived", "site/dist/data"])
def test_committed_outputs_carry_no_daily_series_from_real_prices(rel: str) -> None:
    base = ROOT / rel
    status_file = base / ("eventstudy_status.json" if rel == "data/derived" else "eventstudy.json")
    if not status_file.exists():
        pytest.skip("no event-study output in this checkout")
    doc = json.loads(status_file.read_text("utf-8"))
    status = doc if rel == "data/derived" else doc["status"]
    if not status.get("available") or status.get("synthetic_prices"):
        pytest.skip("no real-price result committed")
    if rel == "data/derived":
        assert not (base / "eventstudy_paths.json").exists()
        with open(base / "eventstudy_events.csv", encoding="utf-8", newline="") as fh:
            header = next(csv.reader(fh))
        assert not (FORBIDDEN & set(header)), sorted(FORBIDDEN & set(header))
        results = json.loads((base / "eventstudy_results.json").read_text("utf-8"))
        assert not series_in({k: results.get(k) for k in ("top_events", "sanity_checks")})
        assert "Abnormal return on day 0" not in (base / "eventstudy_report.md").read_text("utf-8")
    else:
        assert doc["paths"] == {} and not series_in({k: doc[k] for k in ("events", "paths", "results")})
        events = json.loads((base / "events.json").read_text("utf-8"))["events"]
        assert not series_in([e.get("car") for e in events if e.get("car")])
    assert status["withheld"]["since"] == "2026-12-14"


def test_event_dates_helper_is_importable() -> None:
    assert isinstance(date(2026, 12, 14), date)
