"""Classifier tests. All headlines are ILLUSTRATIVE strings written for the tests."""

from __future__ import annotations

import numpy as np
import pytest

from event_radar.classify import (
    LabelModel,
    TextClassifier,
    apply_lfs,
    classify_events,
    majority_vote,
)
from event_radar.classify.evaluate import (
    brier_multiclass,
    cross_validate,
    expected_calibration_error,
    reliability_table,
    score_predictions,
)
from event_radar.classify.lfs import ABSTAIN, LABELING_FUNCTIONS
from event_radar.taxonomy import EVENT_TYPES, EventType

from .helpers import make_event

HEADLINES: list[tuple[str, EventType]] = [
    ("FDA approves Lilly's oral GLP-1 orforglipron for chronic weight management", EventType.REGULATORY_APPROVAL),
    ("Novo Nordisk wins EU approval for higher-dose Wegovy", EventType.REGULATORY_APPROVAL),
    ("FDA issues complete response letter for Amgen obesity filing", EventType.REGULATORY_REJECTION_CRL),
    ("FDA rejects application for weekly obesity shot", EventType.REGULATORY_REJECTION_CRL),
    ("Zepbound label update adds sleep apnea data", EventType.LABEL_CHANGE),
    ("FDA warns consumers about counterfeit Ozempic pens", EventType.SAFETY_COMMUNICATION),
    ("EMA's PRAC starts safety review of GLP-1 medicines", EventType.SAFETY_COMMUNICATION),
    ("Pharmacy recalls compounded semaglutide vials over sterility", EventType.RECALL),
    ("Wegovy shortage resolved, FDA says", EventType.SHORTAGE_SUPPLY),
    ("Retatrutide phase 3 trial met primary endpoint with 24% weight loss", EventType.TRIAL_READOUT_POSITIVE),
    ("Zepbound beats Wegovy in head-to-head trial", EventType.TRIAL_READOUT_POSITIVE),
    ("Pfizer obesity pill fails in mid-stage study", EventType.TRIAL_READOUT_NEGATIVE),
    ("CagriSema trial results fall short of expectations", EventType.TRIAL_READOUT_NEGATIVE),
    ("Viking phase 2 data underwhelms investors with mixed results", EventType.TRIAL_READOUT_MIXED),
    ("Amgen initiates phase 3 study of MariTide", EventType.TRIAL_STATUS_CHANGE),
    ("Pfizer to buy obesity biotech in $7 billion acquisition", EventType.DEAL_LICENSING_MNA),
    ("Roche signs licensing agreement for amylin drug", EventType.DEAL_LICENSING_MNA),
    ("Novo cuts Wegovy list price for cash-pay patients", EventType.PRICING_ACCESS_POLICY),
    ("Medicare to cover obesity drugs under new pilot", EventType.PRICING_ACCESS_POLICY),
    ("Lilly sues telehealth firm over compounded tirzepatide", EventType.LITIGATION),
    ("Lilly to invest $5 billion in new manufacturing plant", EventType.MANUFACTURING_CAPACITY),
    ("Novo Nordisk cuts full-year guidance as Wegovy sales slow", EventType.FINANCIAL_GUIDANCE),
    ("Study published in NEJM links semaglutide to lower dementia risk in cohort", EventType.SCIENTIFIC_PUBLICATION),
    ("Analysts raise price target on Lilly shares", EventType.OTHER),
]


@pytest.mark.parametrize(("title", "expected"), HEADLINES)
def test_rules_label_illustrative_headlines(title: str, expected: EventType, linker) -> None:
    ev = make_event(title, linker=linker)
    L = apply_lfs([ev])
    votes = {EVENT_TYPES[v] for v in L[0] if v != ABSTAIN}
    assert expected.value in votes, f"no LF voted {expected.value}; votes={votes}"
    top = majority_vote(L, len(EVENT_TYPES))[0]
    assert top[EVENT_TYPES.index(expected.value)] == top.max()


