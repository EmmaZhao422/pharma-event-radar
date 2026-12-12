from __future__ import annotations

import pytest

from event_radar.entities import EntityLinker, merge_mentions
from event_radar.market import MarketConfig, load_market


def ids(mentions) -> set[str]:
    return {m.entity_id for m in mentions}


def test_brand_links_to_molecule_and_infers_sponsor(linker: EntityLinker) -> None:
    ms = linker.link("FDA approves Wegovy pill")
    assert ids(ms) == {"semaglutide", "novo_nordisk"}
    sponsor = next(m for m in ms if m.entity_id == "novo_nordisk")
    assert sponsor.via == "inferred_sponsor"
    drug = next(m for m in ms if m.entity_id == "semaglutide")
    assert drug.in_title and drug.matched == ["Wegovy"]


def test_no_sponsor_inference_when_disabled(linker: EntityLinker) -> None:
    assert ids(linker.link("Zepbound price cut", infer_sponsor=False)) == {"tirzepatide"}


@pytest.mark.parametrize("text", ["Wegovy's label", "(Wegovy)", "wegovy,", "WEGOVY®"])
def test_word_boundaries_positive(linker: EntityLinker, text: str) -> None:
    assert "semaglutide" in ids(linker.link(text))


@pytest.mark.parametrize("text", ["Wegovyx", "preOzempic", "semaglutides2"])
def test_word_boundaries_negative(linker: EntityLinker, text: str) -> None:
    assert "semaglutide" not in ids(linker.link(text))


@pytest.mark.parametrize("text", ["AMG 133 data", "AMG-133 data", "AMG133 data", "MariTide data"])
def test_code_name_separator_variants(linker: EntityLinker, text: str) -> None:
    assert "maritide" in ids(linker.link(text))


@pytest.mark.parametrize("text", ["LY3502970", "LY-3502970", "LY 3502970"])
def test_code_name_letter_digit_split(linker: EntityLinker, text: str) -> None:
    assert "orforglipron" in ids(linker.link(text))


def test_ambiguous_alias_needs_corroboration(linker: EntityLinker) -> None:
    # "Lilly" alone, no market context -> no link
    assert ids(linker.link("Lilly wins best in show at county fair")) == set()
    # with a market context term -> linked
    assert "eli_lilly" in ids(linker.link("Lilly's obesity pill clears key trial"))
    # with another unambiguous market entity -> linked
    assert "eli_lilly" in ids(linker.link("Lilly says Zepbound supply is improving"))


def test_exclusion_phrases_never_link(linker: EntityLinker) -> None:
    ms = linker.link("Lilly Pulitzer launches obesity awareness scarf")
    assert "eli_lilly" not in ids(ms)
    ms = linker.link("Novo Nordisk Foundation funds obesity research centre")
    assert "novo_nordisk" not in ids(ms)


def test_longest_match_wins(linker: EntityLinker) -> None:
    ms = linker.link("Novo Nordisk cuts Wegovy price")
    novo = next(m for m in ms if m.entity_id == "novo_nordisk")
    assert novo.matched == ["Novo Nordisk"]
    assert novo.count == 1  # the ambiguous "Novo" inside the span is not double counted


def test_ticker_is_case_sensitive(linker: EntityLinker) -> None:
    assert "eli_lilly" in ids(linker.link("LLY shares rise on obesity data"))
    assert "eli_lilly" not in ids(linker.link("lly lowercase noise about obesity"))


def test_combination_product_distinct_from_components(linker: EntityLinker) -> None:
    ms = linker.link("CagriSema misses expectations in REDEFINE 1")
    assert "cagrisema" in ids(ms)
    assert "semaglutide" not in ids(ms)


def test_good_for_a_bad_for_b_text_links_both(linker: EntityLinker) -> None:
    ms = linker.link("Zepbound beats Wegovy in head-to-head trial", "Eli Lilly said tirzepatide...")
    assert {"tirzepatide", "semaglutide", "eli_lilly", "novo_nordisk"} <= ids(ms)
    assert ms[0].in_title


def test_relevance_filter(linker: EntityLinker) -> None:
    assert linker.is_relevant("New GLP-1 coverage rules for Medicare")
    assert linker.is_relevant("Retatrutide phase 3 result")
    assert not linker.is_relevant("Local bakery wins award")
    assert not linker.is_relevant("Lilly Pulitzer summer collection")


def test_resolve_name_and_structured(linker: EntityLinker) -> None:
    assert linker.resolve_name("Eli Lilly and Company") == "eli_lilly"
    assert linker.resolve_name("Novo Nordisk A/S") == "novo_nordisk"
    assert linker.resolve_name("Acme Pharma") is None
    st = linker.structured(["eli_lilly", "nope"])
    assert [m.entity_id for m in st] == ["eli_lilly"] and st[0].via == "structured"


def test_merge_prefers_text_evidence(linker: EntityLinker) -> None:
    text = linker.link("Eli Lilly files orforglipron")
    merged = merge_mentions(linker.structured(["eli_lilly", "amgen"]), text)
    by = {m.entity_id: m for m in merged}
    assert by["eli_lilly"].via == "text" and by["amgen"].via == "structured"


def test_second_market_is_independent(alzheimers: MarketConfig) -> None:
    lk = EntityLinker(alzheimers)
    ms = lk.link("FDA approves Kisunla label update", "donanemab titration")
    assert ids(ms) == {"donanemab", "eli_lilly"}
    assert ids(lk.link("Wegovy price cut")) == set()


def test_market_validation_rejects_unknown_sponsor(tmp_path) -> None:
    p = tmp_path / "bad.yaml"
    p.write_text(
        "id: x\nname: X\ncompanies: [{id: a, name: A}]\ndrugs: [{id: d, inn: dd, sponsor: zzz}]\n"
    )
    with pytest.raises(ValueError, match="unknown company"):
        load_market(p)


def test_market_helpers(obesity: MarketConfig) -> None:
    assert obesity.company("eli_lilly").event_study_listing.symbol == "LLY"
    assert {d.id for d in obesity.drugs_of("novo_nordisk")} >= {"semaglutide", "cagrisema"}
    assert "eli_lilly" not in {c.id for c in obesity.rivals_of("eli_lilly")}
    assert obesity.entity_name("semaglutide") == "semaglutide"
