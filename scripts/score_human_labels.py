#!/usr/bin/env python
"""Score human labels (exported by the labeling page) against the pipeline's labels.

    python scripts/score_human_labels.py                      # labeling/submissions -> docs/human_eval
    python scripts/score_human_labels.py --fill-sheet out.csv # also write the protocol's CSV sheet, filled in

Input: every ``labeling/submissions/*.json`` (one export of the page per file; several
files of one labeler are merged, the newest label per item wins). The pipeline's labels
are read from ``data/derived/events.jsonl.gz``; nothing is fetched from the network.

Output, rewritten in full on every run and identical for identical inputs (fixed
bootstrap seed, no clock):

* ``docs/human_eval/report.md``: per labeler and field, agreement with a Wilson 95%
  interval, Cohen's kappa with a percentile-bootstrap 95% interval, the confusion table
  and per-class figures; for two labelers, inter-annotator agreement and kappa.
* ``docs/human_eval/summary.json``: the few numbers and the one sentence
  (``display``) that the site shows: "Human-verified: n=..., labeler ..., date ..." or
  "No human labels yet".

Formulas (hand-computed cases are in tests/test_human_labels.py):

* Wilson score interval for k agreements in n (Wilson 1927), z = 1.959964:
  centre = (p + z^2/2n) / (1 + z^2/n), half = z * sqrt(p(1-p)/n + z^2/4n^2) / (1 + z^2/n).
* Cohen's kappa = (p_o - p_e) / (1 - p_e), p_e = sum_k p_human(k) * p_machine(k)
  (Cohen 1960). Undefined (reported as "n/a") when p_e = 1.
* Bootstrap: items are resampled with replacement 2,000 times; the interval is the
  2.5th to 97.5th percentile of the resampled statistic (Efron & Tibshirani 1993).

What the report deliberately does not contain: any per-item comparison. Publishing
"item X: human said A, pipeline said B" would unblind a second labeler and invite
tuning on the held-out set (docs/evaluation_protocol.md, rule 1).

A labeler id that starts with ``test`` marks a test file: it is scored and shown in the
report as TEST, and never counted as a human label in summary.json.

Standard library only, so the CI job needs no install. Written by Claude (an AI model)
at Emma Zhao's direction, 2026-12-14.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import random
import re
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from math import sqrt
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "pharma-event-radar"
LABELER_RE = re.compile(r"^[a-z0-9_-]{1,16}$")
Pair = tuple[str, str]  # (human label, machine label)

# ------------------------------------------------------------------------------------
# statistics
# ------------------------------------------------------------------------------------


def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float] | None:
    """Wilson score interval for a proportion k/n; ``None`` when n = 0."""
    if n == 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def cohen_kappa(pairs: Sequence[Pair]) -> float | None:
    """Cohen's kappa of two raters over the same items; ``None`` when undefined."""
    n = len(pairs)
    if n == 0:
        return None
    po = sum(a == b for a, b in pairs) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in ca) / (n * n)
    if pe >= 1.0:
        return None
    return (po - pe) / (1 - pe)


def bootstrap_ci(units: Sequence[Any], stat: Callable[[Sequence[Any]], float | None], *, n_boot: int = 2000,
                 seed: int = 0) -> tuple[float, float] | None:
    """Percentile 95% interval of ``stat`` over resamples of ``units`` (with replacement)."""
    n = len(units)
    if n < 2:
        return None
    rng = random.Random(seed)
    values = []
    for _ in range(n_boot):
        v = stat([units[rng.randrange(n)] for _ in range(n)])
        if v is not None:
            values.append(v)
    if len(values) < n_boot / 2:  # mostly undefined (one class only): no interval
        return None
    values.sort()
    return values[round(0.025 * (len(values) - 1))], values[round(0.975 * (len(values) - 1))]


