"""Evaluation utilities for the event-type classifier.

* stratified K-fold cross-validation with out-of-fold probabilities
* macro-F1, accuracy, per-class precision/recall/F1
* confusion matrix
* calibration: multiclass Brier score, expected calibration error (ECE), and a
  reliability table on the top-label confidence
* agreement with a human gold set: Cohen's kappa
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

import numpy as np
from sklearn.metrics import (
    accuracy_score,
    cohen_kappa_score,
    confusion_matrix,
    f1_score,
    precision_recall_fscore_support,
)
from sklearn.model_selection import StratifiedKFold

from .model import TextClassifier


def brier_multiclass(probs: np.ndarray, y_idx: np.ndarray) -> float:
    """Mean squared distance between the probability vector and the one-hot truth."""
    onehot = np.zeros_like(probs)
    onehot[np.arange(len(y_idx)), y_idx] = 1.0
    return float(np.mean(np.sum((probs - onehot) ** 2, axis=1)))


def reliability_table(confidence: np.ndarray, correct: np.ndarray, n_bins: int = 10) -> list[dict[str, float]]:
    """Equal-width reliability bins on top-label confidence."""
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    rows: list[dict[str, float]] = []
    for lo, hi in pairwise(edges):
        mask = (confidence > lo) & (confidence <= hi) if lo > 0 else (confidence >= lo) & (confidence <= hi)
        if mask.any():
            rows.append({"bin_lo": float(lo), "bin_hi": float(hi), "n": int(mask.sum()),
                         "mean_confidence": float(confidence[mask].mean()),
                         "accuracy": float(correct[mask].mean())})
    return rows


def expected_calibration_error(confidence: np.ndarray, correct: np.ndarray, n_bins: int = 10) -> float:
    table = reliability_table(confidence, correct, n_bins)
    n = len(confidence)
    return float(sum(r["n"] / n * abs(r["accuracy"] - r["mean_confidence"]) for r in table)) if n else float("nan")


@dataclass
class EvalReport:
    n: int
    classes: list[str]
    accuracy: float
    macro_f1: float
    per_class: dict[str, dict[str, float]]
    confusion: list[list[int]]
    brier: float | None = None
    ece: float | None = None
    reliability: list[dict[str, float]] = field(default_factory=list)
    kappa: float | None = None
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def score_predictions(
    y_true: Sequence[str], y_pred: Sequence[str], classes: Sequence[str],
    probs: np.ndarray | None = None,
) -> EvalReport:
    """Metrics for hard predictions (and calibration metrics if ``probs`` is given).

    ``probs`` columns must follow ``classes``.
    """
    labels = list(classes)
    present = [c for c in labels if c in set(y_true) | set(y_pred)]
    prec, rec, f1, sup = precision_recall_fscore_support(
        y_true, y_pred, labels=present, average=None, zero_division=0)
    per_class = {c: {"precision": float(p), "recall": float(r), "f1": float(f), "support": int(s)}
                 for c, p, r, f, s in zip(present, prec, rec, f1, sup, strict=True)}
    truth_classes = [c for c in present if c in set(y_true)]
    report = EvalReport(
        n=len(y_true), classes=present,
        accuracy=float(accuracy_score(y_true, y_pred)),
        macro_f1=float(f1_score(y_true, y_pred, labels=truth_classes, average="macro", zero_division=0)),
        per_class=per_class,
        confusion=confusion_matrix(y_true, y_pred, labels=present).tolist(),
        kappa=float(cohen_kappa_score(y_true, y_pred, labels=present)) if len(set(y_true) | set(y_pred)) > 1 else None,
    )
    if probs is not None and len(y_true):
        y_idx = np.array([labels.index(y) for y in y_true])
        conf = probs.max(axis=1)
        correct = (probs.argmax(axis=1) == y_idx).astype(float)
        report.brier = brier_multiclass(probs, y_idx)
        report.ece = expected_calibration_error(conf, correct)
        report.reliability = reliability_table(conf, correct)
    return report


def cross_validate(
    texts: Sequence[str], labels: Sequence[str], classes: Sequence[str],
    *, n_splits: int = 5, random_state: int = 0, min_class_size: int = 5,
) -> EvalReport | None:
    """Stratified K-fold CV of :class:`TextClassifier`; returns ``None`` if data is too thin.

    Classes with fewer than ``n_splits`` examples cannot be stratified and are
    excluded from the evaluation (listed in ``notes``).
    """
    counts = Counter(labels)
    usable = sorted(c for c, n in counts.items() if n >= max(n_splits, min_class_size))
    if len(usable) < 2:
        return None
    idx = [i for i, y in enumerate(labels) if y in usable]
    X = [texts[i] for i in idx]
    y = np.array([labels[i] for i in idx])
    cls = list(classes)
    oof = np.zeros((len(X), len(cls)))
    skf = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=random_state)
    for train, test in skf.split(X, y):
        clf = TextClassifier(classes=cls, min_class_size=1, random_state=random_state)
        clf.fit([X[i] for i in train], list(y[train]))
        oof[test] = clf.predict_proba([X[i] for i in test])
    y_pred = [cls[i] for i in oof.argmax(axis=1)]
    report = score_predictions(list(y), y_pred, cls, oof)
    dropped = sorted(set(counts) - set(usable))
    if dropped:
        report.notes.append(f"classes excluded from CV (too few examples): {', '.join(dropped)}")
    report.notes.append(f"{n_splits}-fold stratified CV, out-of-fold predictions")
    return report
