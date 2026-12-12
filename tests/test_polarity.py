"""Polarity tests on ILLUSTRATIVE headlines."""

from __future__ import annotations

from event_radar.classify import assign_polarity
from event_radar.schema import Classification
from event_radar.taxonomy import EventType, Polarity

from .helpers import make_event


def pol(title: str, etype: EventType, obesity, linker, summary: str = "") -> dict[str, tuple[str, int]]:
    ev = make_event(title, summary, linker=linker)
    ev.classification = Classification(event_type=etype, confidence=1.0, method="rules")
    return {p.entity_id: (p.role, int(p.polarity)) for p in assign_polarity(ev, obesity)}


def test_head_to_head_good_for_a_bad_for_b(obesity, linker) -> None:
    out = pol("Zepbound beats Wegovy in head-to-head trial", EventType.TRIAL_READOUT_POSITIVE, obesity, linker)
    assert out["tirzepatide"] == ("subject", 1)
    assert out["eli_lilly"][1] == 1
    assert out["semaglutide"] == ("comparator", -1)
    assert out["novo_nordisk"] == ("comparator", -1)


def test_subject_loses_comparison(obesity, linker) -> None:
    out = pol("CagriSema trails Zepbound in weight-loss trial", EventType.TRIAL_READOUT_POSITIVE, obesity, linker)
    assert out["cagrisema"][1] == -1 and out["tirzepatide"][1] == 1


def test_approval_is_competitive_for_mentioned_rival(obesity, linker) -> None:
    out = pol("FDA approves orforglipron", EventType.REGULATORY_APPROVAL, obesity, linker,
              summary="The pill will compete with Novo Nordisk's Wegovy.")
    assert out["orforglipron"] == ("subject", 1)
    assert out["eli_lilly"][1] == 1
    assert out["novo_nordisk"] == ("mentioned", -1)
    assert out["semaglutide"][1] == -1


def test_safety_is_class_wide(obesity, linker) -> None:
    out = pol("FDA warns of pancreatitis risk with Wegovy", EventType.SAFETY_COMMUNICATION, obesity, linker,
              summary="The class also includes Zepbound.")
    assert out["semaglutide"] == ("subject", -1)
    assert out["tirzepatide"][1] == -1


def test_shortage_resolution_hurts_compounders(obesity, linker) -> None:
    out = pol("Wegovy shortage resolved", EventType.SHORTAGE_SUPPLY, obesity, linker,
              summary="Hims & Hers must stop selling compounded copies.")
    assert out["semaglutide"][1] == 1 and out["novo_nordisk"][1] == 1
    assert out["hims_hers"][1] == -1


def test_cue_words_for_undirected_types(obesity, linker) -> None:
    up = pol("Eli Lilly raises full-year guidance on Zepbound demand", EventType.FINANCIAL_GUIDANCE, obesity, linker)
    down = pol("Novo Nordisk cuts outlook as Wegovy sales slump", EventType.FINANCIAL_GUIDANCE, obesity, linker)
    assert up["eli_lilly"][1] == 1 and down["novo_nordisk"][1] == -1


def test_no_entities_no_polarity(obesity, linker) -> None:
    ev = make_event("Local bakery wins award", linker=linker)
    assert assign_polarity(ev, obesity) == []


def test_every_assignment_has_a_basis(obesity, linker) -> None:
    ev = make_event("Zepbound beats Wegovy in head-to-head trial", linker=linker)
    ev.classification = Classification(event_type=EventType.TRIAL_READOUT_POSITIVE, confidence=1, method="rules")
    assert all(p.basis for p in assign_polarity(ev, obesity))
    assert {int(p.polarity) for p in assign_polarity(ev, obesity)} == {int(Polarity.POSITIVE), int(Polarity.NEGATIVE)}
