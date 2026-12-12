"""Event taxonomy, polarity, and source-authority tiers.

These enums are the controlled vocabulary shared by every pipeline stage and by the
published JSON (see ``docs/data_contract.md``). Changing a value is a breaking change
for the dashboard and for any stored data; add new members instead of renaming.
"""

from __future__ import annotations

from enum import IntEnum, StrEnum


class EventType(StrEnum):
    """What happened. One label per event."""

    REGULATORY_APPROVAL = "regulatory_approval"
    REGULATORY_REJECTION_CRL = "regulatory_rejection_crl"
    LABEL_CHANGE = "label_change"
    SAFETY_COMMUNICATION = "safety_communication"
    RECALL = "recall"
    SHORTAGE_SUPPLY = "shortage_supply"
    TRIAL_READOUT_POSITIVE = "trial_readout_positive"
    TRIAL_READOUT_NEGATIVE = "trial_readout_negative"
    TRIAL_READOUT_MIXED = "trial_readout_mixed"
    TRIAL_STATUS_CHANGE = "trial_status_change"
    DEAL_LICENSING_MNA = "deal_licensing_mna"
    PRICING_ACCESS_POLICY = "pricing_access_policy"
    LITIGATION = "litigation"
    MANUFACTURING_CAPACITY = "manufacturing_capacity"
    FINANCIAL_GUIDANCE = "financial_guidance"
    SCIENTIFIC_PUBLICATION = "scientific_publication"
    OTHER = "other"


EVENT_TYPES: list[str] = [e.value for e in EventType]


class Polarity(IntEnum):
    """Direction of an event for one linked entity (not for the market as a whole)."""

    NEGATIVE = -1
    NEUTRAL = 0
    POSITIVE = 1


class SourceTier(IntEnum):
    """Source authority. Lower number = more authoritative.

    Used for canonical-item selection inside a story cluster and as one component of
    the importance score.
    """

    REGULATOR = 1  # FDA, EMA, Federal Register, ClinicalTrials.gov registry
    COMPANY_FILING = 2  # SEC EDGAR filings
    COMPANY_PR = 3  # company press releases / IR feeds
    JOURNAL = 4  # peer-reviewed literature (PubMed)
    TRADE_PRESS = 5  # named news outlets
    AGGREGATOR = 6  # Google News, GDELT


TIER_LABELS: dict[SourceTier, str] = {
    SourceTier.REGULATOR: "regulator",
    SourceTier.COMPANY_FILING: "company_filing",
    SourceTier.COMPANY_PR: "company_pr",
    SourceTier.JOURNAL: "journal",
    SourceTier.TRADE_PRESS: "trade_press",
    SourceTier.AGGREGATOR: "aggregator",
}

# Default polarity of each event type for the *subject* entity (the drug/company the
# event is about). ``None`` means "cannot be decided from the type alone".
SUBJECT_POLARITY: dict[EventType, Polarity | None] = {
    EventType.REGULATORY_APPROVAL: Polarity.POSITIVE,
    EventType.REGULATORY_REJECTION_CRL: Polarity.NEGATIVE,
    EventType.LABEL_CHANGE: None,
    EventType.SAFETY_COMMUNICATION: Polarity.NEGATIVE,
    EventType.RECALL: Polarity.NEGATIVE,
    EventType.SHORTAGE_SUPPLY: None,
    EventType.TRIAL_READOUT_POSITIVE: Polarity.POSITIVE,
    EventType.TRIAL_READOUT_NEGATIVE: Polarity.NEGATIVE,
    EventType.TRIAL_READOUT_MIXED: Polarity.NEUTRAL,
    EventType.TRIAL_STATUS_CHANGE: None,
    EventType.DEAL_LICENSING_MNA: None,
    EventType.PRICING_ACCESS_POLICY: None,
    EventType.LITIGATION: Polarity.NEGATIVE,
    EventType.MANUFACTURING_CAPACITY: Polarity.POSITIVE,
    EventType.FINANCIAL_GUIDANCE: None,
    EventType.SCIENTIFIC_PUBLICATION: Polarity.NEUTRAL,
    EventType.OTHER: Polarity.NEUTRAL,
}

# How a subject-level outcome transmits to *competitors* in the same market.
#   -1: competitive (good news for the subject is bad news for rivals)
#   +1: class-wide (the event moves the whole class in the same direction)
#    0: no systematic spillover assumed
RIVAL_TRANSMISSION: dict[EventType, int] = {
    EventType.REGULATORY_APPROVAL: -1,
    EventType.REGULATORY_REJECTION_CRL: -1,
    EventType.LABEL_CHANGE: 0,
    EventType.SAFETY_COMMUNICATION: 1,
    EventType.RECALL: 0,
    EventType.SHORTAGE_SUPPLY: -1,
    EventType.TRIAL_READOUT_POSITIVE: -1,
    EventType.TRIAL_READOUT_NEGATIVE: -1,
    EventType.TRIAL_READOUT_MIXED: 0,
    EventType.TRIAL_STATUS_CHANGE: 0,
    EventType.DEAL_LICENSING_MNA: 0,
    EventType.PRICING_ACCESS_POLICY: 1,
    EventType.LITIGATION: 0,
    EventType.MANUFACTURING_CAPACITY: -1,
    EventType.FINANCIAL_GUIDANCE: 0,
    EventType.SCIENTIFIC_PUBLICATION: 0,
    EventType.OTHER: 0,
}
