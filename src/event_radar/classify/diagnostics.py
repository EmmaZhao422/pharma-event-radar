"""Diagnostics of the weak-label layer: do the labeling rules agree, overlap, conflict,
and are they right where something better than a rule is known?

The rule layer decides most text-classified events, and the label model that combines
the rules estimates each rule's accuracy *from agreement between rules alone*. That
estimate is only as good as two assumptions: rules err independently given the true
type, and they overlap enough to be compared. This module measures both, and adds the
one external check that needs no human: events whose type is fixed by the structure of
their source (a recall record *is* a recall) are a reference for every rule that fires
on them.

For rules ``j = 1..m`` over ``n`` events, with ``L[i, j]`` the vote or abstain:

* **coverage** ``c_j`` = share of events on which rule ``j`` fires;
* **overlap** ``o_j`` = share of rule ``j``'s firings on which another rule fires too;
* **conflict** ``k_j`` = share of rule ``j``'s firings on which another rule votes for a
  *different* type (Ratner et al. 2017 report the same three);
* **pair agreement**: for two rules that co-fire on ``n_ab`` events, the share on which
  they vote alike, and **lift** ``= n_ab * n / (n_a * n_b)``, observed co-firing over
  what independent firing would give. Two rules for the same type with a high lift are
  near-duplicates: the label model counts their joint vote as two independent pieces of
  evidence and becomes over-confident;
* **reference accuracy** of rule ``j`` = share of its firings on *structured* events
  where its vote equals the structural type, with a Wilson 95% interval; next to it the
  accuracy the label model estimated without any reference. A large gap means the
  agreement-based estimate should not be trusted for that rule;
* **rule layer against structure**: the label-model decision from the votes alone,
  scored on structured events (accuracy, Cohen's kappa, the confusions);
* **label model against majority vote**: the share of multi-vote events where the two
  combiners disagree (if they never do, the model adds nothing over counting).

Caveats, stated with the numbers: structured events are registry rows with *templated*
titles, so the reference accuracy describes how rules behave on template wording, not on
headlines; it can only fault a rule, not vouch for it. None of this is a held-out
evaluation, and nothing here is used to change a rule: the rule set is frozen until the
held-out sheet is scored (``docs/evaluation_protocol.md``), and the output records the
fingerprint of the rule set it describes.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from typing import Any

import numpy as np

from ..schema import Event
from ..taxonomy import EVENT_TYPES
from .label_model import ABSTAIN, LabelModel, majority_vote
from .lfs import LABELING_FUNCTIONS, apply_lfs

MIN_PAIR = 5  # co-firings needed before a pair of rules is reported


def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    """Wilson score interval for ``k`` successes in ``n`` trials."""
    if n <= 0:
        return float("nan"), float("nan")
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def cohen_kappa(a: Sequence[int], b: Sequence[int]) -> float:
    """Cohen's kappa of two label sequences (nan when chance agreement is 1)."""
    n = len(a)
    if n == 0:
        return float("nan")
    po = sum(1 for x, y in zip(a, b, strict=True) if x == y) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb.get(k, 0) for k in ca) / (n * n)
    return float("nan") if pe >= 1 else (po - pe) / (1 - pe)


def rule_diagnostics(L: np.ndarray, names: Sequence[str], *, reference: Sequence[int | None] | None = None,
                     estimated_accuracy: Sequence[float] | None = None,
                     classes: Sequence[str] = EVENT_TYPES) -> dict[str, Any]:
    """Coverage, overlap, conflict, pair agreement and (optionally) reference accuracy.

    ``L`` is the ``(n_events, n_rules)`` vote matrix with :data:`ABSTAIN` for no vote.
    ``reference[i]`` is the class index known from the source's structure, or ``None``.
    """
    n, m = L.shape
    fired = L != ABSTAIN
    n_votes = fired.sum(axis=1)
    rules: list[dict[str, Any]] = []
    for j in range(m):
        rows = np.flatnonzero(fired[:, j])
        nj = int(rows.size)
        others = fired[rows].sum(axis=1) - 1
        differs = np.array([bool(np.any((L[i] != ABSTAIN) & (L[i] != L[i, j]))) for i in rows], dtype=bool)
        entry: dict[str, Any] = {
            "name": names[j], "n_fired": nj, "coverage": nj / n if n else 0.0,
            "overlap": float((others > 0).mean()) if nj else None,
            "conflict": float(differs.mean()) if nj else None,
            "votes_for": classes[int(Counter(L[rows, j].tolist()).most_common(1)[0][0])] if nj else None,
            "estimated_accuracy": (float(estimated_accuracy[j]) if estimated_accuracy is not None else None),
        }
        if reference is not None:
            ref_rows = [int(i) for i in rows if reference[int(i)] is not None]
            k = sum(1 for i in ref_rows if int(L[i, j]) == reference[i])
            lo, hi = wilson(k, len(ref_rows))
            entry["reference"] = {"n": len(ref_rows), "correct": k,
                                  "accuracy": k / len(ref_rows) if ref_rows else None,
                                  "ci95": [lo, hi] if ref_rows else None}
        rules.append(entry)

    pairs: list[dict[str, Any]] = []
    for a in range(m):
        for b in range(a + 1, m):
            both = fired[:, a] & fired[:, b]
            n_ab = int(both.sum())
            if n_ab < MIN_PAIR:
                continue
            agree = int((L[both, a] == L[both, b]).sum())
            n_a, n_b = int(fired[:, a].sum()), int(fired[:, b].sum())
            pairs.append({"a": names[a], "b": names[b], "n_both": n_ab, "agreement": agree / n_ab,
                          "lift": n_ab * n / (n_a * n_b),
                          "same_type": rules[a]["votes_for"] == rules[b]["votes_for"]})
    pairs.sort(key=lambda p: (-p["n_both"], p["a"], p["b"]))
    multi = n_votes >= 2
    conflicted = np.array([len({int(v) for v in L[i][fired[i]]}) > 1 for i in range(n)], dtype=bool)
    return {
        "n_events": int(n), "n_rules": int(m),
        "coverage_any": float((n_votes >= 1).mean()) if n else 0.0,
        "coverage_two_or_more": float(multi.mean()) if n else 0.0,
        "conflict_among_multi_vote": float(conflicted[multi].mean()) if multi.any() else None,
        "n_multi_vote": int(multi.sum()), "n_conflicted": int(conflicted.sum()),
        "rules": rules, "pairs": pairs,
    }


