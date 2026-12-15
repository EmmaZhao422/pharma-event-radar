"""Hand-checked diagnostics of the weak-label layer (classify/diagnostics.py)."""

from __future__ import annotations

import numpy as np
import pytest

from event_radar.classify import EventClassifier
from event_radar.classify.diagnostics import cohen_kappa, diagnose, rule_diagnostics, wilson
from event_radar.classify.heldout import classifier_fingerprint
from event_radar.classify.label_model import ABSTAIN
from event_radar.taxonomy import EventType

from .helpers import make_event

A = ABSTAIN
#            r0  r1  r2          six events, three rules, classes 0/1
L = np.array([[0,  0,  A],      # r0 and r1 agree
              [0,  0,  A],
              [0,  0,  1],      # r2 disagrees with both
              [0,  A,  1],      # r0 against r2
              [A,  A,  1],      # r2 alone
              [A,  A,  A]])     # nothing fires


def test_coverage_overlap_conflict_by_hand() -> None:
    d = rule_diagnostics(L, ["r0", "r1", "r2"], reference=[0, 0, 1, 1, None, 0], classes=["zero", "one"])
    r0, r1, r2 = d["rules"]
    assert (r0["n_fired"], r1["n_fired"], r2["n_fired"]) == (4, 3, 3)
    assert r0["coverage"] == pytest.approx(4 / 6)
    assert r0["overlap"] == 1.0 and r1["overlap"] == 1.0 and r2["overlap"] == pytest.approx(2 / 3)
    assert r0["conflict"] == pytest.approx(2 / 4)      # events 2 and 3
    assert r1["conflict"] == pytest.approx(1 / 3)      # event 2
    assert r2["conflict"] == pytest.approx(2 / 3)      # events 2 and 3; alone on event 4
    assert (r0["votes_for"], r2["votes_for"]) == ("zero", "one")
    # reference accuracy: r0 fires on events 0-3 with truth 0,0,1,1 -> 2 of 4; r2 on 2,3 (truth 1,1) and 4 (no truth)
    assert r0["reference"] == {"n": 4, "correct": 2, "accuracy": 0.5, "ci95": list(wilson(2, 4))}
    assert r2["reference"]["n"] == 2 and r2["reference"]["accuracy"] == 1.0
    assert d["coverage_any"] == pytest.approx(5 / 6) and d["coverage_two_or_more"] == pytest.approx(4 / 6)
    assert d["n_conflicted"] == 2 and d["conflict_among_multi_vote"] == pytest.approx(2 / 4)
    assert d["pairs"] == []                             # no pair reaches five co-firings


def test_pair_agreement_and_lift_by_hand() -> None:
    # two rules that always fire together on 5 of 50 events: lift = 5 * 50 / (5 * 5) = 10
    big = np.full((50, 3), A)
    big[:5, 0] = 0
    big[:5, 1] = 0
    big[5:25, 2] = 1
    d = rule_diagnostics(big, ["a", "b", "c"], classes=["zero", "one"])
    assert d["pairs"] == [{"a": "a", "b": "b", "n_both": 5, "agreement": 1.0, "lift": 10.0, "same_type": True}]


def test_wilson_and_kappa_reference_values() -> None:
    lo, hi = wilson(32, 37)
    assert (lo, hi) == pytest.approx((0.7202, 0.9409), abs=1e-4)   # the gold-set interval (0.72 to 0.94)
    assert wilson(0, 0)[0] != wilson(0, 0)[0]                      # nan
    # 2x2 table [[20, 5], [10, 15]]: po = 0.7, pe = 0.5 -> kappa = 0.4
    a = [0] * 25 + [1] * 25
    b = [0] * 20 + [1] * 5 + [0] * 10 + [1] * 15
    assert cohen_kappa(a, b) == pytest.approx(0.4)
    assert cohen_kappa([0, 0], [0, 0]) != cohen_kappa([0, 0], [0, 0])  # chance agreement 1 -> nan


def test_diagnose_on_events_finds_a_rule_that_contradicts_source_structure(linker, repo_root) -> None:
    """Template titles of label supplements say "FDA approves": two approval rules fire together
    and outvote the label rule, although the source fixes the type as a label change."""
    events = []
    for i in range(12):
        e = make_event(f"FDA approves labeling supplement S-{i} for Wegovy (semaglutide), NDA215256", linker=linker)
        e.event_id, e.structured_type = f"lab{i}", EventType.LABEL_CHANGE
        events.append(e)
    for i in range(12):
        e = make_event(f"Recall of semaglutide injection lot {i} by a compounding pharmacy", linker=linker)
        e.event_id, e.structured_type = f"rec{i}", EventType.RECALL
        events.append(e)
    clf = EventClassifier().fit(events, run_cv=False)
    fp = classifier_fingerprint(repo_root / "src" / "event_radar")
    d = diagnose(events, clf.label_model, fingerprint=fp)
    by = {r["name"]: r for r in d["rules"]}
    assert by["recall"]["reference"]["accuracy"] == 1.0 and by["label_change"]["reference"]["accuracy"] == 1.0
    assert by["approval_fda_approves"]["reference"] == {"n": 12, "correct": 0, "accuracy": 0.0,
                                                        "ci95": list(wilson(0, 12))}
    assert {r["name"] for r in d["overestimated_rules"]} >= {"approval_fda_approves"}
    twin = next(p for p in d["pairs"] if {p["a"], p["b"]} == {"approval_verb", "approval_fda_approves"})
    assert twin["n_both"] == 12 and twin["agreement"] == 1.0 and twin["same_type"]
    assert twin["lift"] == pytest.approx(12 * 24 / (12 * 12))  # 2: they fire together on half of the items
    rv = d["rules_vs_structure"]
    assert rv["n_structured"] == 24 and rv["n_with_votes"] == 24 and rv["accuracy"] == pytest.approx(0.5)
    assert rv["confusions"][0] == {"structure": "label_change", "rules": "regulatory_approval", "n": 12}
    assert d["classifier_fingerprint"] == fp and len(d["notes"]) == 3
    # an empty build does not crash
    empty = diagnose([], EventClassifier().label_model)
    assert empty["n_events"] == 0 and empty["rules_vs_structure"]["n_with_votes"] == 0
