"""Supervised text model: TF-IDF features + multinomial logistic regression, calibrated."""

from __future__ import annotations

import inspect
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline, make_pipeline


def make_base_pipeline(C: float = 4.0) -> Pipeline:
    """Word 1-2 gram + character 3-5 gram TF-IDF into L2-regularized logistic regression."""
    feats = FeatureUnion([
        ("word", TfidfVectorizer(ngram_range=(1, 2), min_df=1, sublinear_tf=True,
                                 lowercase=True, strip_accents="unicode")),
        ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=2,
                                 sublinear_tf=True, lowercase=True)),
    ])
    # scikit-learn 1.10 renamed the inverse regularization strength C to alpha = 1/C and
    # deprecates C; older releases (>= 1.4 is supported) only know C.
    reg: dict[str, float] = ({"alpha": 1.0 / C} if "alpha" in inspect.signature(LogisticRegression).parameters
                             else {"C": C})
    clf = LogisticRegression(max_iter=2000, class_weight="balanced", **reg)
    return make_pipeline(feats, clf)


@dataclass
class TextClassifier:
    """Calibrated classifier over a fixed class list.

    Classes with fewer than ``min_class_size`` training examples are not learned (the
    model cannot predict them); they are reported in ``skipped_classes``. Calibration
    uses cross-validated sigmoid (Platt) scaling when every learned class has at least
    ``cv`` examples, otherwise the uncalibrated model is used and ``calibrated`` is False.
    """

    classes: list[str]
    min_class_size: int = 5
    cv: int = 3
    C: float = 4.0
    random_state: int = 0
    learned_classes: list[str] = field(default_factory=list)
    skipped_classes: list[str] = field(default_factory=list)
    calibrated: bool = False
    _model: object | None = None

    def fit(self, texts: Sequence[str], labels: Sequence[str],
            sample_weight: Sequence[float] | None = None) -> TextClassifier:
        counts = Counter(labels)
        self.learned_classes = sorted(c for c, n in counts.items() if n >= self.min_class_size)
        self.skipped_classes = sorted(c for c in counts if c not in self.learned_classes)
        keep = [i for i, y in enumerate(labels) if y in self.learned_classes]
        if len(self.learned_classes) < 2:
            self._model = None
            return self
        X = [texts[i] for i in keep]
        y = [labels[i] for i in keep]
        w = None if sample_weight is None else np.asarray([sample_weight[i] for i in keep], dtype=float)
        base = make_base_pipeline(self.C)
        min_n = min(Counter(y).values())
        fit_kw = {} if w is None else {"logisticregression__sample_weight": w}
        if min_n >= self.cv and w is None:
            model = CalibratedClassifierCV(base, method="sigmoid", cv=self.cv)
            model.fit(X, y)
            self.calibrated = True
        else:
            model = base.fit(X, y, **fit_kw)
            self.calibrated = False
        self._model = model
        return self

    @property
    def is_fitted(self) -> bool:
        return self._model is not None

    def predict_proba(self, texts: Sequence[str]) -> np.ndarray:
        """Probabilities over ``self.classes`` (zero for classes that were not learned)."""
        out = np.zeros((len(texts), len(self.classes)))
        if self._model is None or not len(texts):
            return out
        p = self._model.predict_proba(list(texts))  # type: ignore[attr-defined]
        model_classes = list(self._model.classes_)  # type: ignore[attr-defined]
        for j, c in enumerate(model_classes):
            out[:, self.classes.index(c)] = p[:, j]
        return out

    def predict(self, texts: Sequence[str]) -> list[str]:
        p = self.predict_proba(texts)
        return [self.classes[i] for i in p.argmax(axis=1)]