@pytest.mark.parametrize("title", [
    "Lilly seeks FDA approval for obesity pill",
    "Novo awaits FDA decision on CagriSema",
    "FDA sets PDUFA date for orforglipron",
])
def test_pending_regulatory_news_is_not_an_approval(title: str, linker) -> None:
    L = apply_lfs([make_event(title, linker=linker)])
    assert EVENT_TYPES.index("regulatory_approval") not in set(L[0])


def test_lf_names_unique() -> None:
    names = [lf.name for lf in LABELING_FUNCTIONS]
    assert len(names) == len(set(names))


def test_majority_vote_and_abstain() -> None:
    L = np.array([[0, 0, 1], [ABSTAIN, ABSTAIN, ABSTAIN], [2, ABSTAIN, ABSTAIN]])
    p = majority_vote(L, 3)
    assert p[0] == pytest.approx([2 / 3, 1 / 3, 0])
    assert p[1].sum() == 0
    assert p[2] == pytest.approx([0, 0, 1])


def _synthetic_votes(n: int, accs: list[float], k: int, cover: float, seed: int = 0):
    """SYNTHETIC LF votes with planted accuracies."""
    rng = np.random.default_rng(seed)
    y = rng.integers(0, k, n)
    L = np.full((n, len(accs)), ABSTAIN)
    for j, a in enumerate(accs):
        fire = rng.random(n) < cover
        right = rng.random(n) < a
        wrong = (y + rng.integers(1, k, n)) % k
        L[fire, j] = np.where(right, y, wrong)[fire]
    return L, y


def test_label_model_recovers_planted_accuracies() -> None:
    accs = [0.95, 0.9, 0.8, 0.6, 0.4]
    L, y = _synthetic_votes(6000, accs, k=4, cover=0.7)
    lm = LabelModel(n_classes=4).fit(L)
    assert lm.accuracies == pytest.approx(accs, abs=0.04)
    post = lm.predict_proba(L)
    covered = (L != ABSTAIN).any(axis=1)
    acc_lm = (post[covered].argmax(1) == y[covered]).mean()
    mv = majority_vote(L, 4)
    acc_mv = (mv[covered].argmax(1) == y[covered]).mean()
    assert acc_lm >= acc_mv  # weighting by learned accuracy should not hurt
    assert post[~covered].sum() == 0


def test_label_model_no_votes() -> None:
    L = np.full((5, 3), ABSTAIN)
    lm = LabelModel(n_classes=3).fit(L)
    assert lm.predict_proba(L).sum() == 0


def _toy_corpus(n_per: int = 30, seed: int = 0) -> tuple[list[str], list[str]]:
    """SYNTHETIC three-class corpus with distinctive vocabulary."""
    rng = np.random.default_rng(seed)
    vocab = {
        "recall": ["recall", "lot", "sterility", "pharmacy", "vials", "withdrawn"],
        "regulatory_approval": ["approves", "approval", "FDA", "indication", "cleared", "authorized"],
        "litigation": ["lawsuit", "court", "sues", "judge", "patent", "settlement"],
    }
    filler = ["drug", "company", "obesity", "today", "new", "weekly", "patients", "said"]
    texts, labels = [], []
    for lab, words in vocab.items():
        for _ in range(n_per):
            toks = list(rng.choice(words, 3)) + list(rng.choice(filler, 4))
            rng.shuffle(toks)
            texts.append(" ".join(toks))
            labels.append(lab)
    return texts, labels


def test_text_classifier_learns_and_calibrates() -> None:
    texts, labels = _toy_corpus()
    clf = TextClassifier(classes=list(EVENT_TYPES)).fit(texts, labels)
    assert clf.is_fitted and clf.calibrated
    p = clf.predict_proba(["judge dismisses patent lawsuit", "pharmacy recall of vials lot"])
    assert p.shape == (2, len(EVENT_TYPES))
    assert p.sum(axis=1) == pytest.approx([1, 1])
    assert clf.predict(["judge dismisses patent lawsuit"]) == ["litigation"]
    assert clf.predict(["pharmacy recall of vials lot"]) == ["recall"]


