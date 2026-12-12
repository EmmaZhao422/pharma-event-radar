"""Pharmacovigilance signal detection from spontaneous-report counts (FAERS)."""

from .disproportionality import (
    Contingency,
    Estimate,
    GammaPoissonPrior,
    analyze_pairs,
    benjamini_hochberg,
    chi_square,
    ebgm,
    fit_gamma_poisson,
    information_component,
    prr,
    ror,
)
from .timeslice import ChangePoint, binomial_changepoint, classify_trend, sliced_ic, to_quarter

__all__ = [
    "ChangePoint",
    "Contingency",
    "Estimate",
    "GammaPoissonPrior",
    "analyze_pairs",
    "benjamini_hochberg",
    "binomial_changepoint",
    "chi_square",
    "classify_trend",
    "ebgm",
    "fit_gamma_poisson",
    "information_component",
    "prr",
    "ror",
    "sliced_ic",
    "to_quarter",
]
