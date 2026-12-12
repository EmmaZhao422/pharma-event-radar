"""Frozen held-out evaluation of the event-type classifier.

The 37-item gold set in ``gold/<market>/events_gold.csv`` is a *development* set: it
was labeled by an AI model and the rules were revised after reading its errors. This
module implements the other half of an honest evaluation (protocol:
``docs/evaluation_protocol.md``):

* :func:`draw_sample` draws a seeded, stratified random sample of stored events and
  returns the rows of a labeling sheet that contains **no prediction** (blind);
* :func:`classifier_fingerprint` hashes the files that determine predictions, so a
  later change to the rules is visible as a protocol deviation;
* :func:`score` compares a filled sheet with the pipeline's stored labels and reports
  accuracy, macro-F1 and Cohen's kappa with percentile-bootstrap intervals, overall
  and per stratum, the share of sampled items the labeler judged relevant to the
  market (precision of the relevance filter), and inter-annotator agreement when a
  second labeler's column is filled.

Nothing here tunes anything: the functions only sample, hash and count.
"""

from __future__ import annotations

import hashlib
import random
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.metrics import cohen_kappa_score, f1_score

from ..schema import Event
from ..taxonomy import EventType

SHEET_COLUMNS = ["item_id", "stratum", "date", "publisher", "title", "summary", "url",
                 "relevant", "event_type", "subject_entity", "polarity", "labeler", "status", "notes",
                 "event_type_2", "labeler_2"]
VALID_TYPES = frozenset(t.value for t in EventType)
TEXT_METHODS = frozenset({"rules", "model", "none", "llm"})
FINGERPRINT_FILES = ("classify/lfs.py", "classify/label_model.py", "classify/model.py", "classify/pipeline.py",
                     "classify/polarity.py", "taxonomy.py", "entities.py")


def stratum_of(ev: Event) -> str:
    """``text`` if rules or the text model had to decide the type, ``structured`` otherwise."""
    return "text" if ev.classification.method in TEXT_METHODS else "structured"


def draw_sample(events: Iterable[Event], *, n_text: int = 90, n_structured: int = 30, seed: int = 20261212,
                exclude_titles: Iterable[str] = ()) -> list[dict[str, str]]:
    """Blind labeling-sheet rows for a seeded stratified sample of canonical events.

    Events are sorted by id before sampling, so the same data and seed always give the
    same sheet. ``exclude_titles`` removes items that are already in the development
    set (compared case-insensitively).
    """
    banned = {t.strip().casefold() for t in exclude_titles}
    pool = sorted((e for e in events if e.is_canonical and e.title.strip().casefold() not in banned),
                  key=lambda e: e.event_id)
    rng = random.Random(seed)
    rows: list[dict[str, str]] = []
    for stratum, k in (("text", n_text), ("structured", n_structured)):
        members = [e for e in pool if stratum_of(e) == stratum]
        for ev in rng.sample(members, min(k, len(members))):
            rows.append({
                "item_id": ev.event_id, "stratum": stratum, "date": ev.event_date.isoformat(),
                "publisher": ev.publisher or ev.source_id, "title": ev.title, "summary": ev.summary, "url": ev.url,
                "relevant": "", "event_type": "", "subject_entity": "", "polarity": "", "labeler": "",
                "status": "unlabeled",
                "notes": "", "event_type_2": "", "labeler_2": "",
            })
    rng.shuffle(rows)  # the order on the sheet carries no information about the stratum
    return rows


def classifier_fingerprint(package_dir: Path) -> str:
    """SHA-256 over the source files that determine event-type and polarity labels."""
    h = hashlib.sha256()
    for rel in FINGERPRINT_FILES:
        h.update(rel.encode())
        h.update((package_dir / rel).read_bytes())
    return h.hexdigest()