def test_text_classifier_skips_tiny_classes_and_handles_single_class() -> None:
    texts, labels = _toy_corpus()
    texts += ["odd one"]
    labels += ["shortage_supply"]
    clf = TextClassifier(classes=list(EVENT_TYPES)).fit(texts, labels)
    assert clf.skipped_classes == ["shortage_supply"]
    one = TextClassifier(classes=list(EVENT_TYPES)).fit(["a b"] * 10, ["recall"] * 10)
    assert not one.is_fitted
    assert one.predict_proba(["x"]).sum() == 0


def test_cross_validation_report() -> None:
    texts, labels = _toy_corpus(n_per=25)
    rep = cross_validate(texts, labels, EVENT_TYPES, n_splits=5)
    assert rep is not None
    assert rep.macro_f1 > 0.9 and rep.accuracy > 0.9
    assert rep.brier is not None and rep.brier < 0.3
    assert rep.ece is not None and 0 <= rep.ece <= 1
    assert len(rep.confusion) == 3 and sum(map(sum, rep.confusion)) == 75
    assert cross_validate(texts[:4], labels[:4], EVENT_TYPES) is None


def test_brier_and_calibration_hand_computed() -> None:
    probs = np.array([[0.8, 0.2], [0.4, 0.6]])
    # truth = class 0 for both: ((.2^2+.2^2) + (.6^2+.6^2)) / 2 = (0.08 + 0.72) / 2 = 0.40
    assert brier_multiclass(probs, np.array([0, 0])) == pytest.approx(0.40)
    conf = np.array([0.95, 0.95, 0.55, 0.55])
    correct = np.array([1.0, 1.0, 1.0, 0.0])
    table = reliability_table(conf, correct, n_bins=10)
    assert [r["n"] for r in table] == [2, 2]
    # ECE = 0.5*|1 - .95| + 0.5*|.5 - .55| = 0.05
    assert expected_calibration_error(conf, correct) == pytest.approx(0.05)


def test_kappa_against_gold_hand_computed() -> None:
    # 2x2 agreement table [[20, 5], [10, 15]]: po = 0.70, pe = 0.5 -> kappa = 0.40
    gold = ["a"] * 25 + ["b"] * 25
    pred = ["a"] * 20 + ["b"] * 5 + ["a"] * 10 + ["b"] * 15
    rep = score_predictions(gold, pred, ["a", "b"])
    assert rep.kappa == pytest.approx(0.40)
    assert rep.accuracy == pytest.approx(0.70)
    assert rep.confusion == [[20, 5], [10, 15]]


def test_classify_events_decision_order(obesity, linker) -> None:
    events = [make_event(t, linker=linker) for t, _ in HEADLINES]
    # variations give the model something to learn from
    events += [make_event(t + " - report", linker=linker, publisher="Wire") for t, _ in HEADLINES]
    structured = make_event("Compounded semaglutide injection, 5 mg/mL", linker=linker,
                            source_id="openfda_enforcement", structured_type=EventType.RECALL)
    unknown = make_event("Zxqv plumbus announcement", linker=linker)
    events += [structured, unknown]
    rep = classify_events(events, obesity, run_cv=False)
    assert structured.classification.method == "structured"
    assert structured.classification.event_type == EventType.RECALL
    assert unknown.classification.event_type == EventType.OTHER
    assert unknown.classification.method in {"none", "model"}
    first = events[0]
    assert first.classification.method == "rules"
    assert first.classification.event_type == EventType.REGULATORY_APPROVAL
    assert first.classification.rule_votes
    assert rep.n_events == len(events) and rep.by_method["rules"] >= 20
    assert set(rep.lf_coverage) == {lf.name for lf in LABELING_FUNCTIONS}
    correct = sum(e.classification.event_type == lab for e, (_, lab) in zip(events, HEADLINES, strict=False))
    assert correct >= 21
