"""Held-out evaluation protocol: sampling is seeded and blind, scoring is hand-checkable."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest

import event_radar
from event_radar.classify.heldout import SHEET_COLUMNS, classifier_fingerprint, draw_sample, score
from event_radar.pipeline import _wilson
from event_radar.schema import Classification, Event
from event_radar.taxonomy import EventType


def _event(i: int, method: str, etype: EventType, canonical: bool = True) -> Event:
    # SYNTHETIC events: only ids, methods and types matter here
    ev = Event(event_id=f"ev{i:03d}", market="obesity", source_id="src", source_tier=1, title=f"Title {i}",
               summary="s", url="https://example.org/x", event_date=date(2026, 1, 1 + i % 28),
               fetched_at=datetime(2026, 12, 12, tzinfo=UTC), raw_uid="r")
    ev.classification = Classification(event_type=etype, method=method, confidence=0.9)
    ev.is_canonical = canonical
    return ev


@pytest.fixture()
def events() -> list[Event]:
    out = [_event(i, "rules" if i % 3 else "none", EventType.RECALL) for i in range(60)]
    out += [_event(100 + i, "structured", EventType.LABEL_CHANGE) for i in range(40)]
    out += [_event(200 + i, "rules", EventType.RECALL, canonical=False) for i in range(10)]
    return out


def test_sample_is_seeded_stratified_blind_and_excludes_dev_items(events) -> None:
    rows = draw_sample(events, n_text=20, n_structured=10, seed=1, exclude_titles=["title 5", "TITLE 101"])
    assert rows == draw_sample(list(reversed(events)), n_text=20, n_structured=10, seed=1,
                               exclude_titles=["title 5", "TITLE 101"])  # input order does not matter
    assert rows != draw_sample(events, n_text=20, n_structured=10, seed=2)
    assert sum(r["stratum"] == "text" for r in rows) == 20 and sum(r["stratum"] == "structured" for r in rows) == 10
    ids = {r["item_id"] for r in rows}
    assert len(ids) == 30 and not ids & {"ev005", "ev101"} and not any(i.startswith("ev2") for i in ids)
    for r in rows:  # blind: nothing on the sheet reveals what the pipeline predicted
        assert set(r) == set(SHEET_COLUMNS)
        assert r["event_type"] == "" and r["polarity"] == "" and r["status"] == "unlabeled"
        assert "recall" not in " ".join(r.values()).lower() and "label_change" not in " ".join(r.values()).lower()
    # asking for more than a stratum holds returns the whole stratum, not an error
    assert sum(r["stratum"] == "structured" for r in draw_sample(events, n_text=5, n_structured=500)) == 40


def test_score_hand_computed() -> None:
    # 10 labelled rows; the pipeline agrees on 8.
    #   human:    A A A A A A B B B B        pipeline: A A A A A B B B B A
    # accuracy = 8/10. Cohen's kappa: p_o = 0.8; marginals human A .6 B .4, pipeline A .6 B .4
    #   p_e = .6*.6 + .4*.4 = .52 -> kappa = (.8-.52)/(1-.52) = 0.58333
    # F1(A) = 2*5/(6+6) = .8333, F1(B) = 2*3/(4+4) = .75 -> macro-F1 = 0.79167
    a, b = "recall", "label_change"
    human = [a] * 6 + [b] * 4
    pipe = [a] * 5 + [b] + [b] * 3 + [a]
    sheet = [{"item_id": f"i{k}", "stratum": "text" if k < 5 else "structured", "title": f"t{k}", "event_type": h,
              "status": "human-labeled", "labeler": "EZ", "event_type_2": h if k != 0 else b,
              "relevant": "n" if k in (2, 7) else "y"}
             for k, h in enumerate(human)]
    sheet.append({"item_id": "i10", "stratum": "text", "event_type": "", "status": "unlabeled"})
    sheet.append({"item_id": "i11", "stratum": "text", "event_type": "not_a_type", "status": "human-labeled"})
    sheet.append({"item_id": "gone", "stratum": "text", "event_type": a, "status": "human-labeled"})
    res = score(sheet, {f"i{k}": p for k, p in enumerate(pipe)}, n_boot=300, seed=1)
    assert res["n_sheet"] == 13 and res["n_labeled"] == 11 and res["n_missing_prediction"] == 1
    assert not res["complete"] and res["status"].startswith("partial") and res["labelers"] == ["EZ"]
    o = res["overall"]
    assert o["n"] == 10 and o["accuracy"] == pytest.approx(0.8)
    assert o["kappa"] == pytest.approx(0.58333, abs=1e-4) and o["macro_f1"] == pytest.approx(0.79167, abs=1e-4)
    assert o["accuracy_ci95"][0] < 0.8 <= o["accuracy_ci95"][1] <= 1.0
    assert res["by_stratum"]["text"]["n"] == 5 and res["by_stratum"]["text"]["accuracy"] == pytest.approx(1.0)
    assert res["by_stratum"]["structured"]["accuracy"] == pytest.approx(0.6)
    assert [d["item_id"] for d in res["disagreements"]] == ["i5", "i9"]
    # second annotator disagrees with the first on one of ten items
    assert res["inter_annotator"]["n"] == 10 and res["inter_annotator"]["agreement"] == pytest.approx(0.9)
    assert res["relevance"] == {"n": 10, "relevant": 8, "precision": 0.8}  # two of ten judged off-topic


def test_score_without_labels_reports_waiting() -> None:
    res = score([{"item_id": "x", "event_type": "", "status": "unlabeled"}], {"x": "recall"})
    assert res["status"] == "awaiting human labels" and res["n_labeled"] == 0 and "overall" not in res


def test_fingerprint_is_stable_and_wilson_interval_is_right() -> None:
    pkg = Path(event_radar.__file__).parent
    fp = classifier_fingerprint(pkg)
    assert fp == classifier_fingerprint(pkg) and len(fp) == 64
    # Wilson 95% interval for 32/37: p = .8649, z = 1.96
    #   centre = (p + z^2/2n)/(1 + z^2/n) = (.864865 + .051913)/1.103826 = .830541
    #   half = z*sqrt(p(1-p)/n + z^2/4n^2)/(1 + z^2/n) = 1.959964*sqrt(.003159 + .000702)/1.103826 = .110331
    lo, hi = _wilson(32, 37)
    assert lo == pytest.approx(0.7202, abs=1e-3) and hi == pytest.approx(0.9409, abs=1e-3)