def _metrics(y_true: Sequence[str], y_pred: Sequence[str]) -> dict[str, float]:
    yt, yp = np.asarray(y_true), np.asarray(y_pred)
    labels = sorted(set(yt) | set(yp))
    kappa = float(cohen_kappa_score(yt, yp, labels=labels)) if len(labels) > 1 else float("nan")
    return {"accuracy": float(np.mean(yt == yp)),
            "macro_f1": float(f1_score(yt, yp, labels=sorted(set(yt)), average="macro", zero_division=0)),
            "kappa": kappa}


def _with_bootstrap(y_true: Sequence[str], y_pred: Sequence[str], n_boot: int, seed: int) -> dict[str, Any]:
    out: dict[str, Any] = {"n": len(y_true), **_metrics(y_true, y_pred)}
    if len(y_true) < 2:
        return out
    rng = np.random.default_rng(seed)
    yt, yp = np.asarray(y_true), np.asarray(y_pred)
    draws: dict[str, list[float]] = {"accuracy": [], "macro_f1": [], "kappa": []}
    for _ in range(n_boot):
        idx = rng.integers(0, len(yt), len(yt))
        m = _metrics(list(yt[idx]), list(yp[idx]))
        for name, value in m.items():
            if np.isfinite(value):
                draws[name].append(value)
    for name, values in draws.items():
        if values:
            lo, hi = np.percentile(values, [2.5, 97.5])
            out[f"{name}_ci95"] = [float(lo), float(hi)]
    return out


def score(sheet: Iterable[Mapping[str, str]], predictions: Mapping[str, str], *, n_boot: int = 2000,
          seed: int = 0) -> dict[str, Any]:
    """Score a (partly) filled sheet against ``predictions`` (``item_id -> event type``).

    Only rows whose ``status`` is ``human-labeled`` and whose ``event_type`` is a valid
    taxonomy value are scored. Rows whose item no longer has a stored prediction are
    counted in ``n_missing_prediction`` and left out.
    """
    rows = list(sheet)
    labeled = [r for r in rows if (r.get("status") or "").strip().lower() == "human-labeled"
               and (r.get("event_type") or "").strip() in VALID_TYPES]
    usable = [r for r in labeled if r["item_id"] in predictions]
    out: dict[str, Any] = {
        "n_sheet": len(rows), "n_labeled": len(labeled), "n_missing_prediction": len(labeled) - len(usable),
        "complete": bool(rows) and len(labeled) == len(rows),
        "labelers": sorted({(r.get("labeler") or "").strip() for r in labeled} - {""}),
    }
    if not usable:
        out["status"] = "awaiting human labels"
        return out
    y_true = [r["event_type"].strip() for r in usable]
    y_pred = [predictions[r["item_id"]] for r in usable]
    out["status"] = "complete" if out["complete"] else "partial (interim numbers; do not tune on them)"
    out["overall"] = _with_bootstrap(y_true, y_pred, n_boot, seed)
    out["by_stratum"] = {}
    for stratum in sorted({r.get("stratum", "") for r in usable}):
        sub = [(t, p) for r, t, p in zip(usable, y_true, y_pred, strict=True) if r.get("stratum", "") == stratum]
        out["by_stratum"][stratum] = _with_bootstrap([t for t, _ in sub], [p for _, p in sub], n_boot, seed)
    second = [(r["event_type"].strip(), r["event_type_2"].strip()) for r in usable
              if (r.get("event_type_2") or "").strip() in VALID_TYPES]
    if len(second) >= 2:
        a, b = [x for x, _ in second], [y for _, y in second]
        out["inter_annotator"] = {"n": len(second), "agreement": float(np.mean(np.asarray(a) == np.asarray(b))),
                                  "kappa": _metrics(a, b)["kappa"]}
    judged = [(r.get("relevant") or "").strip().lower() for r in labeled]
    judged = [j for j in judged if j in ("y", "n", "yes", "no")]
    if judged:
        k = sum(j in ("y", "yes") for j in judged)
        out["relevance"] = {"n": len(judged), "relevant": k, "precision": k / len(judged)}
    out["disagreements"] = [{"item_id": r["item_id"], "title": r.get("title", ""), "human": t, "pipeline": p}
                            for r, t, p in zip(usable, y_true, y_pred, strict=True) if t != p]
    return out
