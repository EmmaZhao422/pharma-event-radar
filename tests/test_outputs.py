"""Brief, LLM hook (mocked, no network), and JSON cleaning."""

from __future__ import annotations

import json
import math

import pytest

from event_radar import llm
from event_radar.brief import markdown_to_html, render_markdown
from event_radar.classify import classify_events
from event_radar.site.builder import clean, event_record

from .helpers import make_event


def test_clean_makes_strict_json() -> None:
    import numpy as np

    out = clean({"a": float("nan"), "b": [np.float64(1.5), np.int64(2), float("inf")], "c": {"d": None}})
    assert out == {"a": None, "b": [1.5, 2, None], "c": {"d": None}}
    json.dumps(out, allow_nan=False)


def test_event_record_contract(obesity, linker) -> None:
    ev = make_event("Zepbound beats Wegovy in head-to-head trial", linker=linker)
    classify_events([ev], obesity, run_cv=False)
    rec = event_record(ev)
    assert {"id", "date", "title", "summary", "url", "publisher", "source_id", "tier", "tier_label", "type",
            "type_confidence", "type_method", "entities", "polarity", "cluster_id", "is_canonical",
            "cluster_size", "importance", "importance_components", "synthetic"} <= set(rec)
    assert {p["polarity"] for p in rec["polarity"]} == {1, -1}
    json.dumps(clean(rec), allow_nan=False)


BRIEF = {
    "market": "Obesity", "week_start": "2026-12-05", "week_end": "2026-12-12", "generated_at": "2026-12-12T09:30:00",
    "summary": "3 items.", "summary_source": "template", "disclaimer": "Not advice.",
    "signals_note": "n/a", "eventstudy_note": "n/a",
    "items": [{"event_id": "e1", "date": "2026-12-11", "title": "FDA approves <b>Foundayo</b>", "type": "regulatory_approval",
               "importance": 81.0, "what_changed": "Approved.", "so_what": "positive for Eli Lilly.",
               "confidence": "rules.", "sources": [{"publisher": "FDA", "url": "https://www.fda.gov/x", "title": "t"}]}],
}


def test_brief_markdown_has_the_four_sections_and_html_is_escaped() -> None:
    md = render_markdown(BRIEF)
    for part in ("**What changed.**", "**So what.**", "**Confidence.**", "**Sources.**", "[FDA](https://www.fda.gov/x)"):
        assert part in md
    html = markdown_to_html(md)
    assert "<h1>" in html and '<a href="https://www.fda.gov/x"' in html
    assert "<b>Foundayo</b>" not in html and "&lt;b&gt;Foundayo&lt;/b&gt;" in html


class FakeLlmSession:
    def __init__(self, text: str):
        self.text, self.calls = text, []

    def post(self, url, json=None, timeout=None, headers=None):
        self.calls.append((url, json, headers))

        class R:
            status_code = 200

            def json(_self):
                return {"content": [{"type": "text", "text": self.text}], "usage": {"input_tokens": 400, "output_tokens": 5}}

        return R()


def test_llm_is_off_without_key(monkeypatch, obesity) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert llm.LlmClient.from_env() is None
    assert llm.adjudicate_events([], obesity) == {"enabled": False, "asked": 0, "changed": 0, "stopped": None}
    assert llm.draft_brief_summary(BRIEF) is None


def test_llm_adjudication_with_mocked_api_and_cost_guard(obesity, linker) -> None:
    ev = make_event("Zxqv plumbus announcement about obesity", linker=linker)
    classify_events([ev], obesity, run_cv=False)
    assert ev.classification.method == "none"
    sess = FakeLlmSession("pricing_access_policy")
    client = llm.LlmClient(api_key="test-key", session=sess, guard=llm.CostGuard(max_calls=1, max_usd=1.0))
    rep = llm.adjudicate_events([ev, make_event("Another unknown item", linker=linker)], obesity, client=client)
    assert ev.classification.event_type.value == "pricing_access_policy" and ev.classification.method == "llm"
    assert rep["asked"] == 1 and rep["stopped"] and "call cap" in rep["stopped"]
    url, body, headers = sess.calls[0]
    assert url == llm.API_URL and headers["x-api-key"] == "test-key" and "Allowed event types" in body["messages"][0]["content"]
    assert client.guard.spent_usd == pytest.approx(400 / 1e6 * 5.0 + 5 / 1e6 * 25.0)


def test_llm_invalid_answer_is_ignored_and_budget_blocks(obesity, linker) -> None:
    ev = make_event("Zxqv plumbus announcement about obesity", linker=linker)
    classify_events([ev], obesity, run_cv=False)
    client = llm.LlmClient(api_key="k", session=FakeLlmSession("definitely not a label"))
    llm.adjudicate_events([ev], obesity, client=client)
    assert ev.classification.method == "none"
    guard = llm.CostGuard(max_usd=0.0)
    with pytest.raises(llm.BudgetExceeded):
        guard.check(1000, 100)
    assert math.isclose(guard.estimate(3_000_000, 0), 5.0)
    assert "{title}" in llm.load_prompt("classify_adjudicate.txt") and "{facts}" in llm.load_prompt("brief_summary.txt")
