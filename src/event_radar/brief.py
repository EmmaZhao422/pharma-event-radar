"""Weekly brief: Markdown + HTML, four sections per item.

* **What changed** - the canonical item of each top story, with date and source.
* **So what** - entity-relative reading derived from the polarity rules (who it
  helps, who it hurts, and why the rule says so). Rule-generated, not analysis.
* **Confidence** - how the type was decided, source tier, corroboration, flags.
* **Sources** - every link in the story cluster.

With ``--llm`` and ``ANTHROPIC_API_KEY`` the executive summary paragraph is drafted by
the optional LLM hook from these same facts; nothing else changes.
"""

from __future__ import annotations

import html
import re
from collections import defaultdict
from datetime import timedelta
from typing import Any

import pandas as pd

from .market import MarketConfig
from .pipeline import Settings
from .schema import Event
from .taxonomy import TIER_LABELS, SourceTier

DISCLAIMER = ("Automatically generated from public sources. Not medical advice and not investment advice. "
              "Event types, polarity and importance are rule- and model-based labels and can be wrong.")
_POL = {1: "positive", 0: "neutral", -1: "negative"}


def _label(t: str) -> str:
    return t.replace("_", " ")


def select_stories(events: list[Event], start: Any, end: Any, top_n: int = 12) -> list[tuple[Event, list[Event]]]:
    """Top stories in ``[start, end]``: canonical event plus cluster members."""
    clusters: dict[str, list[Event]] = defaultdict(list)
    for e in events:
        clusters[e.cluster_id or e.event_id].append(e)
    stories = []
    for members in clusters.values():
        lead = next((e for e in members if e.is_canonical), members[0])
        if start <= lead.event_date <= end:
            stories.append((lead, sorted(members, key=lambda e: (int(e.source_tier), e.event_id))))
    stories.sort(key=lambda s: -(s[0].importance.score if s[0].importance else 0))
    return stories[:top_n]


def so_what(ev: Event, market: MarketConfig) -> str:
    if not ev.polarity:
        return "No market entity is linked to this item, so no entity-level reading is offered."
    parts = []
    for p in ev.polarity[:5]:
        parts.append(f"{_POL[int(p.polarity)]} for {market.entity_name(p.entity_id)} ({p.basis})")
    return "Rule-based reading: " + "; ".join(parts) + "."


def confidence(ev: Event, members: list[Event]) -> str:
    c = ev.classification
    how = {"structured": "type follows from the source's own structure",
           "rules": "type assigned by labeling rules", "model": "type assigned by the text model",
           "llm": "type adjudicated by the optional LLM hook", "none": "no rule or model was confident"}[c.method]
    pubs = sorted({(m.publisher or m.source_id) for m in members})
    tier = TIER_LABELS[SourceTier(min(m.source_tier for m in members))].replace("_", " ")
    bits = [f"{how} (confidence {c.confidence:.2f})", f"best source tier: {tier}",
            f"{len(pubs)} independent source(s)"]
    if ev.synthetic:
        bits.append("SYNTHETIC demo record")
    return "; ".join(bits) + "."


def build_brief(s: Settings) -> dict[str, Any]:
    market, store = s.market(), s.store()
    events = store.read_events()
    end = s.now.date()
    start = end - timedelta(days=7)
    stories = select_stories(events, start, end)
    week = [e for e in events if start <= e.event_date <= end]
    by_type: dict[str, int] = defaultdict(int)
    for lead, _m in select_stories(events, start, end, top_n=10_000):
        by_type[lead.classification.event_type.value] += 1

    signals_note = "No FAERS disproportionality table is available yet."
    sig_path = store.derived_dir / "signals.csv"
    sig_meta = store.read_json("signals_meta.json", {}) or {}
    if sig_path.exists():
        sig = pd.read_csv(sig_path)
        emerging = sig[(sig.get("trend") == "newly_emerging") & sig["signal"]] if "trend" in sig else sig.iloc[0:0]
        signals_note = (f"FAERS data version {sig_meta.get('faers_version')}: {int(sig['signal'].sum())} of "
                        f"{len(sig)} drug-reaction pairs meet the screening rule ({sig_meta.get('signal_rule')}). ")
        if len(emerging):
            names = ", ".join(f"{market.entity_name(r.drug)} / {str(r.reaction).title()}"
                              for r in emerging.head(5).itertuples())
            signals_note += f"Watch-list pairs whose lower bound crossed zero in the last four quarters: {names}. "
        signals_note += ("These are reporting-disproportionality screens on spontaneous reports, not estimates "
                         "of risk." + (" SYNTHETIC background counts (demo)." if sig_meta.get("synthetic") else ""))
    es = store.read_json("eventstudy_status.json", {}) or {}
    if es.get("available"):
        es_note = (f"Event study covers {es.get('n_subject')} subject-company observations "
                   f"({es.get('n_subject_unconfounded')} unconfounded)."
                   + (" Prices are SYNTHETIC demo data; the numbers only demonstrate the mechanics."
                      if es.get("synthetic_prices") else ""))
    else:
        es_note = f"Event study not available: {es.get('reason', 'not run')}."

    items = []
    for lead, members in stories:
        items.append({
            "event_id": lead.event_id, "date": lead.event_date.isoformat(), "title": lead.title,
            "type": lead.classification.event_type.value,
            "importance": lead.importance.score if lead.importance else None,
            "what_changed": lead.summary or lead.title,
            "so_what": so_what(lead, market), "confidence": confidence(lead, members),
            "sources": [{"publisher": m.publisher or m.source_id, "url": m.url, "title": m.title} for m in members],
        })
    summary = (f"{len(week)} items in {len(by_type) and sum(by_type.values())} stories entered the radar between "
               f"{start.isoformat()} and {end.isoformat()}. Most frequent types: "
               + (", ".join(f"{_label(t)} ({n})" for t, n in sorted(by_type.items(), key=lambda kv: -kv[1])[:4])
                  or "none") + ".")
    brief: dict[str, Any] = {
        "market": market.name, "week_start": start.isoformat(), "week_end": end.isoformat(),
        "generated_at": s.now.isoformat(), "summary": summary, "summary_source": "template",
        "items": items, "signals_note": signals_note, "eventstudy_note": es_note, "disclaimer": DISCLAIMER,
    }
    if s.use_llm:
        from .llm import draft_brief_summary

        drafted = draft_brief_summary(brief)
        if drafted:
            brief["summary"], brief["summary_source"] = drafted, "llm"
    return brief