def agreement(pairs: Sequence[Pair], *, n_boot: int = 2000, seed: int = 0) -> dict[str, Any]:
    """Agreement, Wilson interval, kappa with bootstrap interval, confusion and per-class figures."""
    n = len(pairs)
    k = sum(a == b for a, b in pairs)
    out: dict[str, Any] = {"n": n, "agree": k, "accuracy": k / n if n else None, "accuracy_ci95": wilson(k, n),
                           "kappa": cohen_kappa(pairs), "kappa_ci95": bootstrap_ci(pairs, cohen_kappa, n_boot=n_boot,
                                                                                    seed=seed)}
    confusion: dict[str, dict[str, int]] = {}
    for a, b in pairs:
        confusion.setdefault(a, {}).setdefault(b, 0)
        confusion[a][b] += 1
    out["confusion"] = {a: dict(sorted(row.items())) for a, row in sorted(confusion.items())}
    per_class = {}
    for c in sorted({a for a, _ in pairs} | {b for _, b in pairs}):
        tp = sum(a == c and b == c for a, b in pairs)
        n_h, n_m = sum(a == c for a, _ in pairs), sum(b == c for _, b in pairs)
        per_class[c] = {"human": n_h, "machine": n_m, "both": tp,
                        "precision": tp / n_m if n_m else None, "recall": tp / n_h if n_h else None}
    out["per_class"] = per_class
    return out


# ------------------------------------------------------------------------------------
# this project's sheet, machine labels and fields
# ------------------------------------------------------------------------------------

SHEET_CSV = Path("gold/heldout/obesity/labeling_sheet.csv")
DRAW_MANIFEST = Path("gold/heldout/obesity/manifest.json")
EVENTS = Path("data/derived/events.jsonl.gz")
FINGERPRINT_FILES = ("classify/lfs.py", "classify/label_model.py", "classify/model.py", "classify/pipeline.py",
                     "classify/polarity.py", "taxonomy.py", "entities.py")  # = classify/heldout.py
POLARITY_WORD = {1: "positive", 0: "neutral", -1: "negative"}
ABSTAIN = "cant_tell"
PRIMARY_FIELD, PRIMARY_STRATUM = "event_type", "text"  # docs/evaluation_protocol.md, "Analysis"
FIELD_TITLES = {"event_type": "Event type", "polarity": "Polarity per linked entity"}


