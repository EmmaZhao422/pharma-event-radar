"""Scoring of human labels (scripts/score_human_labels.py) and blindness of the labeling page.

Every submission used here is synthetic TEST data built inside the test (labeler ids
start with ``test`` or live only in a temporary folder); none is a person's label.
"""

from __future__ import annotations

import csv
import importlib.util
import json
import re
from pathlib import Path

import pytest

from event_radar.site.builder import publish_labeling
from event_radar.taxonomy import EVENT_TYPES

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("score_human_labels", ROOT / "scripts" / "score_human_labels.py")
shl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shl)


def test_wilson_hand_computed():
    # k=8, n=10, z=1.959964: centre = (0.8 + 0.19207)/1.38415 = 0.71672,
    # half = 1.959964*sqrt(0.016 + 0.0096036)/1.38415 = 0.22659
    lo, hi = shl.wilson(8, 10)
    assert lo == pytest.approx(0.4902, abs=5e-4) and hi == pytest.approx(0.9433, abs=5e-4)
    assert shl.wilson(0, 0) is None
    assert shl.wilson(10, 10)[1] == pytest.approx(1.0)


def test_kappa_hand_computed():
    # 2x2 table: 20 yes/yes, 5 yes/no, 10 no/yes, 15 no/no. p_o = 35/50 = 0.7;
    # p_e = (25*30 + 25*20)/2500 = 0.5; kappa = (0.7-0.5)/(1-0.5) = 0.4
    pairs = [("y", "y")] * 20 + [("y", "n")] * 5 + [("n", "y")] * 10 + [("n", "n")] * 15
    assert shl.cohen_kappa(pairs) == pytest.approx(0.4)
    assert shl.cohen_kappa([("a", "a")] * 5) is None  # one class only: p_e = 1
    assert shl.cohen_kappa([("a", "b"), ("b", "a")]) == pytest.approx(-1.0)
    r = shl.agreement(pairs, n_boot=400, seed=0)
    assert r["agree"] == 35 and r["confusion"]["y"] == {"n": 5, "y": 20}
    assert r["per_class"]["y"] == {"human": 25, "machine": 30, "both": 20, "precision": pytest.approx(2 / 3),
                                  "recall": pytest.approx(0.8)}
    lo, hi = r["kappa_ci95"]
    assert lo < 0.4 < hi and r == shl.agreement(pairs, n_boot=400, seed=0)  # deterministic