def render_markdown(b: dict[str, Any]) -> str:
    out = [f"# {b['market']} — weekly brief", "",
           f"Week {b['week_start']} to {b['week_end']} · generated {b['generated_at'][:16]}Z", "",
           f"> {b['disclaimer']}", "", "## Summary", "", b["summary"], ""]
    if b["summary_source"] == "llm":
        out += ["_Summary paragraph drafted by an LLM from the items below._", ""]
    out += ["## Top stories", ""]
    if not b["items"]:
        out += ["No in-market events were recorded this week.", ""]
    for i, it in enumerate(b["items"], 1):
        imp = f" · importance {it['importance']:.0f}/100" if it["importance"] is not None else ""
        out += [f"### {i}. {it['title']}", "", f"*{it['date']} · {_label(it['type'])}{imp}*", "",
                f"**What changed.** {it['what_changed']}", "", f"**So what.** {it['so_what']}", "",
                f"**Confidence.** {it['confidence']}", "", "**Sources.**", ""]
        out += [f"- [{src['publisher']}]({src['url']})" for src in it["sources"]]
        out.append("")
    out += ["## Safety signals", "", b["signals_note"], "", "## Market reaction", "", b["eventstudy_note"], ""]
    return "\n".join(out)


def markdown_to_html(md: str) -> str:
    """Minimal Markdown subset renderer (headings, emphasis, links, lists, quotes)."""
    def inline(t: str) -> str:
        t = html.escape(t, quote=False)
        t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
                   lambda m: f'<a href="{html.escape(m.group(2))}" rel="noopener">{m.group(1)}</a>', t)
        t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
        t = re.sub(r"(?<![\w*])[*_]([^*_]+)[*_](?![\w*])", r"<em>\1</em>", t)
        return t

    lines, out, in_list = md.split("\n"), [], False
    for ln in lines:
        if ln.startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{inline(ln[2:])}</li>")
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        m = re.match(r"(#{1,4}) (.*)", ln)
        if m:
            out.append(f"<h{len(m.group(1))}>{inline(m.group(2))}</h{len(m.group(1))}>")
        elif ln.startswith("> "):
            out.append(f"<blockquote>{inline(ln[2:])}</blockquote>")
        elif ln.strip():
            out.append(f"<p>{inline(ln)}</p>")
    if in_list:
        out.append("</ul>")
    return "\n".join(out)


def stage_brief(s: Settings) -> dict[str, Any]:
    store = s.store()
    b = build_brief(s)
    md = render_markdown(b)
    store.write_json("brief.json", b)
    path = store.derived("brief")
    path.mkdir(exist_ok=True)
    (path / f"{b['week_end']}.md").write_text(md, "utf-8")
    (path / "latest.md").write_text(md, "utf-8")
    body = markdown_to_html(md)
    (path / "latest.html").write_text(
        f"<!doctype html><html lang=\"en\"><meta charset=\"utf-8\"><title>{html.escape(b['market'])} weekly brief"
        f"</title><body style=\"max-width:46rem;margin:2rem auto;font:16px/1.5 system-ui,sans-serif\">{body}</body></html>",
        "utf-8")
    return {"week_end": b["week_end"], "items": len(b["items"]), "summary_source": b["summary_source"]}
