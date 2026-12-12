"""Dedup tests on ILLUSTRATIVE headlines (labeled sample written for the tests)."""

from __future__ import annotations

from datetime import date

import numpy as np
import pytest

from event_radar.dedup import (
    DedupConfig,
    MinHasher,
    UnionFind,
    cluster_events,
    jaccard,
    lsh_candidates,
    normalize_title,
    pairs_from_gold_clusters,
    pairwise_scores,
    shingle_set,
    token_set,
)
from event_radar.taxonomy import SourceTier

from .helpers import make_event


def test_normalize_title_strips_publisher_suffix() -> None:
    assert normalize_title("FDA approves Wegovy pill - Reuters") == "fda approves wegovy pill"
    assert normalize_title("Lilly's GLP-1 pill wins approval | STAT") == "lilly s glp-1 pill wins approval"
    assert normalize_title("Head-to-head results") == "head-to-head results"


def test_jaccard_hand_computed() -> None:
    a, b = frozenset({1, 2, 3, 4}), frozenset({3, 4, 5})
    assert jaccard(a, b) == pytest.approx(2 / 5)
    assert jaccard(frozenset(), a) == 0.0


def test_minhash_estimates_jaccard() -> None:
    rng = np.random.default_rng(0)
    base = set(rng.integers(0, 2**32, 300).tolist())
    extra_a = set(rng.integers(0, 2**32, 100).tolist())
    extra_b = set(rng.integers(0, 2**32, 100).tolist())
    a, b = frozenset(base | extra_a), frozenset(base | extra_b)
    mh = MinHasher(num_perm=512, seed=3)
    est = MinHasher.estimate(mh.signature(a), mh.signature(b))
    assert est == pytest.approx(jaccard(a, b), abs=0.06)
    assert MinHasher.estimate(mh.signature(a), mh.signature(a)) == 1.0


def test_lsh_finds_similar_and_skips_dissimilar() -> None:
    mh = MinHasher(128, seed=1)
    s1 = shingle_set("fda approves lilly obesity pill orforglipron for weight management")
    s2 = shingle_set("fda approves lilly obesity pill orforglipron for chronic weight management")
    s3 = shingle_set("court dismisses patent lawsuit over insulin pen device")
    cands = lsh_candidates([mh.signature(s) for s in (s1, s2, s3)], bands=64)
    assert (0, 1) in cands
    assert (0, 2) not in cands and (1, 2) not in cands


def test_union_find() -> None:
    uf = UnionFind(5)
    uf.union(0, 1)
    uf.union(3, 4)
    uf.union(1, 4)
    assert len({uf.find(i) for i in (0, 1, 3, 4)}) == 1
    assert uf.find(2) != uf.find(0)


STORIES: list[tuple[str, str, str, SourceTier, int, str]] = [
    # (gold story, title, publisher, tier, day offset, source id)
    ("approval", "FDA Approves First Oral GLP-1 Pill for Chronic Weight Management", "FDA", SourceTier.REGULATOR, 0, "fda_press"),
    ("approval", "FDA approves first oral GLP-1 pill for chronic weight management - Reuters", "Reuters", SourceTier.AGGREGATOR, 0, "google_news"),
    ("approval", "FDA approves first oral GLP-1 pill for weight management, Lilly says - CNBC", "CNBC", SourceTier.AGGREGATOR, 1, "google_news"),
    ("approval", "Lilly's orforglipron: FDA approves first oral GLP-1 pill for chronic weight management - STAT", "STAT", SourceTier.AGGREGATOR, 0, "google_news"),
    ("price", "Novo Nordisk cuts Wegovy price to $349 a month for cash-pay patients - Reuters", "Reuters", SourceTier.AGGREGATOR, 0, "google_news"),
    ("price", "Novo Nordisk cuts Wegovy price to $349 a month for cash-pay patients - MarketWatch", "MarketWatch", SourceTier.AGGREGATOR, 0, "google_news"),
    ("suit", "Lilly sues compounding pharmacy over tirzepatide copies - Bloomberg", "Bloomberg", SourceTier.AGGREGATOR, 0, "google_news"),
    ("old_approval", "FDA approves first oral GLP-1 pill for chronic weight management - Reuters", "Reuters", SourceTier.AGGREGATOR, 40, "google_news"),
    ("amgen", "Amgen starts phase 3 trial of MariTide in obesity - Fierce Biotech", "Fierce Biotech", SourceTier.AGGREGATOR, 0, "google_news"),
]


@pytest.fixture()
def story_events(linker):
    evs = []
    for _gold, title, pub, tier, off, src in STORIES:
        body = "Eli Lilly orforglipron" if "GLP-1 pill" in title else ""
        evs.append(make_event(title, body, linker=linker, publisher=pub, tier=tier, source_id=src,
                              day=date(2026, 10, 1 + off) if off < 30 else date(2026, 11, 10)))
    return evs


def test_cluster_events_groups_same_story(story_events) -> None:
    clusters = cluster_events(story_events)
    gold = {e.event_id: g for e, (g, *_rest) in zip(story_events, STORIES, strict=True)}
    pred = {e.event_id: e.cluster_id for e in story_events}
    scores = pairwise_scores(pred, pairs_from_gold_clusters(gold))
    assert scores.precision == 1.0
    assert scores.recall == 1.0
    assert scores.n_pairs == 36
    assert len(clusters) == 5


