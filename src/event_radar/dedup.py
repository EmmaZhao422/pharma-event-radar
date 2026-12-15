"""Near-duplicate detection and story clustering.

Pipeline:

1. Normalize each event's title (+ lead of the summary); drop the trailing
   ``" - Publisher"`` that aggregators append.
2. Build two sets per event: title tokens (stop-words removed) and word 2-shingles of
   title + lead.
3. MinHash both sets and use LSH banding to propose candidate pairs in roughly linear
   time (no all-pairs comparison).
4. Verify each candidate exactly: same story iff
      * published within ``window_days`` of each other, and
      * their linked entities do not conflict (two events that both name entities
        must share one; if only one side names any, thresholds are raised by
        ``one_sided_entity_bump``), and
      * shingle Jaccard >= ``shingle_threshold`` **or** title-token Jaccard >= ``title_threshold``.
   Records from the same *registry* source (two different recalls, two different
   trials) are never merged with each other directly.
5. Registry records are linked *structurally* to reports of the same regulatory action
   (same type, shared drug, dates within a day; see :func:`registry_links`).
6. Union-find over all links gives clusters; the canonical member is the one with
   the most authoritative source tier, ties broken by earliest publication.
"""

from __future__ import annotations

import re
import zlib
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

import numpy as np

from .schema import Event

_STOP = frozenset(
    ["a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "with", "by", "at", "from", "as", "is", "are", "was", "were", "be", "been", "its", "it", "this", "that", "says", "say", "said", "after", "over", "new", "amid", "into", "will", "has", "have", "had", "than", "but", "not", "about", "up", "out"]
)
_TOKEN = re.compile(r"[a-z0-9]+(?:[.\-][a-z0-9]+)*")
_PUBLISHER_SUFFIX = re.compile(r"\s+[-|–—]\s+[^-|–—]{2,40}$")
_MERSENNE = (1 << 61) - 1

REGISTRY_SOURCES: frozenset[str] = frozenset({
    "openfda_enforcement", "openfda_shortages", "openfda_drugsfda", "openfda_label",
    "ctgov", "ctis", "sec_edgar", "sec_fts", "pubmed", "federal_register",
})


def normalize_title(title: str) -> str:
    """Lower-case title without an aggregator's trailing publisher name."""
    t = _PUBLISHER_SUFFIX.sub("", title.strip())
    return " ".join(_TOKEN.findall(t.lower()))


def tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


def _h(s: str) -> int:
    return zlib.crc32(s.encode("utf-8"))


def token_set(title: str) -> frozenset[int]:
    return frozenset(_h(t) for t in tokens(normalize_title(title)))


def shingle_set(text: str, k: int = 2) -> frozenset[int]:
    toks = tokens(text)
    if len(toks) < k:
        return frozenset(_h(" ".join(toks)) for _ in [0] if toks)
    return frozenset(_h(" ".join(toks[i : i + k])) for i in range(len(toks) - k + 1))


def jaccard(a: frozenset[int], b: frozenset[int]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    return inter / (len(a) + len(b) - inter)


class MinHasher:
    """MinHash signatures via universal hashing ``(a*x + b) mod (2^61 - 1)``."""

    def __init__(self, num_perm: int = 128, seed: int = 1) -> None:
        rng = np.random.default_rng(seed)
        self.num_perm = num_perm
        self._a = rng.integers(1, _MERSENNE, size=num_perm, dtype=np.uint64)
        self._b = rng.integers(0, _MERSENNE, size=num_perm, dtype=np.uint64)

    def signature(self, items: Iterable[int]) -> np.ndarray:
        xs = np.fromiter(items, dtype=np.uint64)
        if xs.size == 0:
            return np.full(self.num_perm, np.iinfo(np.uint64).max, dtype=np.uint64)
        # inputs are 32-bit and a, b < 2^61, so use Python ints to avoid uint64 overflow
        a = self._a.astype(object)[:, None]
        b = self._b.astype(object)[:, None]
        vals = (a * xs.astype(object)[None, :] + b) % _MERSENNE
        return np.array(vals.min(axis=1), dtype=np.uint64)

    @staticmethod
    def estimate(sig_a: np.ndarray, sig_b: np.ndarray) -> float:
        return float(np.mean(sig_a == sig_b))


def lsh_candidates(signatures: Sequence[np.ndarray], bands: int) -> set[tuple[int, int]]:
    """Index pairs that agree on at least one band of their signatures."""
    if not signatures:
        return set()
    rows = len(signatures[0]) // bands
    pairs: set[tuple[int, int]] = set()
    for b in range(bands):
        buckets: dict[bytes, list[int]] = defaultdict(list)
        for i, sig in enumerate(signatures):
            buckets[sig[b * rows : (b + 1) * rows].tobytes()].append(i)
        for members in buckets.values():
            if 1 < len(members) <= 500:  # skip degenerate buckets (e.g. empty sets)
                for x in range(len(members)):
                    for y in range(x + 1, len(members)):
                        pairs.add((members[x], members[y]))
    return pairs


class UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))
        self.rank = [0] * n

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        if self.rank[ra] < self.rank[rb]:
            ra, rb = rb, ra
        self.parent[rb] = ra
        if self.rank[ra] == self.rank[rb]:
            self.rank[ra] += 1


