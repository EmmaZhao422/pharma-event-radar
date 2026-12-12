"""Optional LLM hook (Anthropic Messages API). **Off by default.**

Enabled only with ``radar ... --llm`` *and* ``ANTHROPIC_API_KEY`` in the environment.
The default pipeline never imports this module's network path. Two uses:

1. **Adjudication** of low-confidence event types: events whose rule/model confidence
   is below a threshold are sent with the taxonomy and the top candidate labels; the
   answer replaces the label only if it is a valid taxonomy value.
2. **Brief summary**: one paragraph drafted strictly from the brief's own items.

Cost guard: hard caps on calls and on estimated spend per run (``RADAR_LLM_MAX_CALLS``,
``RADAR_LLM_MAX_USD``). The estimate uses the per-million-token prices you configure
(``RADAR_LLM_USD_PER_MTOK_IN`` / ``_OUT``); defaults are deliberately pessimistic.
Check the model id and current prices before enabling: both change.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from importlib import resources
from typing import Any

import requests

from .market import MarketConfig
from .schema import Event
from .taxonomy import EVENT_TYPES, EventType

API_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_MODEL = "claude-haiku-4-5"  # verify against Anthropic's current model list before use


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class CostGuard:
    max_calls: int = 50
    max_usd: float = 0.50
    usd_per_mtok_in: float = 5.0
    usd_per_mtok_out: float = 25.0
    calls: int = 0
    spent_usd: float = 0.0

    @classmethod
    def from_env(cls) -> CostGuard:
        e = os.environ
        return cls(max_calls=int(e.get("RADAR_LLM_MAX_CALLS", 50)), max_usd=float(e.get("RADAR_LLM_MAX_USD", 0.5)),
                   usd_per_mtok_in=float(e.get("RADAR_LLM_USD_PER_MTOK_IN", 5.0)),
                   usd_per_mtok_out=float(e.get("RADAR_LLM_USD_PER_MTOK_OUT", 25.0)))

    def estimate(self, prompt_chars: int, max_tokens: int) -> float:
        return (prompt_chars / 3.0) / 1e6 * self.usd_per_mtok_in + max_tokens / 1e6 * self.usd_per_mtok_out

    def check(self, prompt_chars: int, max_tokens: int) -> None:
        if self.calls + 1 > self.max_calls:
            raise BudgetExceeded(f"call cap reached ({self.max_calls})")
        if self.spent_usd + self.estimate(prompt_chars, max_tokens) > self.max_usd:
            raise BudgetExceeded(f"spend cap reached (${self.max_usd:.2f})")

    def record(self, usage: dict[str, Any], prompt_chars: int, max_tokens: int) -> None:
        self.calls += 1
        if usage.get("input_tokens") is not None:
            self.spent_usd += (usage["input_tokens"] / 1e6 * self.usd_per_mtok_in
                               + usage.get("output_tokens", 0) / 1e6 * self.usd_per_mtok_out)
        else:
            self.spent_usd += self.estimate(prompt_chars, max_tokens)


@dataclass
class LlmClient:
    api_key: str
    model: str = DEFAULT_MODEL
    guard: CostGuard = field(default_factory=CostGuard)
    session: Any = None
    timeout: float = 60.0

    @classmethod
    def from_env(cls) -> LlmClient | None:
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            return None
        return cls(api_key=key, model=os.environ.get("RADAR_LLM_MODEL", DEFAULT_MODEL), guard=CostGuard.from_env())

    def complete(self, prompt: str, *, max_tokens: int = 200, system: str | None = None) -> str:
        self.guard.check(len(prompt) + len(system or ""), max_tokens)
        body: dict[str, Any] = {"model": self.model, "max_tokens": max_tokens,
                                "messages": [{"role": "user", "content": prompt}]}
        if system:
            body["system"] = system
        sess = self.session or requests
        r = sess.post(API_URL, json=body, timeout=self.timeout, headers={
            "x-api-key": self.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        if r.status_code != 200:
            raise RuntimeError(f"LLM API HTTP {r.status_code}: {r.text[:200]}")
        data = r.json()
        self.guard.record(data.get("usage") or {}, len(prompt), max_tokens)
        return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text").strip()


def load_prompt(name: str) -> str:
    return resources.files("event_radar.prompts").joinpath(name).read_text("utf-8")


def adjudicate_events(events: list[Event], market: MarketConfig, *, client: LlmClient | None = None,
                      threshold: float = 0.6) -> dict[str, Any]:
    """Ask the LLM to pick a type for low-confidence events. Returns a small report."""
    client = client or LlmClient.from_env()
    report: dict[str, Any] = {"enabled": client is not None, "asked": 0, "changed": 0, "stopped": None}
    if client is None:
        return report
    template = load_prompt("classify_adjudicate.txt")
    for ev in events:
        c = ev.classification
        if c.method == "structured" or c.confidence >= threshold or not ev.is_canonical:
            continue
        prompt = template.format(taxonomy="\n".join(f"- {t}" for t in EVENT_TYPES), market=market.name,
                                 title=ev.title, summary=ev.summary[:600],
                                 candidates=json.dumps({**c.model_probs, **dict.fromkeys(c.rule_votes.values(), "rule vote")}))
        try:
            answer = client.complete(prompt, max_tokens=20)
        except BudgetExceeded as exc:
            report["stopped"] = str(exc)
            break
        report["asked"] += 1
        label = answer.strip().strip("`\"' .").lower()
        if label in EVENT_TYPES:
            if label != c.event_type.value:
                report["changed"] += 1
            c.event_type, c.method, c.confidence = EventType(label), "llm", 0.75
    report["spent_usd_estimate"] = round(client.guard.spent_usd, 4)
    return report


def draft_brief_summary(brief: dict[str, Any], *, client: LlmClient | None = None) -> str | None:
    client = client or LlmClient.from_env()
    if client is None:
        return None
    facts = [{"date": it["date"], "type": it["type"], "title": it["title"], "so_what": it["so_what"]}
             for it in brief["items"][:10]]
    prompt = load_prompt("brief_summary.txt").format(market=brief["market"], week_start=brief["week_start"],
                                                     week_end=brief["week_end"], facts=json.dumps(facts, indent=1))
    try:
        return client.complete(prompt, max_tokens=300) or None
    except (BudgetExceeded, RuntimeError, requests.RequestException):
        return None
