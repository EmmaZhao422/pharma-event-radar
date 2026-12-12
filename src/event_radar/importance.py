"""Importance score: a documented, decomposable 0-100 number per event.

    score = 100 * sum_i w_i * c_i / sum_i w_i          (over available components i)

Each component ``c_i`` is in [0, 1]:

==================  ===========================================================
``source_tier``     authority of the best source in the story cluster
``type_prior``      prior materiality of the event type (approval > publication),
                    scaled by an optional adapter hint ``extra["materiality"]`` in
                    [0, 1] (e.g. a generic's ANDA approval, a compounder's recall)
``entity_centrality`` how central the linked entities are to the market
                    (marketed incumbents and late-stage assets score highest)
``novelty``         1 - max TF-IDF cosine similarity to any *earlier* story in the
                    previous ``novelty_days`` days
``corroboration``   number of independent publishers in the cluster (log-scaled)
``realized_car``    |CAR[-1,+1]| of the subject company, capped at ``car_cap``;
                    omitted (and the weights renormalized) when no event-study
                    result exists yet
==================  ===========================================================

The weights are a judgment call, not an estimate; they live in one place
(:class:`ImportanceConfig`) and every event carries its full breakdown.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import timedelta

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from .dedup import normalize_title
from .market import MarketConfig
from .schema import Event, ImportanceBreakdown
from .taxonomy import EventType, SourceTier

TIER_SCORE: dict[SourceTier, float] = {
    SourceTier.REGULATOR: 1.0,
    SourceTier.COMPANY_FILING: 0.85,
    SourceTier.COMPANY_PR: 0.7,
    SourceTier.JOURNAL: 0.55,
    SourceTier.TRADE_PRESS: 0.45,
    SourceTier.AGGREGATOR: 0.3,
}

TYPE_PRIOR: dict[EventType, float] = {
    EventType.REGULATORY_APPROVAL: 1.0,
    EventType.REGULATORY_REJECTION_CRL: 1.0,
    EventType.TRIAL_READOUT_POSITIVE: 0.9,
    EventType.TRIAL_READOUT_NEGATIVE: 0.9,
    EventType.TRIAL_READOUT_MIXED: 0.8,
    EventType.SAFETY_COMMUNICATION: 0.8,
    EventType.DEAL_LICENSING_MNA: 0.8,
    EventType.PRICING_ACCESS_POLICY: 0.7,
    EventType.FINANCIAL_GUIDANCE: 0.6,
    EventType.SHORTAGE_SUPPLY: 0.6,
    EventType.LABEL_CHANGE: 0.55,
    EventType.RECALL: 0.5,
    EventType.LITIGATION: 0.5,
    EventType.MANUFACTURING_CAPACITY: 0.5,
    EventType.TRIAL_STATUS_CHANGE: 0.35,
    EventType.SCIENTIFIC_PUBLICATION: 0.3,
    EventType.OTHER: 0.1,
}

STAGE_SCORE: dict[str, float] = {
    "approved": 1.0, "filed": 0.9, "phase3": 0.8, "phase2": 0.55, "phase1": 0.35, "discontinued": 0.2,
}
ROLE_SCORE: dict[str, float] = {
    "incumbent": 1.0, "challenger": 0.7, "compounder_telehealth": 0.5, "payer_pbm": 0.5, "other": 0.4,
}


@dataclass(frozen=True)
class ImportanceConfig:
    weights: dict[str, float] = field(default_factory=lambda: {
        "source_tier": 0.15,
        "type_prior": 0.30,
        "entity_centrality": 0.15,
        "novelty": 0.15,
        "corroboration": 0.10,
        "realized_car": 0.15,
    })
    novelty_days: int = 30
    corroboration_cap: int = 8
    car_cap: float = 0.10


def entity_centrality(ev: Event, market: MarketConfig) -> float:
    """Max centrality over linked entities; text-linked entities count fully, inferred ones at 80%."""
    best = 0.0
    drugs = {d.id: d for d in market.drugs}
    companies = {c.id: c for c in market.companies}
    for m in ev.entities:
        if m.entity_id in drugs:
            base = STAGE_SCORE.get(drugs[m.entity_id].stage or "", 0.4)
        elif m.entity_id in companies:
            base = ROLE_SCORE.get(companies[m.entity_id].role, 0.4)
        else:
            continue
        if m.via == "inferred_sponsor":
            base *= 0.8
        best = max(best, base)
    return best


def _novelty(canon: list[Event], days: int) -> dict[str, float]:
    """1 - max cosine similarity to earlier canonical events within ``days``."""
    if not canon:
        return {}
    order = sorted(range(len(canon)), key=lambda i: (canon[i].event_date, canon[i].event_id))
    evs = [canon[i] for i in order]
    texts = [f"{normalize_title(e.title)} {e.summary[:200]}" for e in evs]
    try:
        X = TfidfVectorizer(sublinear_tf=True, stop_words="english").fit_transform(texts)
    except ValueError:  # empty vocabulary
        return {e.event_id: 1.0 for e in evs}
    out: dict[str, float] = {}
    start = 0
    for i, e in enumerate(evs):
        lo = e.event_date - timedelta(days=days)
        while evs[start].event_date < lo:
            start += 1
        if start == i:
            out[e.event_id] = 1.0
            continue
        sims = (X[start:i] @ X[i].T).toarray().ravel()
        out[e.event_id] = float(1.0 - min(1.0, sims.max(initial=0.0)))
    return out


def score_events(
    events: list[Event],
    market: MarketConfig,
    *,
    car_by_event: dict[str, float] | None = None,
    cfg: ImportanceConfig | None = None,
) -> None:
    """Attach an :class:`ImportanceBreakdown` to every event (in place).

    Cluster-level components (best tier, corroboration, novelty, CAR) are computed on
    the story and shared by all of its members.
    """
    cfg = cfg or ImportanceConfig()
    car_by_event = car_by_event or {}
    clusters: dict[str, list[Event]] = {}
    for ev in events:
        clusters.setdefault(ev.cluster_id or ev.event_id, []).append(ev)
    canon = [next((e for e in members if e.is_canonical), members[0]) for members in clusters.values()]
    novelty = _novelty(canon, cfg.novelty_days)

    for members, lead in zip(clusters.values(), canon, strict=True):
        best_tier = min(e.source_tier for e in members)
        publishers = {(e.publisher or e.source_id).casefold() for e in members}
        corr = min(1.0, math.log2(len(publishers)) / math.log2(cfg.corroboration_cap)) if len(publishers) > 1 else 0.0
        cars = [abs(car_by_event[e.event_id]) for e in members if e.event_id in car_by_event]
        shared: dict[str, float] = {
            "source_tier": TIER_SCORE[SourceTier(best_tier)],
            "novelty": novelty.get(lead.event_id, 1.0),
            "corroboration": corr,
        }
        if cars:
            shared["realized_car"] = min(1.0, max(cars) / cfg.car_cap)
        for ev in members:
            comps = dict(shared)
            materiality = float(ev.extra.get("materiality", 1.0))  # adapter hint in [0, 1]
            comps["type_prior"] = TYPE_PRIOR[ev.classification.event_type] * min(1.0, max(0.0, materiality))
            comps["entity_centrality"] = entity_centrality(ev, market)
            w = {k: v for k, v in cfg.weights.items() if k in comps}
            total = sum(w.values())
            score = 100.0 * sum(w[k] * comps[k] for k in w) / total if total > 0 else 0.0
            ev.importance = ImportanceBreakdown(
                score=round(float(np.clip(score, 0, 100)), 2),
                components={k: round(v, 4) for k, v in comps.items()},
                weights={k: round(v / total, 4) for k, v in w.items()},
            )