@dataclass(frozen=True)
class DedupConfig:
    window_days: int = 3
    shingle_threshold: float = 0.5
    title_threshold: float = 0.7
    lead_chars: int = 200
    num_perm: int = 128
    bands: int = 64  # 2 rows per band: candidate probability ~ 1-(1-s^2)^64, > 0.99 at s = 0.3
    require_entity_overlap: bool = True
    one_sided_entity_bump: float = 0.1
    registry_link_days: int = 1
    registry_link_types: frozenset[str] = frozenset({
        "regulatory_approval", "regulatory_rejection_crl", "label_change", "shortage_supply",
    })
    seed: int = 1


@dataclass
class Cluster:
    cluster_id: str
    canonical_id: str
    member_ids: list[str] = field(default_factory=list)


def _when(ev: Event) -> datetime:
    if ev.published_at is not None:
        return ev.published_at
    return datetime(ev.event_date.year, ev.event_date.month, ev.event_date.day, tzinfo=UTC)


def same_story(a: Event, b: Event, sets_a: tuple[frozenset[int], frozenset[int]],
               sets_b: tuple[frozenset[int], frozenset[int]], cfg: DedupConfig) -> bool:
    """Exact verification of a candidate pair."""
    if a.url == b.url:
        return True
    if a.source_id == b.source_id and a.source_id in REGISTRY_SOURCES:
        return False
    if abs((a.event_date - b.event_date).days) > cfg.window_days:
        return False
    strict = False
    if cfg.require_entity_overlap:
        ea, eb = a.entity_ids, b.entity_ids
        if ea and eb and not (ea & eb):
            return False
        strict = bool(ea) != bool(eb)  # only one side names an entity: demand a closer match
    bump = cfg.one_sided_entity_bump if strict else 0.0
    return (jaccard(sets_a[1], sets_b[1]) >= cfg.shingle_threshold + bump
            or jaccard(sets_a[0], sets_b[0]) >= cfg.title_threshold + bump)


def _application_numbers(ev: Event) -> set[str]:
    raw = ev.extra.get("application_numbers") or ev.extra.get("application_number") or []
    return {raw} if isinstance(raw, str) else set(raw)


def registry_links(events: list[Event], cfg: DedupConfig) -> list[tuple[int, int]]:
    """Link a registry record to reports of the same regulatory action.

    A Drugs@FDA row ("FDA approves efficacy supplement S-24 for Wegovy ...") and the
    sponsor's announcement of that approval share no wording, so text similarity
    cannot join them. They are joined structurally instead: different sources, at
    least one of them a registry, same event type (from ``registry_link_types``), a
    shared *drug* entity and event dates at most ``registry_link_days`` apart. When
    both sides carry FDA application numbers these must overlap (keeps a Victoza label
    change apart from a Saxenda one on the same day).
    """
    groups: dict[tuple[str, str], list[int]] = defaultdict(list)
    for i, ev in enumerate(events):
        etype = ev.classification.event_type.value
        if etype in cfg.registry_link_types:
            for drug in ev.drug_ids:
                groups[(etype, drug)].append(i)
    links: set[tuple[int, int]] = set()
    for members in groups.values():
        for x, i in enumerate(members):
            for j in members[x + 1 :]:
                a, b = events[i], events[j]
                if a.source_id == b.source_id or not ({a.source_id, b.source_id} & REGISTRY_SOURCES):
                    continue
                if abs((a.event_date - b.event_date).days) > cfg.registry_link_days:
                    continue
                if bool(a.extra.get("generic_entry")) != bool(b.extra.get("generic_entry")):
                    continue
                na, nb = _application_numbers(a), _application_numbers(b)
                if na and nb and not (na & nb):
                    continue
                links.add((i, j))
    return sorted(links)


