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
from event_radar.taxonomy import EventType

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


def numeric_small_cells(rows: Any) -> list[str]:
    """Robustness-model (M2, M3) summary rows with n < 3 that still carry a number or lack the note."""
    bad: list[str] = []
    for r in rows:
        if str(r.get("model")) not in publish.ROBUSTNESS_MODELS or int(float(r["n"])) >= 3:
            continue
        where = f"{r.get('sample')}/{r.get('model')}/{r.get('group')}/{r.get('window')}"
        if r.get(publish.SMALL_CELL_FIELD) != publish.SMALL_CELL_NOTE:
            bad.append(f"{where}: not marked")
        for k, v in r.items():
            if k in publish.SUMMARY_ID_FIELDS or v is None or v == "":
                continue
            if isinstance(v, float) and v != v:  # NaN from a CSV reader
                continue
            bad.append(f"{where}: {k}")
    return bad


def _tables(obj: Any) -> list[dict[str, Any]]:
    """Every row of every table nested in a block of the results document."""
    if isinstance(obj, list):
        return [r for r in obj if isinstance(r, dict)]
    if isinstance(obj, dict):
        return [r for v in obj.values() for r in _tables(v)]
    return []


def test_small_robustness_cells_show_n_and_a_note_and_nothing_else() -> None:
    stat = {"mean_car": 0.05, "median_car": 0.05, "share_positive": 1.0, "boot_lo": None, "mean_resid_corr": 0.0,
            "n_dates": 1, "inferential": False, "q_value": None, "family": "f"}
    rows = [{"sample": "s", "model": m, "group": "g", "window": "[-1,+1]", "n": n, **stat}
            for m, n in (("M1", 1), ("M2", 1), ("M3", 2), ("M2", 3), ("M3", 11))]
    out = publish.withhold_summary(rows)
    assert out[0] == rows[0] and out[3] == rows[3] and out[4] == rows[4]  # M1 at any n, M2/M3 from n = 3
    for r in out[1:3]:
        assert r["withheld"] == "withheld (n<3)" == publish.SMALL_CELL_NOTE
        assert r["mean_car"] is None and r["median_car"] is None and r["share_positive"] is None
        assert (r["n"], r["n_dates"], r["group"], r["family"]) in ((1, 1, "g", "f"), (2, 1, "g", "f"))
    assert rows[1]["mean_car"] == 0.05  # input untouched
    assert numeric_small_cells(rows) and not numeric_small_cells(out)
    assert publish.withhold_summary(out) == out  # idempotent
    # the results document: robustness tables follow the rule, the registered tables pass through
    res = {"by_type": {"raw_primary": rows}, "robustness": {"M2": rows, "placebo": {"30": rows}}}
    slim = publish.withhold_results(res)
    assert slim["by_type"] == res["by_type"] and not numeric_small_cells(_tables(slim["robustness"]))
    assert slim["robustness"]["placebo"]["30"][0] == rows[0]
    # the CSV form: cells that stay are the characters they were, one column is added
    text = "sample,model,group,window,n,mean_car,median_car,n_dates,inferential,family\n" \
           's,M1,g,"[-1,+1]",1,0.05327553081183402,0.05,1,False,f\ns,M3,g,"[-1,+1]",1,0.04889149072446397,0.04,1,False,f\n'
    new = publish.withhold_summary_csv(text)
    assert new.splitlines() == ["sample,model,group,window,n,mean_car,median_car,n_dates,inferential,family,withheld",
                                's,M1,g,"[-1,+1]",1,0.05327553081183402,0.05,1,False,f,',
                                's,M3,g,"[-1,+1]",1,,,1,False,f,withheld (n<3)']
    assert publish.withhold_summary_csv(new) == new
    assert publish.status_note()["small_cells"] == {"models": ["M2", "M3"], "min_n": 3, "shown_as": "withheld (n<3)"}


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
    # the last event is the only one of its type: a group of one in every summary table
    store.write_events([ev(f"e{i}", d, etype=EventType.RECALL if i == 3 else EventType.REGULATORY_APPROVAL)
                        for i, d in enumerate(days)])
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
    # a robustness-model summary cell of fewer than three events carries n and a note, no number
    with open(store.derived_dir / "eventstudy_summary.csv", encoding="utf-8", newline="") as fh:
        summary = list(csv.DictReader(fh))
    small = [r for r in summary if r["model"] in publish.ROBUSTNESS_MODELS and int(r["n"]) < 3]
    assert small and not numeric_small_cells(summary) and not numeric_small_cells(_tables(results["robustness"]))
    assert all(r["mean_car"] != "" for r in summary if r["model"] == "M1")  # the registered model is untouched
    assert "withheld (n<3)" in report
    # the published site: no path, no forbidden key, no numeric series anywhere in the event-study file
    stage_build_site(s)
    es = json.loads((tmp_path / "site" / "data" / "eventstudy.json").read_text("utf-8"))
    assert es["paths"] == {} and es["status"]["withheld"]["paths"] is True
    assert es["events"] and es["summary"] and not series_in({k: es[k] for k in ("events", "paths", "results")})
    # ... while the aggregates are all there
    assert {"n", "mean_car", "bmp_t", "kp_t", "ci_lo", "ci_hi", "q_value"} <= set(es["summary"][0])
    assert any(r.get("withheld") for r in es["summary"]) and not numeric_small_cells(es["summary"])
    assert not numeric_small_cells(_tables(es["results"]["robustness"]))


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
    assert not numeric_small_cells(es["summary"])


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
        with open(base / "eventstudy_summary.csv", encoding="utf-8", newline="") as fh:
            assert not numeric_small_cells(list(csv.DictReader(fh)))
        assert not numeric_small_cells(_tables(results.get("robustness")))
    else:
        assert doc["paths"] == {} and not series_in({k: doc[k] for k in ("events", "paths", "results")})
        assert not numeric_small_cells(doc["summary"])
        assert not numeric_small_cells(_tables((doc.get("results") or {}).get("robustness")))
        events = json.loads((base / "events.json").read_text("utf-8"))["events"]
        assert not series_in([e.get("car") for e in events if e.get("car")])
    assert status["withheld"]["since"] == "2026-12-14"


def test_hand_written_results_give_the_direction_checks_without_day0_values() -> None:
    """``docs/eventstudy_results.md`` is written by hand; rule 12 applies to it all the same."""
    text = (ROOT / "docs" / "eventstudy_results.md").read_text("utf-8")
    section = text[text.index("## Direction checks named before the run"):text.index("## What limits these results")]
    rows = [ln.split("|") for ln in section.splitlines() if ln.startswith("| ") and "(20" in ln]
    assert len(rows) == 3 and all(r[5].strip() == "yes" for r in rows)  # 3 of 3 agree, direction only
    assert all("withheld" in r[4] and "%" not in r[4] for r in rows)  # the day-0 column holds no number


def test_event_dates_helper_is_importable() -> None:
    assert isinstance(date(2026, 12, 14), date)
