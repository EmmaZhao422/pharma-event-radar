"""Classification stage: structured hints -> rules (LFs + label model) -> text model.

Decision order for each event (first that applies wins):

1. ``structured``: the source's own structure determines the type (an openFDA
   enforcement record *is* a recall). Confidence 0.97.
2. ``rules``: at least one labeling function fired and the label-model posterior of
   the top class is >= ``rule_threshold``.
3. ``model``: the calibrated text model's top probability is >= ``model_threshold``.
4. otherwise ``other`` with method ``none``.

The text model is re-trained on every run from the weak labels of the current corpus
(structured + confident rule labels). This takes seconds and keeps the pipeline free
of opaque binary artifacts.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..market import MarketConfig
from ..schema import Classification, Event
from ..taxonomy import EVENT_TYPES, EventType
from .evaluate import cross_validate
from .label_model import LabelModel
from .lfs import ABSTAIN, LABELING_FUNCTIONS, apply_lfs
from .model import TextClassifier
from .polarity import assign_polarity

STRUCTURED_CONFIDENCE = 0.97


@dataclass
class ClassifierReport:
    n_events: int = 0
    by_method: dict[str, int] = field(default_factory=dict)
    by_type: dict[str, int] = field(default_factory=dict)
    lf_coverage: dict[str, float] = field(default_factory=dict)
    lf_accuracy_est: dict[str, float] = field(default_factory=dict)
    n_train: int = 0
    model_fitted: bool = False
    model_calibrated: bool = False
    model_skipped_classes: list[str] = field(default_factory=list)
    cv: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def classify_events(
    events: list[Event],
    market: MarketConfig,
    *,
    rule_threshold: float = 0.6,
    model_threshold: float = 0.5,
    train_threshold: float = 0.7,
    run_cv: bool = True,
) -> ClassifierReport:
    """Set ``classification`` and ``polarity`` on every event in place."""
    report = ClassifierReport(n_events=len(events))
    if not events:
        return report
    K = len(EVENT_TYPES)
    L = apply_lfs(events)
    lm = LabelModel(n_classes=K).fit(L)
    post = lm.predict_proba(L)
    for j, lf in enumerate(LABELING_FUNCTIONS):
        report.lf_coverage[lf.name] = float((L[:, j] != ABSTAIN).mean())
        report.lf_accuracy_est[lf.name] = float(lm.accuracies[j])

    # ---- weak training set
    texts = [ev.text for ev in events]
    train_x: list[str] = []
    train_y: list[str] = []
    seen_text: set[str] = set()
    for i, ev in enumerate(events):
        label: str | None = None
        if ev.structured_type is not None:
            label = ev.structured_type.value
        elif post[i].max() >= train_threshold:
            label = EVENT_TYPES[int(post[i].argmax())]
        key = ev.title.casefold()
        if label is not None and key not in seen_text:  # syndicated copies must not leak across folds
            seen_text.add(key)
            train_x.append(texts[i])
            train_y.append(label)
    report.n_train = len(train_x)
    clf = TextClassifier(classes=list(EVENT_TYPES)).fit(train_x, train_y)
    report.model_fitted, report.model_calibrated = clf.is_fitted, clf.calibrated
    report.model_skipped_classes = clf.skipped_classes
    probs = clf.predict_proba(texts) if clf.is_fitted else np.zeros((len(events), K))
    if run_cv and clf.is_fitted:
        cv = cross_validate(train_x, train_y, EVENT_TYPES)
        if cv is not None:
            cv.notes.append("labels are WEAK labels (rules/structured), so this measures how well the "
                            "model reproduces the rules on held-out text, not accuracy against human truth")
            report.cv = cv.to_dict()

    # ---- decisions
    for i, ev in enumerate(events):
        votes = {LABELING_FUNCTIONS[j].name: EVENT_TYPES[L[i, j]] for j in range(L.shape[1]) if L[i, j] != ABSTAIN}
        mp = {EVENT_TYPES[k]: round(float(probs[i, k]), 4) for k in np.argsort(-probs[i])[:3] if probs[i, k] > 0}
        if ev.structured_type is not None:
            c = Classification(event_type=ev.structured_type, confidence=STRUCTURED_CONFIDENCE,
                               method="structured", rule_votes=votes, model_probs=mp)
        elif votes and post[i].max() >= rule_threshold:
            c = Classification(event_type=EventType(EVENT_TYPES[int(post[i].argmax())]),
                               confidence=round(float(post[i].max()), 4), method="rules",
                               rule_votes=votes, model_probs=mp)
        elif probs[i].max() >= model_threshold:
            c = Classification(event_type=EventType(EVENT_TYPES[int(probs[i].argmax())]),
                               confidence=round(float(probs[i].max()), 4), method="model",
                               rule_votes=votes, model_probs=mp)
        else:
            c = Classification(event_type=EventType.OTHER, confidence=round(float(1 - probs[i].max()), 4)
                               if clf.is_fitted else 0.0, method="none", rule_votes=votes, model_probs=mp)
        ev.classification = c
        ev.polarity = assign_polarity(ev, market)
    report.by_method = dict(Counter(ev.classification.method for ev in events))
    report.by_type = dict(Counter(ev.classification.event_type.value for ev in events))
    return report