def test_served_sheet_is_blind_and_is_the_frozen_sheet():
    sheet = json.loads((ROOT / "labeling" / "sheet.json").read_text("utf-8"))
    with open(ROOT / "gold" / "heldout" / "obesity" / "labeling_sheet.csv", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert [i["item_id"] for i in sheet["items"]] == [r["item_id"] for r in rows]  # same items, same order
    allowed = {"item_id", "title", "publisher", "date", "summary", "url", "entities"}
    for item in sheet["items"]:
        assert set(item) == allowed
        assert all(set(e) == {"id", "name", "type"} for e in item["entities"])
    manifest = json.loads((ROOT / "labeling" / "manifest.json").read_text("utf-8"))
    frozen = json.loads((ROOT / "gold" / "heldout" / "obesity" / "manifest.json").read_text("utf-8"))
    assert manifest["draw"]["sealed_predictions_sha256"] == frozen["sealed_predictions_sha256"]


def test_page_never_requests_machine_labels_and_offers_the_taxonomy():
    js = (ROOT / "labeling" / "app" / "label.js").read_text("utf-8")
    assert re.findall(r"fetch\(([^,)]+)", js) == ["CFG.sheet", '"human_eval.json"']
    assert "localStorage" in js and js.count("try {") >= 3  # storage access is wrapped
    cfg = (ROOT / "labeling" / "app" / "config.js").read_text("utf-8")
    block = cfg[cfg.index('id: "event_type"'):cfg.index('id: "polarity"')]
    assert re.findall(r'\{ v: "([a-z_]+)"', block) == EVENT_TYPES
    assert 'sheet: "sheet.json"' in cfg


def test_publish_hook_copies_page_and_nothing_with_labels(tmp_path):
    assert publish_labeling(tmp_path, ROOT)
    names = sorted(p.name for p in (tmp_path / "label").iterdir())
    assert names == ["config.js", "human_eval.json", "index.html", "label.css", "label.js", "sheet.json"]
    status = json.loads((tmp_path / "label" / "human_eval.json").read_text("utf-8"))
    assert "display" in status and "confusion" not in json.dumps(status)
    assert not publish_labeling(tmp_path / "x", tmp_path)  # a tree without labeling/ publishes nothing


def test_no_test_or_fake_submission_is_committed():
    for path in (ROOT / "labeling" / "submissions").glob("*.json"):
        data = json.loads(path.read_text("utf-8"))
        assert not str(data.get("labeler", "test")).startswith("test"), f"{path.name} is a test file"
        assert "test" not in path.name and "fake" not in path.name


def _submission(labeler: str, rows: list[dict], when: str = "2026-12-14T10:00:00.000Z") -> dict:
    return {"schema": "human-labels/1", "project": "pharma-event-radar", "sheet_id": "heldout-obesity-20261212",
            "labeler": labeler, "exported_at": when, "n_items_in_sheet": 120, "n_labeled": len(rows), "labels": rows}


def _rows(machine: dict, ids: list[str], flip_every: int = 0) -> list[dict]:
    """TEST rows that copy the stored labels, with every ``flip_every``-th type changed."""
    out = []
    for n, i in enumerate(ids):
        t = machine[i]["event_type"]
        if flip_every and n % flip_every == 0:
            t = "other" if t != "other" else "litigation"
        out.append({"item_id": i, "labeled_at": "2026-12-14T09:00:00.000Z", "note": "", "relevant": "y",
                    "event_type": t, "polarity": dict(machine[i]["polarity"]), "source_unreachable": False,
                    "seen_machine_label": False})
    return out


def test_scoring_flow_with_synthetic_test_submissions(tmp_path):
    sheet = shl.load_sheet(ROOT)
    ids = sheet["ids"]
    machine = shl.load_machine(ROOT, ids)
    sub = tmp_path / "submissions"
    sub.mkdir()

    summary, report = shl.build(ROOT, sub, n_boot=100)
    assert summary["status"] == "none" and summary["display"] == "No human labels yet"

    # a labeler id starting with "test" is scored in the report but never counted as human
    (sub / "labels_event-radar_test-fake_2026-12-14.json").write_text(
        json.dumps(_submission("test-fake", _rows(machine, ids[:30]))), "utf-8")
    summary, report = shl.build(ROOT, sub, n_boot=100)
    assert summary["display"] == "No human labels yet" and summary["labelers"] == []
    assert "TEST FILE" in report and "30/30 agree = 1.00" in report

    # two synthetic labelers in a temporary folder: interim figures and inter-annotator kappa
    (sub / "a.json").write_text(json.dumps(_submission("aa", _rows(machine, ids[:60], flip_every=4))), "utf-8")
    (sub / "b.json").write_text(json.dumps(_submission("bb", _rows(machine, ids[:40]))), "utf-8")
    summary, report = shl.build(ROOT, sub, n_boot=100)
    assert summary["status"] == "partial" and summary["labelers"][0] == {"id": "aa", "n_labeled": 60,
                                                                          "last_export": "2026-12-14"}
    assert summary["display"].startswith("Human-verified: n=60 of 120 (interim), labeler aa, exported 2026-12-14.")
    et = summary["fields"]["event_type"]
    assert et["n"] == 60 and et["agree"] == 45 and et["accuracy"] == pytest.approx(0.75)
    assert et["accuracy_ci95"][0] < 0.75 < et["accuracy_ci95"][1]
    assert summary["primary"]["stratum"] == "text"
    ia = summary["inter_annotator"]
    assert ia["labelers"] == ["aa", "bb"] and ia["event_type"]["n"] == 40 and ia["event_type"]["agree"] == 30
    assert all(i not in report for i in ids)  # no per-item comparison is published

    # a newer export of the same labeler replaces older answers item by item
    newer = _rows(machine, ids[:1])
    newer[0]["labeled_at"] = "2026-12-15T09:00:00.000Z"
    (sub / "a2.json").write_text(json.dumps(_submission("aa", newer, "2026-12-15T10:00:00.000Z")), "utf-8")
    summary, _ = shl.build(ROOT, sub, n_boot=100)
    assert summary["fields"]["event_type"]["agree"] == 46 and summary["labelers"][0]["last_export"] == "2026-12-15"

    out = tmp_path / "filled.csv"
    assert shl.fill_sheet(ROOT, sub, out) == 0
    with open(out, encoding="utf-8", newline="") as fh:
        filled = list(csv.DictReader(fh))
    assert sum(r["status"] == "human-labeled" for r in filled) == 60 and filled[0]["labeler"] == "aa"
    assert sum(bool(r["event_type_2"]) for r in filled) == 40


def test_bad_submissions_are_rejected_with_a_reason(tmp_path):
    ids = set(shl.load_sheet(ROOT)["ids"])
    cases = {"wrong project": {**_submission("aa", []), "project": "pharma-talent-atlas"},
             "wrong sheet": {**_submission("aa", []), "sheet_id": "old"},
             "bad labeler": _submission("Emma Zhao", []),
             "unknown item": _submission("aa", [{"item_id": "nope"}])}
    for name, data in cases.items():
        p = tmp_path / f"{name}.json"
        p.write_text(json.dumps(data), "utf-8")
        with pytest.raises(shl.BadSubmission):
            shl.read_submission(p, "heldout-obesity-20261212", ids)
    (tmp_path / "broken.json").write_text("{", "utf-8")
    assert shl.main(["--submissions", str(tmp_path), "--out", str(tmp_path / "o")]) == 2