def load_sheet(root: Path) -> dict[str, Any]:
    served = json.loads((root / "labeling" / "sheet.json").read_text(encoding="utf-8"))
    with open(root / SHEET_CSV, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    return {"sheet_id": served["sheet_id"], "ids": [it["item_id"] for it in served["items"]],
            "stratum": {r["item_id"]: r["stratum"] for r in rows}, "csv_rows": rows}


def load_machine(root: Path, ids: Iterable[str]) -> dict[str, dict[str, Any]]:
    """``item_id -> {"event_type": str, "polarity": {entity_id: word}}`` as stored now."""
    want, out = set(ids), {}
    with gzip.open(root / EVENTS, "rt", encoding="utf-8") as fh:
        for line in fh:
            e = json.loads(line)
            if e["event_id"] in want:
                out[e["event_id"]] = {
                    "event_type": e["classification"]["event_type"],
                    "polarity": {p["entity_id"]: POLARITY_WORD[int(p["polarity"])] for p in e.get("polarity", [])}}
    return out


def protocol_check(root: Path, machine: dict[str, dict[str, Any]], ids: Sequence[str]) -> dict[str, Any]:
    """Are today's rules and predictions still the ones frozen when the sheet was drawn?"""
    frozen = json.loads((root / DRAW_MANIFEST).read_text(encoding="utf-8"))
    h = hashlib.sha256()
    pkg = root / "src" / "event_radar"
    for rel in FINGERPRINT_FILES:
        h.update(rel.encode())
        h.update((pkg / rel).read_bytes())
    sealed = json.dumps({i: machine[i]["event_type"] for i in ids if i in machine}, sort_keys=True)
    same_rules = h.hexdigest() == frozen["classifier_fingerprint"]
    same_pred = hashlib.sha256(sealed.encode()).hexdigest() == frozen["sealed_predictions_sha256"]
    return {"classifier_fingerprint_unchanged": same_rules, "predictions_match_sealed": same_pred,
            "deviation": not (same_rules and same_pred)}


def pairs_for(field: str, labels: dict[str, dict[str, Any]], machine: dict[str, dict[str, Any]],
              stratum: dict[str, str] | None = None, only: str | None = None) -> tuple[list[Pair], dict[str, int]]:
    """(human, machine) pairs for one field, and counts of what was left out and why."""
    pairs: list[Pair] = []
    skipped: Counter[str] = Counter()
    for item_id, row in sorted(labels.items()):
        if only is not None and (stratum or {}).get(item_id) != only:
            continue
        m = machine.get(item_id)
        if m is None:
            skipped["no stored prediction"] += 1
            continue
        if field == "event_type":
            if not row.get("event_type"):
                skipped["not answered"] += 1
                continue
            pairs.append((row["event_type"], m["event_type"]))
        else:
            for entity, word in sorted((row.get("polarity") or {}).items()):
                if word == ABSTAIN:
                    skipped["human: can't tell"] += 1
                elif entity not in m["polarity"]:
                    skipped["no stored polarity"] += 1
                else:
                    pairs.append((word, m["polarity"][entity]))
    return pairs, dict(skipped)


# ------------------------------------------------------------------------------------
# submissions
# ------------------------------------------------------------------------------------


class BadSubmission(ValueError):
    pass


def read_submission(path: Path, sheet_id: str, ids: set[str]) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BadSubmission(f"{path.name}: not a readable JSON file ({exc})") from exc
    if not isinstance(data, dict) or data.get("schema") != "human-labels/1":
        raise BadSubmission(f"{path.name}: not an export of the labeling page (schema is not human-labels/1)")
    if data.get("project") != PROJECT:
        raise BadSubmission(f"{path.name}: this file belongs to project {data.get('project')!r}, not {PROJECT}")
    if data.get("sheet_id") != sheet_id:
        raise BadSubmission(f"{path.name}: labels are for sheet {data.get('sheet_id')!r}; the current sheet is {sheet_id}")
    if not LABELER_RE.match(str(data.get("labeler", ""))):
        raise BadSubmission(f"{path.name}: labeler id must be 1-16 characters of a-z, 0-9, _ or -")
    labels = data.get("labels")
    if not isinstance(labels, list) or not all(isinstance(r, dict) and "item_id" in r for r in labels):
        raise BadSubmission(f"{path.name}: 'labels' must be a list of objects with an item_id")
    unknown = sorted({r["item_id"] for r in labels} - ids)
    if unknown:
        raise BadSubmission(f"{path.name}: {len(unknown)} item ids are not in the sheet (first: {unknown[0]})")
    return data


def load_labelers(sub_dir: Path, sheet_id: str, ids: set[str]) -> dict[str, dict[str, Any]]:
    """``labeler -> {"labels": {item_id: row}, "files": [...], "last_export": date, "test": bool}``."""
    out: dict[str, dict[str, Any]] = {}
    for path in sorted(sub_dir.glob("*.json")) if sub_dir.exists() else []:
        data = read_submission(path, sheet_id, ids)
        who = out.setdefault(data["labeler"], {"labels": {}, "files": [], "last_export": "",
                                               "test": data["labeler"].startswith("test")})
        who["files"].append(path.name)
        who["last_export"] = max(who["last_export"], str(data.get("exported_at", ""))[:10])
        for row in data["labels"]:
            old = who["labels"].get(row["item_id"])
            if old is None or str(row.get("labeled_at", "")) >= str(old.get("labeled_at", "")):
                who["labels"][row["item_id"]] = row
    return out


# ------------------------------------------------------------------------------------
# scoring and report
# ------------------------------------------------------------------------------------


def score_labeler(labels: dict[str, dict[str, Any]], machine: dict[str, dict[str, Any]], stratum: dict[str, str],
                  *, n_boot: int, seed: int) -> dict[str, Any]:
    res: dict[str, Any] = {"n_items": len(labels), "fields": {}}
    for field in ("event_type", "polarity"):
        pairs, skipped = pairs_for(field, labels, machine)
        res["fields"][field] = {**agreement(pairs, n_boot=n_boot, seed=seed), "left_out": skipped}
    res["event_type_by_stratum"] = {}
    for s in sorted(set(stratum.values())):
        pairs, _ = pairs_for("event_type", labels, machine, stratum, only=s)
        if pairs:
            res["event_type_by_stratum"][s] = agreement(pairs, n_boot=n_boot, seed=seed)
    judged = [r["relevant"] for r in labels.values() if r.get("relevant") in ("y", "n")]
    k = judged.count("y")
    res["relevance"] = {"n": len(judged), "relevant": k, "share": k / len(judged) if judged else None,
                        "share_ci95": wilson(k, len(judged))}
    res["source_unreachable"] = sum(bool(r.get("source_unreachable")) for r in labels.values())
    res["seen_machine_label"] = sum(bool(r.get("seen_machine_label")) for r in labels.values())
    return res


def inter_annotator(a: dict[str, dict[str, Any]], b: dict[str, dict[str, Any]], *, n_boot: int, seed: int) -> dict[str, Any]:
    """Agreement between two labelers on the items (and entities) both labelled."""
    out: dict[str, Any] = {}
    both = sorted(set(a) & set(b))
    et = [(a[i]["event_type"], b[i]["event_type"]) for i in both if a[i].get("event_type") and b[i].get("event_type")]
    pol = []
    for i in both:
        pa, pb = a[i].get("polarity") or {}, b[i].get("polarity") or {}
        pol += [(pa[e], pb[e]) for e in sorted(set(pa) & set(pb)) if ABSTAIN not in (pa[e], pb[e])]
    for field, pairs in (("event_type", et), ("polarity", pol)):
        r = agreement(pairs, n_boot=n_boot, seed=seed)
        out[field] = {k: r[k] for k in ("n", "agree", "accuracy", "accuracy_ci95", "kappa", "kappa_ci95")}
    return out


def _f(x: float | None, digits: int = 2) -> str:
    return "n/a" if x is None else f"{x:.{digits}f}"


def _ci(ci: Sequence[float] | None) -> str:
    return "n/a" if ci is None else f"{ci[0]:.2f} to {ci[1]:.2f}"


def _line(r: dict[str, Any]) -> str:
    if not r["n"]:
        return "no scorable answer yet"
    return (f"{r['agree']}/{r['n']} agree = {_f(r['accuracy'])} (Wilson 95% {_ci(r['accuracy_ci95'])}); "
            f"Cohen's kappa {_f(r['kappa'])} (bootstrap 95% {_ci(r['kappa_ci95'])})")


def _confusion_md(r: dict[str, Any]) -> list[str]:
    cols = sorted({b for row in r["confusion"].values() for b in row})
    lines = ["| human \\ pipeline | " + " | ".join(cols) + " | total |", "|---|" + "---:|" * (len(cols) + 1)]
    for a, row in r["confusion"].items():
        lines.append(f"| **{a}** | " + " | ".join(str(row.get(c, "")) for c in cols) + f" | {sum(row.values())} |")
    lines += ["", "| class | human | pipeline | both | precision of the pipeline | recall of the pipeline |",
              "|---|---:|---:|---:|---:|---:|"]
    for c, v in r["per_class"].items():
        lines.append(f"| {c} | {v['human']} | {v['machine']} | {v['both']} | {_f(v['precision'])} | {_f(v['recall'])} |")
    return lines


def build(root: Path, sub_dir: Path, *, n_boot: int = 2000, seed: int = 0) -> tuple[dict[str, Any], str]:
    """Score everything in ``sub_dir``; returns (summary dict, report markdown)."""
    sheet = load_sheet(root)
    ids = sheet["ids"]
    machine = load_machine(root, ids)
    labelers = load_labelers(sub_dir, sheet["sheet_id"], set(ids))
    check = protocol_check(root, machine, ids)
    scored = {w: score_labeler(v["labels"], machine, sheet["stratum"], n_boot=n_boot, seed=seed)
              for w, v in labelers.items()}
    real = sorted((w for w, v in labelers.items() if not v["test"]), key=lambda w: (-len(labelers[w]["labels"]), w))
    summary: dict[str, Any] = {
        "schema": "human-eval-summary/1", "project": PROJECT, "sheet_id": sheet["sheet_id"], "n_sheet": len(ids),
        "status": "none", "display": "No human labels yet", "labelers": [], "primary": None, "fields": {},
        "inter_annotator": None, "protocol": check,
        "note": "Agreement between a person's blind labels and the pipeline's stored labels. Written by "
                "scripts/score_human_labels.py; see docs/human_eval/report.md.",
    }
    for w in real:
        v = labelers[w]
        summary["labelers"].append({"id": w, "n_labeled": len(v["labels"]), "last_export": v["last_export"]})
    ia = None
    if len(real) >= 2:
        ia = inter_annotator(labelers[real[0]]["labels"], labelers[real[1]]["labels"], n_boot=n_boot, seed=seed)
        summary["inter_annotator"] = {"labelers": real[:2], **ia}
    if real:
        w = real[0]
        s, n = scored[w], len(labelers[w]["labels"])
        complete = n == len(ids)
        summary["status"] = "complete" if complete else "partial"
        prim = s["event_type_by_stratum"].get(PRIMARY_STRATUM)
        for field, r in s["fields"].items():
            summary["fields"][field] = {k: r[k] for k in ("n", "agree", "accuracy", "accuracy_ci95", "kappa", "kappa_ci95")}
        if prim:
            summary["primary"] = {"labeler": w, "field": PRIMARY_FIELD, "stratum": PRIMARY_STRATUM,
                                  **{k: prim[k] for k in ("n", "agree", "accuracy", "accuracy_ci95", "kappa", "kappa_ci95")}}
        et = s["fields"]["event_type"]
        summary["display"] = (
            f"Human-verified: n={n} of {len(ids)}{'' if complete else ' (interim)'}, labeler {w}, "
            f"exported {labelers[w]['last_export'] or 'date unknown'}. Event type: agreement {_f(et['accuracy'])} "
            f"(95% CI {_ci(et['accuracy_ci95'])}), kappa {_f(et['kappa'])} ({_ci(et['kappa_ci95'])})."
            + (" PROTOCOL DEVIATION: the rules or stored labels changed after the sheet was drawn." if check["deviation"] else ""))

    md = ["# Human labels vs the pipeline", "",
          "Generated by `scripts/score_human_labels.py` from the files in `labeling/submissions/`. Do not edit by "
          "hand: it is rewritten whenever a submission is added or removed. How the labels are collected: "
          "[`docs/labeling.md`](../labeling.md). Protocol: [`docs/evaluation_protocol.md`](../evaluation_protocol.md).",
          "", f"**{summary['display']}**", "",
          f"Sheet `{sheet['sheet_id']}`: {len(ids)} items (the frozen held-out draw of 2026-12-12, "
          f"{sum(v == 'text' for v in sheet['stratum'].values())} `text`, "
          f"{sum(v == 'structured' for v in sheet['stratum'].values())} `structured`).", ""]
    md += ["## Is this still the frozen test?", "",
           f"- Classifier files unchanged since the draw: **{'yes' if check['classifier_fingerprint_unchanged'] else 'NO'}**",
           f"- Stored event types of the 120 items equal the sealed ones: **{'yes' if check['predictions_match_sealed'] else 'NO'}**"]
    if check["deviation"]:
        md.append("- **PROTOCOL DEVIATION.** The figures below compare the labels with predictions that are not the "
                  "ones frozen at the draw. Record this in the log of `docs/evaluation_protocol.md`.")
    md.append("")
    if not labelers:
        md += ["No submission yet. Open the labeling page, label, export, and upload the file to "
               "`labeling/submissions/`.", ""]
    for w in sorted(labelers, key=lambda w: (labelers[w]["test"], -len(labelers[w]["labels"]), w)):
        v, s = labelers[w], scored[w]
        tag = " (TEST FILE, not a human label, not counted)" if v["test"] else ""
        md += [f"## Labeler `{w}`{tag}", "",
               f"{len(v['labels'])} of {len(ids)} items labelled"
               f"{'' if len(v['labels']) == len(ids) else ' (interim: do not tune on these numbers)'}; "
               f"files: {', '.join('`' + f + '`' for f in v['files'])}; last export {v['last_export'] or 'unknown'}. "
               f"Source unreachable on {s['source_unreachable']} items; pipeline label already seen on "
               f"{s['seen_machine_label']}.", ""]
        if s["relevance"]["n"]:
            r = s["relevance"]
            md += [f"Relevance filter: the labeler judged {r['relevant']}/{r['n']} sampled items to be about the market "
                   f"= {_f(r['share'])} (Wilson 95% {_ci(r['share_ci95'])}).", ""]
        md += ["### Event type", ""]
        prim = s["event_type_by_stratum"].get(PRIMARY_STRATUM)
        md.append(f"- **Primary endpoint, `text` stratum** (type decided by rules, model or nothing): "
                  f"{_line(prim) if prim else 'no labelled item yet'}")
        other = s["event_type_by_stratum"].get("structured")
        md.append(f"- `structured` stratum (type follows from the source's structure; titles often state it): "
                  f"{_line(other) if other else 'no labelled item yet'}")
        md.append(f"- Both strata side by side, not weighted to the frame: {_line(s['fields']['event_type'])}")
        md.append("")
        if s["fields"]["event_type"]["n"]:
            md += [*_confusion_md(s["fields"]["event_type"]), ""]
        md += ["### Polarity per linked entity", "",
               f"One comparison per (item, entity) where the labeler chose positive, neutral or negative: "
               f"{_line(s['fields']['polarity'])}", ""]
        left = s["fields"]["polarity"]["left_out"]
        if left:
            md += ["Left out: " + "; ".join(f"{k}: {n}" for k, n in sorted(left.items())) + ".", ""]
        if s["fields"]["polarity"]["n"]:
            md += [*_confusion_md(s["fields"]["polarity"]), ""]
    md += ["## Inter-annotator agreement", ""]
    if ia:
        md += [f"Labelers `{real[0]}` and `{real[1]}`, on the items both labelled.", "",
               f"- Event type: {_line(ia['event_type'])}", f"- Polarity: {_line(ia['polarity'])}", "",
               "Kappa between two people bounds what any classifier can score against either of them.", ""]
    else:
        md += ["Needs two labelers (ids not starting with `test`) with overlapping items. The protocol asks a second "
               "person for at least 40 of the 120.", ""]
    md += ["## How to read this", "",
           "- Agreement is not accuracy against truth: the reference is one person's reading of a headline, an excerpt "
           "and the source.",
           "- Intervals are wide at these sample sizes; quote them with the figure.",
           "- No per-item comparison is published here on purpose (it would unblind a second labeler and invite tuning).",
           "- Interim numbers are for watching progress. The first complete scoring is the result (protocol, rule 3).", ""]
    return summary, "\n".join(md)


def fill_sheet(root: Path, sub_dir: Path, out: Path) -> int:
    """Write the protocol's CSV sheet with the first labeler's answers, for ``radar classify``.

    Fills ``relevant``, ``event_type``, ``labeler``, ``status`` and ``notes`` (and the second
    labeler's ``event_type_2`` / ``labeler_2``). ``subject_entity`` and ``polarity`` stay
    empty: the page asks polarity per linked entity, not for one chosen subject.
    """
    sheet = load_sheet(root)
    labelers = load_labelers(sub_dir, sheet["sheet_id"], set(sheet["ids"]))
    real = sorted((w for w, v in labelers.items() if not v["test"]), key=lambda w: (-len(labelers[w]["labels"]), w))
    if not real:
        print("no human submission to write into the sheet")
        return 1
    rows = [dict(r) for r in sheet["csv_rows"]]
    for r in rows:
        a = labelers[real[0]]["labels"].get(r["item_id"])
        if a and a.get("event_type"):
            notes = [a.get("note", "")] + [flag.replace("_", " ") for flag in ("source_unreachable", "seen_machine_label")
                                           if a.get(flag)]
            r.update(relevant=a.get("relevant", ""), event_type=a["event_type"], labeler=real[0], status="human-labeled",
                     notes="; ".join(n for n in notes if n))
        b = labelers[real[1]]["labels"].get(r["item_id"]) if len(real) > 1 else None
        if b and b.get("event_type"):
            r.update(event_type_2=b["event_type"], labeler_2=real[1])
    with open(out, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {out} ({sum(r['status'] == 'human-labeled' for r in rows)} rows filled from labeler {real[0]})")
    return 0


def _round(obj: Any) -> Any:
    if isinstance(obj, float):
        return round(obj, 4)
    if isinstance(obj, dict):
        return {k: _round(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [_round(v) for v in obj]
    return obj


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", type=Path, default=ROOT, help="repository root")
    ap.add_argument("--submissions", type=Path, default=None, help="default: <root>/labeling/submissions")
    ap.add_argument("--out", type=Path, default=None, help="default: <root>/docs/human_eval")
    ap.add_argument("--n-boot", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--fill-sheet", type=Path, default=None, metavar="CSV",
                    help="also write the protocol's labeling sheet, filled in, to this path")
    a = ap.parse_args(argv)
    sub = a.submissions or a.root / "labeling" / "submissions"
    out = a.out or a.root / "docs" / "human_eval"
    try:
        summary, report = build(a.root, sub, n_boot=a.n_boot, seed=a.seed)
    except BadSubmission as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(json.dumps(_round(summary), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "report.md").write_text(report, encoding="utf-8")
    print(summary["display"])
    print(f"wrote {out / 'report.md'} and {out / 'summary.json'}")
    return fill_sheet(a.root, sub, a.fill_sheet) if a.fill_sheet else 0


if __name__ == "__main__":
    raise SystemExit(main())
