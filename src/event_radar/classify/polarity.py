"""Entity-relative polarity: the same event can be good for A and bad for B.

Rule-based and fully explained: every assignment carries a ``basis`` string naming the
rule that produced it. Steps:

1. **Roles.** Entities in the title are subjects; a head-to-head pattern
   (``X beats Y``, ``X vs Y``) turns the entity after the comparator word into a
   ``comparator``. If no entity is in the title, the most-mentioned one is the subject.
2. **Subject polarity.** From the event type's default (:data:`SUBJECT_POLARITY`);
   for types without a fixed direction, from directional cue words.
3. **Other entities.** Same-sponsor entities inherit the subject polarity. Rivals get
   the subject polarity multiplied by the type's rival transmission
   (:data:`RIVAL_TRANSMISSION`): -1 competitive, +1 class-wide, 0 none.
4. **Channel rule.** For supply events, compounders/telehealth sellers move opposite
   to branded sponsors (a shortage ending is good for the brand, bad for compounders).
"""

from __future__ import annotations

import re

from ..market import MarketConfig
from ..schema import EntityPolarity, Event
from ..taxonomy import RIVAL_TRANSMISSION, SUBJECT_POLARITY, EventType, Polarity

_COMPARATOR = re.compile(
    r"\b(beats?|tops?|outperform(s|ed)?|bests?|edges?|superior to|better than|more effective than|"
    r"versus|vs\.?|compared (with|to)|head-to-head (with|against)|over|against|trails?|lags?|inferior to|loses? to)\b",
    re.IGNORECASE,
)
_SUBJECT_LOSES = re.compile(r"\b(trails?|lags?|inferior to|loses? to|worse than)\b", re.IGNORECASE)

_POS = re.compile(
    r"\b(rais(es|ed|ing)|lifts?|boosts?|beats?|tops?|expand(s|ed|ing)?|expansion|wins?|won|gains?|secur(es|ed)|"
    r"resolv(es|ed)|eases?|ends? shortage|no longer in shortage|back in stock|cover(s|ed|age) (expand|begin)\w*|"
    r"will cover|to cover|adds? coverage|recommend(s|ed)|dismiss(es|ed)|prevails?|upheld|record|surge[sd]?|soars?|"
    r"jump(s|ed)?|strong|initiat(es|ed)|start(s|ed)|begins?|complet(es|ed)|new indication|favou?rable)\b",
    re.IGNORECASE,
)
_NEG = re.compile(
    r"\b(cuts?|lower(s|ed|ing)?|slash(es|ed)?|reduc(es|ed|ing)|miss(es|ed)|warn(s|ed|ing)?|drop(s|ped)?|"
    r"exclud(es|ed)|restrict(s|ed|ion)?|den(y|ies|ied)|delay(s|ed)?|halt(s|ed)?|suspend(s|ed)|terminat(es|ed)|"
    r"withdraw(s|n)?|shortage|short supply|limited|loses?|lost|fall(s|ing)?|fell|slump(s|ed)?|plunge[sd]?|"
    r"sinks?|weak|layoffs?|job cuts|boxed warning|risk|negotiat\w+|price cap|tariffs?)\b",
    re.IGNORECASE,
)
_SHORTAGE_RESOLVED = re.compile(
    r"\b(resolv(es|ed)|end(s|ed)|over|removed? from|no longer|back in stock|available again|eases?)\b", re.IGNORECASE
)


def _cue_polarity(text: str) -> tuple[Polarity, str]:
    pos, neg = len(_POS.findall(text)), len(_NEG.findall(text))
    if pos > neg:
        return Polarity.POSITIVE, f"cue words (+{pos}/-{neg})"
    if neg > pos:
        return Polarity.NEGATIVE, f"cue words (+{pos}/-{neg})"
    return Polarity.NEUTRAL, "no directional cue"