def test_canonical_is_most_authoritative_then_earliest(story_events) -> None:
    cluster_events(story_events)
    approval = [e for e in story_events if e.cluster_size == 4]
    canon = [e for e in approval if e.is_canonical]
    assert len(canon) == 1 and canon[0].source_id == "fda_press"
    price = [e for e in story_events if "Wegovy price" in e.title]
    assert sum(e.is_canonical for e in price) == 1


def test_time_window_separates_identical_titles(story_events) -> None:
    cluster_events(story_events)
    first, late = story_events[1], story_events[7]
    assert normalize_title(first.title) == normalize_title(late.title)
    assert first.cluster_id != late.cluster_id


def test_entity_overlap_required(linker) -> None:
    a = make_event("Phase 3 obesity trial meets primary endpoint", "Wegovy", linker=linker, publisher="A")
    b = make_event("Phase 3 obesity trial meets primary endpoint", "Zepbound", linker=linker, publisher="B")
    cluster_events([a, b])
    assert a.cluster_id != b.cluster_id
    cluster_events([a, b], DedupConfig(require_entity_overlap=False))
    assert a.cluster_id == b.cluster_id


def test_registry_records_never_merge_with_each_other(linker) -> None:
    a = make_event("Semaglutide injection recall", linker=linker, source_id="openfda_enforcement",
                   tier=SourceTier.REGULATOR, url="https://example.test/r1")
    b = make_event("Semaglutide injection recall", linker=linker, source_id="openfda_enforcement",
                   tier=SourceTier.REGULATOR, url="https://example.test/r2", publisher="x")
    cluster_events([a, b])
    assert a.cluster_id != b.cluster_id


def test_same_url_always_merges(linker) -> None:
    a = make_event("Totally different words here", linker=linker, url="https://example.test/same")
    b = make_event("Nothing in common at all", linker=linker, url="https://example.test/same", publisher="p")
    cluster_events([a, b])
    assert a.cluster_id == b.cluster_id


def test_pairwise_scores_hand_computed() -> None:
    pred = {"a": "1", "b": "1", "c": "2", "d": "2"}
    pairs = [("a", "b", True), ("c", "d", False), ("a", "c", True), ("b", "d", False), ("a", "zz", True)]
    s = pairwise_scores(pred, pairs)
    assert (s.tp, s.fp, s.fn, s.tn) == (1, 1, 1, 1)
    assert s.precision == 0.5 and s.recall == 0.5 and s.f1 == 0.5


def test_empty_and_token_helpers() -> None:
    assert cluster_events([]) == []
    assert token_set("The FDA and the EMA") == token_set("fda ema")


def test_registry_record_links_to_announcement_of_same_action(linker) -> None:
    """ILLUSTRATIVE titles: a registry row and a press release share no wording."""
    from event_radar.schema import Classification
    from event_radar.taxonomy import EventType

    def ev(title, source, etype, day, **extra):
        e = make_event(title, linker=linker, source_id=source, day=day,
                       tier=SourceTier.REGULATOR if source.startswith("openfda") else SourceTier.COMPANY_PR)
        e.classification = Classification(event_type=etype, confidence=1, method="rules")
        e.extra = extra
        return e

    reg = ev("FDA approves efficacy supplement S-24 for Wegovy (semaglutide), NDA215256", "openfda_drugsfda",
             EventType.REGULATORY_APPROVAL, date(2025, 8, 15), application_number="NDA215256")
    pr = ev("Novo Nordisk A/S: Wegovy approved in the US for the treatment of MASH", "nasdaq_nordic",
            EventType.REGULATORY_APPROVAL, date(2025, 8, 15))
    late = ev("Wegovy approved in Japan", "nasdaq_nordic", EventType.REGULATORY_APPROVAL, date(2025, 8, 25))
    other_type = ev("Wegovy shortage resolved", "nasdaq_nordic", EventType.SHORTAGE_SUPPLY, date(2025, 8, 15))
    generic = ev("FDA approves generic semaglutide (ANDA220314, APOTEX)", "openfda_drugsfda",
                 EventType.REGULATORY_APPROVAL, date(2025, 8, 15), application_number="ANDA220314", generic_entry=True)
    label_a = ev("Victoza prescribing information updated (SPL version 31)", "openfda_label",
                 EventType.LABEL_CHANGE, date(2025, 10, 14), application_numbers=["NDA022341"])
    label_b = ev("FDA approves labeling supplement S-22 for Saxenda (liraglutide), NDA206321", "openfda_drugsfda",
                 EventType.LABEL_CHANGE, date(2025, 10, 14), application_number="NDA206321")
    label_c = ev("FDA approves labeling supplement S-46 for Victoza (liraglutide), NDA022341", "openfda_drugsfda",
                 EventType.LABEL_CHANGE, date(2025, 10, 14), application_number="NDA022341")
    evs = [reg, pr, late, other_type, generic, label_a, label_b, label_c]
    cluster_events(evs)
    assert reg.cluster_id == pr.cluster_id and sum(e.is_canonical for e in (reg, pr)) == 1 and reg.is_canonical
    assert late.cluster_id != reg.cluster_id          # ten days apart
    assert other_type.cluster_id != reg.cluster_id    # different event type
    assert generic.cluster_id != pr.cluster_id        # a generic's approval is not the brand's news
    assert label_a.cluster_id == label_c.cluster_id   # same application number
    assert label_b.cluster_id != label_a.cluster_id   # different product, same day