def cluster_events(events: list[Event], cfg: DedupConfig | None = None) -> list[Cluster]:
    """Cluster events into stories; sets ``cluster_id``/``is_canonical``/``cluster_size`` in place."""
    cfg = cfg or DedupConfig()
    n = len(events)
    if n == 0:
        return []
    sets = [
        (token_set(ev.title), shingle_set(f"{normalize_title(ev.title)} {ev.summary[: cfg.lead_chars]}"))
        for ev in events
    ]
    hasher = MinHasher(cfg.num_perm, cfg.seed)
    cands = lsh_candidates([hasher.signature(s[0]) for s in sets], cfg.bands)
    cands |= lsh_candidates([hasher.signature(s[1]) for s in sets], cfg.bands)
    by_url: dict[str, list[int]] = defaultdict(list)
    for i, ev in enumerate(events):
        by_url[ev.url].append(i)
    for idxs in by_url.values():
        cands.update((idxs[0], j) for j in idxs[1:])

    uf = UnionFind(n)
    for i, j in cands:
        if same_story(events[i], events[j], sets[i], sets[j], cfg):
            uf.union(i, j)
    for i, j in registry_links(events, cfg):
        uf.union(i, j)

    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(n):
        groups[uf.find(i)].append(i)
    clusters: list[Cluster] = []
    for members in groups.values():
        canon = min(members, key=lambda i: (int(events[i].source_tier), _when(events[i]), events[i].event_id))
        cid = f"c_{events[canon].event_id}"
        for i in members:
            events[i].cluster_id = cid
            events[i].is_canonical = i == canon
            events[i].cluster_size = len(members)
        clusters.append(Cluster(cid, events[canon].event_id, sorted(events[i].event_id for i in members)))
    return sorted(clusters, key=lambda c: c.cluster_id)


# --------------------------------------------------------------------------- evaluation


@dataclass(frozen=True)
class PairwiseScores:
    precision: float
    recall: float
    f1: float
    tp: int
    fp: int
    fn: int
    tn: int
    n_pairs: int


def pairwise_scores(
    predicted: dict[str, str], labeled_pairs: Iterable[tuple[str, str, bool]]
) -> PairwiseScores:
    """Pairwise precision/recall of predicted clusters against labeled pairs.

    ``predicted`` maps event id -> cluster id. ``labeled_pairs`` holds
    ``(id_a, id_b, is_same_story)``; pairs with an unknown id are skipped.
    """
    tp = fp = fn = tn = 0
    for a, b, same in labeled_pairs:
        if a not in predicted or b not in predicted:
            continue
        pred = predicted[a] == predicted[b]
        if pred and same:
            tp += 1
        elif pred and not same:
            fp += 1
        elif same:
            fn += 1
        else:
            tn += 1
    precision = tp / (tp + fp) if tp + fp else float("nan")
    recall = tp / (tp + fn) if tp + fn else float("nan")
    f1 = 2 * precision * recall / (precision + recall) if tp else 0.0
    return PairwiseScores(precision, recall, f1, tp, fp, fn, tn, tp + fp + fn + tn)


def pairs_from_gold_clusters(gold: dict[str, str]) -> list[tuple[str, str, bool]]:
    """All pairs implied by a gold id -> story-label mapping."""
    ids = sorted(gold)
    return [(a, b, gold[a] == gold[b]) for i, a in enumerate(ids) for b in ids[i + 1 :]]
