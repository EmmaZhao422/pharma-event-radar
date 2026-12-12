"""Event-type classification (rules + weak supervision + supervised model) and polarity."""

from .label_model import LabelModel, majority_vote
from .lfs import LABELING_FUNCTIONS, LabelingFunction, apply_lfs
from .model import TextClassifier
from .pipeline import ClassifierReport, EventClassifier, classify_events
from .polarity import assign_polarity

__all__ = [
    "LABELING_FUNCTIONS",
    "ClassifierReport",
    "EventClassifier",
    "LabelModel",
    "LabelingFunction",
    "TextClassifier",
    "apply_lfs",
    "assign_polarity",
    "classify_events",
    "majority_vote",
]
