"""Entity linking: map free text to the drugs and companies of a market config.

Design (deliberately simple and auditable, no ML):

* Every alias is compiled to a regex with explicit alphanumeric boundaries, so
  ``Wegovy`` matches ``Wegovy's`` and ``(Wegovy)`` but not ``Wegovyx``.
* Whitespace/hyphen variation inside an alias is tolerated: ``AMG 133`` also matches
  ``AMG-133`` and ``AMG133``.
* Aliases that are short (<= 4 characters) or contain upper-case letters and digits
  only (tickers, code names such as ``LLY``) are matched case-sensitively.
* *Ambiguous* aliases (``Lilly``, ``Novo``) only count when corroborated: another
  unambiguous market entity or a market context term occurs in the same text.
* Exclusion phrases (``Lilly Pulitzer``, ``Novo Nordisk Foundation``) are masked out
  before matching, so they can never produce a link.
* When spans overlap the longest alias wins (``Novo Nordisk`` beats ``Novo``).
* If a drug is linked but its sponsor is not, the sponsor is added with
  ``via="inferred_sponsor"`` so company-level analytics still see the event.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .market import MarketConfig
from .schema import EntityMention

_BOUNDARY_L = r"(?<![A-Za-z0-9])"
_BOUNDARY_R = r"(?![A-Za-z0-9])"
_CODE_NAME = re.compile(r"[A-Z]{2,5}[\s\-]?\d{2,}[A-Za-z]?")


def _alias_pattern(alias: str) -> str:
    """Regex source for an alias with flexible separators and hard boundaries."""
    tokens = [t for t in re.split(r"[\s\-]+", alias.strip()) if t]
    if _CODE_NAME.fullmatch(alias.strip()):
        # code names: also split letters|digits so "LY3502970" ~ "LY-3502970" ~ "LY 3502970"
        tokens = [t for tok in tokens for t in re.findall(r"[A-Za-z]+|\d+", tok)]
    # Between tokens allow a whitespace run, a hyphen, or nothing ("AMG 133" ~ "AMG133").
    body = r"(?:\s+|-)?".join(re.escape(t) for t in tokens)
    return f"{_BOUNDARY_L}{body}{_BOUNDARY_R}"


def _is_case_sensitive(alias: str) -> bool:
    stripped = re.sub(r"[\s\-]", "", alias)
    if len(stripped) <= 4:
        return True
    return bool(re.fullmatch(r"[A-Z0-9]+", stripped))


@dataclass(frozen=True)
class _Alias:
    entity_id: str
    entity_type: str
    surface: str
    regex: re.Pattern[str]
    ambiguous: bool


@dataclass(frozen=True)
class _Hit:
    start: int
    end: int
    alias: _Alias
    text: str


class EntityLinker:
    """Compile a market's aliases once; link many texts."""

    def __init__(self, market: MarketConfig) -> None:
        self.market = market
        self._aliases: list[_Alias] = []
        self._names: dict[str, str] = {}
        self._types: dict[str, str] = {}

        for c in market.companies:
            self._names[c.id] = c.name
            self._types[c.id] = "company"
            for a in _unique([c.name, *c.aliases]):
                self._add(c.id, "company", a, ambiguous=False)
            for a in _unique(c.ambiguous_aliases):
                self._add(c.id, "company", a, ambiguous=True)
        for d in market.drugs:
            self._names[d.id] = d.display_name
            self._types[d.id] = "drug"
            names = [*([d.inn] if d.inn else []), *d.brands, *d.code_names, *d.aliases]
            for a in _unique(names):
                self._add(d.id, "drug", a, ambiguous=False)
            for a in _unique(d.ambiguous_aliases):
                self._add(d.id, "drug", a, ambiguous=True)

        self._exclusions = [
            re.compile(_alias_pattern(t), re.IGNORECASE) for t in market.exclusion_terms if t.strip()
        ]
        self._keywords = [re.compile(_alias_pattern(t), re.IGNORECASE) for t in _unique(market.keywords)]
        ctx = [*market.context_terms, *market.keywords]
        self._context = [re.compile(_alias_pattern(t), re.IGNORECASE) for t in _unique(ctx)]

    def _add(self, eid: str, etype: str, surface: str, *, ambiguous: bool) -> None:
        flags = 0 if _is_case_sensitive(surface) else re.IGNORECASE
        self._aliases.append(
            _Alias(eid, etype, surface, re.compile(_alias_pattern(surface), flags), ambiguous)
        )

    # ------------------------------------------------------------------ public API

    def mask_exclusions(self, text: str) -> str:
        """Replace exclusion phrases with spaces (offset-preserving)."""
        for rx in self._exclusions:
            text = rx.sub(lambda m: " " * len(m.group(0)), text)
        return text

    def has_context(self, text: str) -> bool:
        """True if any market keyword/context term occurs in ``text``."""
        return any(rx.search(text) for rx in self._context)

    def link(self, title: str, body: str = "", *, infer_sponsor: bool = True) -> list[EntityMention]:
        """Link entities in ``title`` and ``body``; returns mentions sorted by salience."""
        sep = " \n "
        text = self.mask_exclusions(f"{title}{sep}{body}")
        title_len = len(title)

        hits = self._resolve_overlaps(self._find_all(text))
        strong_ids = {h.alias.entity_id for h in hits if not h.alias.ambiguous}
        corroborated = bool(strong_ids) or self.has_context(text)

        by_entity: dict[str, EntityMention] = {}
        for h in hits:
            a = h.alias
            if a.ambiguous and not (corroborated or a.entity_id in strong_ids):
                continue
            m = by_entity.get(a.entity_id)
            in_title = h.start < title_len
            if m is None:
                by_entity[a.entity_id] = EntityMention(
                    entity_id=a.entity_id,
                    entity_type=a.entity_type,  # type: ignore[arg-type]
                    name=self._names[a.entity_id],
                    matched=[h.text],
                    in_title=in_title,
                    count=1,
                )
            else:
                m.count += 1
                m.in_title = m.in_title or in_title
                if h.text not in m.matched:
                    m.matched.append(h.text)

        if infer_sponsor:
            for d in self.market.drugs:
                if d.id in by_entity and d.sponsor not in by_entity:
                    by_entity[d.sponsor] = EntityMention(
                        entity_id=d.sponsor,
                        entity_type="company",
                        name=self._names[d.sponsor],
                        matched=[],
                        in_title=False,
                        count=0,
                        via="inferred_sponsor",
                    )
        return sorted(
            by_entity.values(), key=lambda m: (not m.in_title, -m.count, m.entity_id)
        )

    def structured(self, entity_ids: list[str]) -> list[EntityMention]:
        """Mentions for entity ids asserted by a structured source field."""
        return [
            EntityMention(
                entity_id=e,
                entity_type=self._types[e],  # type: ignore[arg-type]
                name=self._names[e],
                via="structured",
                count=0,
            )
            for e in entity_ids
            if e in self._names
        ]

    def is_relevant(self, title: str, body: str = "") -> bool:
        """In-market test for keyword-searched and general-interest sources.

        True if the text names a market drug, or contains a market keyword, or names a
        market company together with a context term. A company name alone is not
        enough (diversified companies publish mostly about other therapy areas), and a
        context term alone ("diabetes") is not enough either.
        """
        text = self.mask_exclusions(f"{title} \n {body}")
        hits = [h for h in self._find_all(text) if not h.alias.ambiguous]
        if any(h.alias.entity_type == "drug" for h in hits):
            return True
        if any(rx.search(text) for rx in self._keywords):
            return True
        return bool(hits) and self.has_context(text)

    def resolve_name(self, name: str) -> str | None:
        """Map an exact name (e.g. a registry sponsor or generic name) to an entity id."""
        mentions = self.link(name, infer_sponsor=False)
        return mentions[0].entity_id if mentions else None

    # ------------------------------------------------------------------ internals

    def _find_all(self, text: str) -> list[_Hit]:
        hits: list[_Hit] = []
        for a in self._aliases:
            for m in a.regex.finditer(text):
                hits.append(_Hit(m.start(), m.end(), a, m.group(0)))
        return hits

    @staticmethod
    def _resolve_overlaps(hits: list[_Hit]) -> list[_Hit]:
        """Greedy longest-match: keep the longest span, drop anything overlapping it."""
        chosen: list[_Hit] = []
        for h in sorted(hits, key=lambda h: (-(h.end - h.start), h.alias.ambiguous, h.start)):
            if all(h.end <= c.start or h.start >= c.end for c in chosen):
                chosen.append(h)
        return sorted(chosen, key=lambda h: h.start)


def _unique(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for it in items:
        key = it.strip().casefold()
        if key and key not in seen:
            seen.add(key)
            out.append(it.strip())
    return out


def merge_mentions(*groups: list[EntityMention]) -> list[EntityMention]:
    """Union mention lists; text evidence wins over structured, structured over inferred."""
    rank = {"text": 0, "structured": 1, "inferred_sponsor": 2}
    out: dict[str, EntityMention] = {}
    for g in groups:
        for m in g:
            cur = out.get(m.entity_id)
            if cur is None or rank[m.via] < rank[cur.via]:
                out[m.entity_id] = m
    return sorted(out.values(), key=lambda m: (not m.in_title, rank[m.via], -m.count, m.entity_id))
