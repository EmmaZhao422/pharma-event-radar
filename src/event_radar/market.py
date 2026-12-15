"""Market configuration: drugs, companies, keywords. One YAML file per market."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Listing(BaseModel):
    """One tradable listing of a company."""

    model_config = ConfigDict(extra="forbid")

    ticker: str
    exchange: str
    symbol: str | None = Field(
        default=None, description="Price-provider symbol (Yahoo Finance convention, e.g. 'LLY', 'NOVO-B.CO')"
    )
    currency: str = "USD"
    kind: Literal["primary", "adr", "secondary"] = "primary"
    use_for_event_study: bool = True


class Company(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    ambiguous_aliases: list[str] = Field(
        default_factory=list,
        description="Short/ambiguous forms (e.g. 'Lilly') accepted only with corroborating context",
    )
    listings: list[Listing] = Field(default_factory=list)
    sec_cik: str | None = None
    country: str | None = None
    ir_feeds: list[str] = Field(default_factory=list)
    nasdaq_nordic_name: str | None = Field(
        default=None, description="Issuer name on Nasdaq Nordic, e.g. 'Novo Nordisk A/S'"
    )
    pure_play: bool = Field(
        default=False,
        description="True if (nearly) every filing of the company is relevant to this market; "
        "filings of other companies are kept only when their text mentions the market",
    )
    role: Literal["incumbent", "challenger", "compounder_telehealth", "payer_pbm", "other"] = "other"

    @property
    def event_study_listing(self) -> Listing | None:
        for lst in self.listings:
            if lst.use_for_event_study and lst.symbol:
                return lst
        return None


class Drug(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    inn: str | None = None
    brands: list[str] = Field(default_factory=list)
    code_names: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    ambiguous_aliases: list[str] = Field(default_factory=list)
    sponsor: str = Field(description="Company id")
    partners: list[str] = Field(default_factory=list)
    mechanism: str | None = None
    route: str | None = None
    stage: str | None = Field(default=None, description="approved / filed / phase3 / phase2 / phase1 / discontinued")
    in_faers: bool = Field(default=False, description="Marketed long enough to have FAERS reports")
    faers_names: list[str] = Field(
        default_factory=list, description="Names used to query openFDA FAERS (generic + brands)"
    )

    @property
    def display_name(self) -> str:
        return self.inn or (self.brands[0] if self.brands else self.id)


class SafetyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    watchlist_reactions: list[str] = Field(
        default_factory=list, description="MedDRA preferred terms tracked quarterly"
    )
    top_n_reactions: int = 100
    negative_control_reactions: list[str] = Field(
        default_factory=list,
        description="MedDRA preferred terms with no plausible causal link to the drug class; their RORs "
                    "form the empirical null used to calibrate the watch-list (signals/calibration.py)",
    )
    comparator_drugs: list[str] = Field(
        default_factory=list,
        description="Generic names forming an optional active-comparator background",
    )


class MarketConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    description: str = ""
    keywords: list[str] = Field(default_factory=list, description="Topic terms that mark an item as in-market")
    context_terms: list[str] = Field(
        default_factory=list,
        description="Terms that corroborate an ambiguous alias (disease area, class names)",
    )
    exclusion_terms: list[str] = Field(default_factory=list)
    news_queries: list[str] = Field(default_factory=list)
    pubmed_query: str | None = None
    europepmc_query: str | None = None
    ctgov_query: dict[str, str] = Field(default_factory=dict)
    ctis_query: dict[str, list[str]] = Field(
        default_factory=dict,
        description="EU CTIS search: 'terms' (any of these words; drug names) and optional 'conditions' "
                    "(keep a trial only if its condition or title contains one of these substrings)",
    )
    federal_register_terms: list[str] = Field(default_factory=list)
    benchmark_symbol: str = "SPY"
    sector_symbol: str | None = None
    companies: list[Company]
    drugs: list[Drug]
    safety: SafetyConfig = Field(default_factory=SafetyConfig)
    sources: dict[str, dict[str, object]] = Field(
        default_factory=dict, description="Per-source overrides, e.g. {'gdelt': {'enabled': false}}"
    )

    @model_validator(mode="after")
    def _check_refs(self) -> MarketConfig:
        cids = [c.id for c in self.companies]
        dids = [d.id for d in self.drugs]
        if len(set(cids)) != len(cids):
            raise ValueError("duplicate company ids")
        if len(set(dids)) != len(dids):
            raise ValueError("duplicate drug ids")
        if set(cids) & set(dids):
            raise ValueError("an id is used for both a drug and a company")
        for d in self.drugs:
            for ref in [d.sponsor, *d.partners]:
                if ref not in cids:
                    raise ValueError(f"drug {d.id!r} references unknown company {ref!r}")
        return self

    def company(self, cid: str) -> Company:
        for c in self.companies:
            if c.id == cid:
                return c
        raise KeyError(cid)

    def drug(self, did: str) -> Drug:
        for d in self.drugs:
            if d.id == did:
                return d
        raise KeyError(did)

    def drugs_of(self, cid: str) -> list[Drug]:
        return [d for d in self.drugs if d.sponsor == cid or cid in d.partners]

    def entity_name(self, eid: str) -> str:
        for c in self.companies:
            if c.id == eid:
                return c.name
        for d in self.drugs:
            if d.id == eid:
                return d.display_name
        return eid

    def rivals_of(self, cid: str) -> list[Company]:
        """Other listed companies in the market (used for spillover analysis)."""
        return [c for c in self.companies if c.id != cid and c.event_study_listing is not None]

    def source_enabled(self, source_id: str) -> bool:
        return bool(self.sources.get(source_id, {}).get("enabled", True))


def load_market(path: str | Path) -> MarketConfig:
    """Load and validate a market YAML file."""
    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return MarketConfig.model_validate(data)


def find_market(market_id: str, markets_dir: str | Path = "markets") -> MarketConfig:
    path = Path(markets_dir) / f"{market_id}.yaml"
    if not path.exists():
        raise FileNotFoundError(f"No market config at {path}")
    return load_market(path)
