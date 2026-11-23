"""Tests for unit and currency normalization (V08, V02 reference data)."""

import pytest

from omniaudit.documents.validation import ISO_4217_CODES, UNIT_CODES, normalize_unit

ALIASES = {
    "PCE": ["PCE", "pce", "pc", "pcs", "piece", "pièce", "pièces", "u", "unite", "unité", "unités"],
    "KG": ["KG", "kg", "kgs", "kilo", "kilogramme", "kilogrammes"],
    "L": ["L", "l", "litre", "litres", "lt"],
    "M": ["M", "m", "metre", "mètre", "mètres"],
    "BOX": ["BOX", "box", "boite", "boîte", "boîtes", "carton", "cartons"],
    "PAL": ["PAL", "pal", "palette", "palettes"],
    "H": ["H", "h", "heure", "heures", "hr"],
    "OTHER": ["OTHER", "other"],
}


@pytest.mark.parametrize(
    ("code", "alias"), [(code, a) for code, items in ALIASES.items() for a in items]
)
def test_every_alias_maps_to_its_code(code: str, alias: str) -> None:
    assert normalize_unit(alias) == code


@pytest.mark.parametrize(
    ("text", "code"),
    [(" Pièces ", "PCE"), ("KILOGRAMME", "KG"), ("\tMÈTRES\n", "M"), ("Boîte", "BOX")],
)
def test_case_accents_and_spaces_are_ignored(text: str, code: str) -> None:
    assert normalize_unit(text) == code


@pytest.mark.parametrize("text", ["ml", "t", "m2", "m3", "xyz", "", "   "])
def test_ambiguous_or_unknown_tokens_give_other(text: str) -> None:
    assert normalize_unit(text) == "OTHER"


def test_unit_codes_constant() -> None:
    assert frozenset({"PCE", "KG", "L", "M", "BOX", "PAL", "H", "OTHER"}) == UNIT_CODES
    assert set(ALIASES) == set(UNIT_CODES)


def test_normalize_unit_is_idempotent() -> None:
    for code in UNIT_CODES:
        assert normalize_unit(code) == code


@pytest.mark.parametrize(
    "code", ["MAD", "EUR", "USD", "GBP", "CHF", "CAD", "JPY", "CNY", "XOF", "DZD", "TND", "AED"]
)
def test_iso_4217_contains_required_codes(code: str) -> None:
    assert code in ISO_4217_CODES


def test_iso_4217_contains_sar() -> None:
    assert "SAR" in ISO_4217_CODES


@pytest.mark.parametrize("text", ["mad", "MAD ", "DH", "€", "XXX1", ""])
def test_iso_4217_rejects_non_codes(text: str) -> None:
    assert text not in ISO_4217_CODES
