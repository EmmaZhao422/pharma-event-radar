"""Event-study econometrics: market model, abnormal returns, and test statistics."""

from .core import (
    EventStudyConfig,
    EventResult,
    WindowResult,
    align_event_day,
    prepare_returns,
    run_event,
)
from .crosssection import CrossSection, cross_sectional_tests, summarize
from .design import StudyEvent, flag_overlaps_and_confounds

__all__ = [
    "CrossSection",
    "EventResult",
    "EventStudyConfig",
    "StudyEvent",
    "WindowResult",
    "align_event_day",
    "cross_sectional_tests",
    "flag_overlaps_and_confounds",
    "prepare_returns",
    "run_event",
    "summarize",
]