def diagnose(events: list[Event], label_model: LabelModel, *, fingerprint: str | None = None) -> dict[str, Any]:
    """Full diagnostics for the events of one build (see the module docstring)."""
    names = [lf.name for lf in LABELING_FUNCTIONS]
    idx = {c: i for i, c in enumerate(EVENT_TYPES)}
    L = apply_lfs(events) if events else np.full((0, len(names)), ABSTAIN, dtype=int)
    reference = [idx[e.structured_type.value] if e.structured_type is not None else None for e in events]
    est = list(label_model.accuracies) if label_model.accuracies.size == len(names) else None
    out = rule_diagnostics(L, names, reference=reference, estimated_accuracy=est)
    out["classifier_fingerprint"] = fingerprint
    fired = (L != ABSTAIN).any(axis=1) if len(events) else np.zeros(0, dtype=bool)

    # ---- the rule layer scored where the source's structure fixes the type
    rows = [i for i in range(len(events)) if reference[i] is not None and fired[i]]
    structured_total = sum(1 for r in reference if r is not None)
    layer: dict[str, Any] = {"n_structured": structured_total, "n_with_votes": len(rows)}
    if rows and est is not None:
        post = label_model.predict_proba(L[rows])
        pred = [int(p.argmax()) for p in post]
        truth = [int(reference[i]) for i in rows]  # type: ignore[arg-type]
        k = sum(1 for p, t in zip(pred, truth, strict=True) if p == t)
        lo, hi = wilson(k, len(rows))
        confusions = Counter((EVENT_TYPES[t], EVENT_TYPES[p]) for p, t in zip(pred, truth, strict=True) if p != t)
        layer.update({"accuracy": k / len(rows), "ci95": [lo, hi], "kappa": cohen_kappa(pred, truth),
                      "confusions": [{"structure": s, "rules": r, "n": c}
                                     for (s, r), c in confusions.most_common(8)]})
    out["rules_vs_structure"] = layer

    # ---- does the label model do anything a majority vote would not?
    multi = [i for i in range(len(events)) if (L[i] != ABSTAIN).sum() >= 2]
    combiner: dict[str, Any] = {"n_multi_vote": len(multi)}
    if multi and est is not None:
        post = label_model.predict_proba(L[multi])
        mv = majority_vote(L[multi], len(EVENT_TYPES))
        tied = [bool((row == row.max()).sum() > 1) for row in mv]
        differ = [int(p.argmax()) != int(v.argmax()) for p, v, t in zip(post, mv, tied, strict=True) if not t]
        combiner.update({"n_tied_votes": int(sum(tied)), "n_compared": len(differ),
                         "disagreement": float(np.mean(differ)) if differ else None})
    out["label_model_vs_majority"] = combiner

    # ---- headline flags a reader should not have to compute
    gaps = []
    for r in out["rules"]:
        ref = r.get("reference") or {}
        if ref.get("n", 0) >= 10 and r["estimated_accuracy"] is not None and ref["ci95"][1] < r["estimated_accuracy"]:
            gaps.append({"name": r["name"], "estimated": r["estimated_accuracy"], "reference": ref["accuracy"],
                         "ci95": ref["ci95"], "n": ref["n"]})
    out["overestimated_rules"] = sorted(gaps, key=lambda g: g["reference"])
    out["redundant_pairs"] = [p for p in out["pairs"] if p["same_type"] and p["lift"] >= 5 and p["agreement"] >= 0.95]
    out["notes"] = [
        "Reference = the type fixed by the structure of the source (registry rows). Their titles are templates "
        "written by this pipeline's adapters, so a rule's reference accuracy describes template wording, not "
        "headlines: it can fault a rule, it cannot vouch for one.",
        "The label model estimates rule accuracy from agreement between rules only; a rule that rarely overlaps "
        "with another keeps its prior of 0.75 whatever it does.",
        "Diagnostics only: no rule was changed on the basis of these numbers. The rule set is frozen until the "
        "held-out sheet is scored.",
    ]
    return out
