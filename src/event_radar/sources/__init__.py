"""Source adapters and their registry."""

from __future__ import annotations

from ..market import MarketConfig
from .base import FetchContext, NormalizeContext, SourceAdapter, SourceSkipped
from .ctgov import ClinicalTrials
from .ctis import Ctis
from .edgar import SecFullTextSearch, SecSubmissions
from .federal_register import FederalRegister
from .literature import EuropePmc, PubMed
from .news import Gdelt, GoogleNews
from .nordic import NasdaqNordic
from .openfda import DrugLabel, DrugsFda, Enforcement, FaersCounts, Shortages
from .prices import Prices
from .rss import (
    BioPharmaDive,
    CompanyIrFeeds,
    DrugsComApprovals,
    EmaNews,
    FdaMedWatch,
    FdaPress,
    FdaRecalls,
    PrNewswirePharma,
    StatNews,
)

ALL_SOURCES: list[type[SourceAdapter]] = [
    DrugsFda, DrugLabel, Enforcement, Shortages, FaersCounts,
    FdaPress, FdaMedWatch, FdaRecalls, EmaNews, FederalRegister, Ctis, ClinicalTrials,
    SecSubmissions, SecFullTextSearch, NasdaqNordic, CompanyIrFeeds, PrNewswirePharma,
    EuropePmc, PubMed, StatNews, BioPharmaDive, DrugsComApprovals, GoogleNews, Gdelt, Prices,
]


def source_by_id(source_id: str) -> SourceAdapter:
    for cls in ALL_SOURCES:
        if cls.id == source_id:
            return cls()
    raise KeyError(source_id)


def enabled_sources(market: MarketConfig) -> list[SourceAdapter]:
    """Adapters to run for a market: defaults, overridden by ``market.sources[id].enabled``."""
    out: list[SourceAdapter] = []
    for cls in ALL_SOURCES:
        override = market.sources.get(cls.id, {}).get("enabled")
        enabled = cls.enabled_by_default if override is None else bool(override)
        if enabled:
            out.append(cls())
    return out


__all__ = [
    "ALL_SOURCES", "FetchContext", "NormalizeContext", "SourceAdapter", "SourceSkipped",
    "enabled_sources", "source_by_id",
]
