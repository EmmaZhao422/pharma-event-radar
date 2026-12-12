from __future__ import annotations

from datetime import date

import pytest

from event_radar.dedup import cluster_events
from event_radar.importance import ImportanceConfig, entity_centrality, score_events
from event_radar.schema import Classification
from event_radar.taxonomy import EventType, SourceTier

from .helpers import make_event


def _ev(title, etype, linker, **kw):
    ev = make_event(title, linker=linker, **kw)
    ev.classification = Classification(event_type=etype, confidence=1, method="rules")
    return ev


def test_score_is_weighted_sum_of_components(obesity, linker) -> None:
    ev = _ev("FDA approves Wegovy pill", EventType.REGULATORY_APPROVAL, linker,
             tier=SourceTier.REGULATOR, source_id="fda_press")
    cluster_events([ev])
    score_events([ev], obesity)
    imp = ev.importance
    assert imp is not None
    assert set(imp.components) == {"source_tier", "type_prior", "entity_centrality", "novelty", "corroboration"}
    assert "realized_car" not in imp.weights
    assert sum(imp.weights.values()) == pytest.approx(1.0, abs=1e-3)
    manual = 100 * sum(imp.weights[k] * imp.components[k] for k in imp.weights)
    assert imp.score == pytest.approx(manual, abs=0.05)
    # tier 1.0, type 1.0, centrality 1.0, novelty 1.0, corroboration 0 -> 100 * (1 - .10/.85)
    assert imp.score == pytest.approx(100 * 0.75 / 0.85, abs=0.1)


def test_approval_outranks_publication_and_car_enters(obesity, linker) -> None:
    a = _ev("FDA approves Wegovy pill", EventType.REGULATORY_APPROVAL, linker, tier=SourceTier.REGULATOR)
    p = _ev("Cohort study of semaglutide and sleep", EventType.SCIENTIFIC_PUBLICATION, linker,
            tier=SourceTier.JOURNAL, day=date(2026, 10, 1))
    cluster_events([a, p])
    score_events([a, p], obesity, car_by_event={a.event_id: -0.05})
    assert a.importance.score > p.importance.score
    assert a.importance.components["realized_car"] == pytest.approx(0.5)
    assert "realized_car" not in p.importance.components


def test_novelty_drops_for_repeated_story(obesity, linker) -> None:
    first = _ev("Novo Nordisk cuts Wegovy price for cash patients", EventType.PRICING_ACCESS_POLICY, linker,
                day=date(2026, 10, 1))
    repeat = _ev("Novo Nordisk cuts Wegovy price for cash patients again", EventType.PRICING_ACCESS_POLICY,
                 linker, day=date(2026, 10, 20))
    far = _ev("Novo Nordisk cuts Wegovy price for cash patients once more", EventType.PRICING_ACCESS_POLICY,
              linker, day=date(2026, 12, 25))
    evs = [first, repeat, far]
    cluster_events(evs)
    score_events(evs, obesity)
    assert first.importance.components["novelty"] == 1.0
    assert repeat.importance.components["novelty"] < 0.5
    assert far.importance.components["novelty"] == 1.0  # outside the 30-day window


def test_corroboration_counts_independent_publishers(obesity, linker) -> None:
    evs = [_ev("FDA approves first oral GLP-1 pill for chronic weight management", EventType.REGULATORY_APPROVAL,
               linker, publisher=p) for p in ("Reuters", "CNBC", "STAT", "Bloomberg")]
    cluster_events(evs)
    assert evs[0].cluster_size == 4
    score_events(evs, obesity)
    assert evs[0].importance.components["corroboration"] == pytest.approx(2 / 3, abs=1e-3)  # log2(4)/log2(8)


def test_entity_centrality_ordering(obesity, linker) -> None:
    marketed = make_event("Wegovy update", linker=linker)
    early = make_event("CT-388 update", linker=linker)
    none = make_event("Bakery update", linker=linker)
    assert entity_centrality(marketed, obesity) == 1.0
    assert 0 < entity_centrality(early, obesity) < 1.0
    assert entity_centrality(none, obesity) == 0.0


def test_custom_weights(obesity, linker) -> None:
    ev = _ev("FDA approves Wegovy pill", EventType.REGULATORY_APPROVAL, linker)
    cluster_events([ev])
    score_events([ev], obesity, cfg=ImportanceConfig(weights={"type_prior": 1.0}))
    assert ev.importance.score == 100.0