def _owner(market: MarketConfig, entity_id: str) -> str | None:
    """Company that an entity belongs to (the company itself, or a drug's sponsor)."""
    for c in market.companies:
        if c.id == entity_id:
            return c.id
    for d in market.drugs:
        if d.id == entity_id:
            return d.sponsor
    return None


def assign_polarity(ev: Event, market: MarketConfig) -> list[EntityPolarity]:
    """Polarity of ``ev`` for each linked entity."""
    if not ev.entities:
        return []
    etype = ev.classification.event_type
    title = ev.title

    # ---- 1. roles
    positions: dict[str, int] = {}
    for m in ev.entities:
        idxs = [title.lower().find(s.lower()) for s in m.matched if s]
        idxs = [i for i in idxs if i >= 0]
        if idxs:
            positions[m.entity_id] = min(idxs)
    comp = _COMPARATOR.search(title)
    subjects: set[str] = set()
    comparators: set[str] = set()
    if positions:
        if comp and any(p < comp.start() for p in positions.values()) and any(
            p > comp.start() for p in positions.values()
        ):
            subjects = {e for e, p in positions.items() if p < comp.start()}
            comparators = {e for e, p in positions.items() if p > comp.start()}
        else:
            subjects = set(positions)
    if not subjects:
        if ev.structured_entities:
            subjects = set(ev.structured_entities) & ev.entity_ids
        if not subjects:
            real = [m for m in ev.entities if m.via != "inferred_sponsor"] or ev.entities
            subjects = {max(real, key=lambda m: m.count).entity_id}
    subject_owners = {_owner(market, s) for s in subjects}
    comparator_owners = {_owner(market, c) for c in comparators} - subject_owners

    # ---- 2. subject polarity
    default = SUBJECT_POLARITY.get(etype)
    if etype == EventType.SHORTAGE_SUPPLY:
        if _SHORTAGE_RESOLVED.search(ev.text):
            subj_pol, basis = Polarity.POSITIVE, "supply constraint resolved"
        else:
            subj_pol, basis = Polarity.NEGATIVE, "supply constraint"
    elif default is not None:
        subj_pol, basis = default, f"type default for {etype.value}"
    else:
        subj_pol, basis = _cue_polarity(ev.text)
    if ev.extra.get("generic_entry"):
        subj_pol, basis = Polarity.NEGATIVE, "generic entry: negative for the originator"
    if comp and comparators and _SUBJECT_LOSES.search(comp.group(0)) and subj_pol != Polarity.NEUTRAL:
        subj_pol, basis = Polarity(-int(subj_pol)), basis + "; subject loses comparison"

    transmission = RIVAL_TRANSMISSION.get(etype, 0)
    out: list[EntityPolarity] = []
    for m in ev.entities:
        eid = m.entity_id
        owner = _owner(market, eid)
        role_co = market.company(owner).role if owner else "other"
        if eid in subjects or (owner in subject_owners and eid not in comparators):
            role = "subject" if eid in subjects else "mentioned"
            pol, why = subj_pol, basis if eid in subjects else basis + " (same sponsor as subject)"
        elif eid in comparators or owner in comparator_owners:
            pol = Polarity(-int(subj_pol))
            role, why = "comparator", "head-to-head comparator: opposite of subject"
        else:
            role = "mentioned"
            pol = Polarity(int(subj_pol) * transmission)
            why = {-1: "rival: competitive transmission", 1: "rival: class-wide transmission",
                   0: "rival: no systematic spillover assumed"}[transmission]
        if (etype == EventType.SHORTAGE_SUPPLY and role_co == "compounder_telehealth"
                and not any(market.company(o).role == "compounder_telehealth" for o in subject_owners if o)):
            pol, why = Polarity(-int(subj_pol)), "compounder/telehealth channel moves opposite to brand supply"
        out.append(EntityPolarity(entity_id=eid, role=role, polarity=pol, basis=why))  # type: ignore[arg-type]
    return out
