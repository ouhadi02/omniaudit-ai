"""Tests for Evidence, ExtractedField, normalize_party_name and Party."""

import datetime as dt
import json
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError

from omniaudit.shared.schemas import (
    UNCERTAIN_THRESHOLD,
    DecimalValue,
    Evidence,
    ExtractedField,
    Party,
    normalize_party_name,
)

DOC_ID = UUID("8f14e45f-ceea-4b6a-9d1c-0a1b2c3d4e5f")


def _field(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "value": "X",
        "raw_text": "X",
        "confidence": "0.95",
        "status": "ok",
        "evidence": None,
    }
    return base | overrides


# --- Evidence -------------------------------------------------------------------------


def _evidence(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "document_id": str(DOC_ID),
        "page": 1,
        "bbox": [1.0, 2.0, 3.0, 4.0],
        "source": "native_text",
    }
    return base | overrides


def test_evidence_valid_cases() -> None:
    """Native text with bbox, OCR without bbox and structured import are accepted."""
    Evidence.model_validate(_evidence())
    Evidence.model_validate(_evidence(source="ocr", bbox=None))
    Evidence.model_validate(
        _evidence(source="structured_import", page=None, bbox=None, locator="line:12")
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"source": "structured_import", "page": 1, "bbox": None, "locator": "line:1"},
        {"source": "structured_import", "page": None, "bbox": [1, 2, 3, 4], "locator": "line:1"},
        {"source": "structured_import", "page": None, "bbox": None},
        {"source": "structured_import", "page": None, "bbox": None, "locator": ""},
        {"bbox": [1.0, 2.0, 3.0]},
        {"bbox": [-1.0, 2.0, 3.0, 4.0]},
        {"bbox": [5.0, 2.0, 3.0, 4.0]},
        {"bbox": [1.0, 5.0, 3.0, 4.0]},
        {"page": None},
        {"source": "ocr", "page": None},
        {"page": 0},
        {"document_id": "00000000-0000-0000-0000-000000000000"},
    ],
)
def test_evidence_rejects_inconsistent_data(overrides: dict[str, Any]) -> None:
    """Each broken evidence rule raises a ValidationError."""
    with pytest.raises(ValidationError):
        Evidence.model_validate(_evidence(**overrides))


# --- ExtractedField -------------------------------------------------------------------


@pytest.mark.parametrize(
    "data",
    [
        _field(),
        _field(status="uncertain", confidence="0.50"),
        _field(status="missing", value=None, raw_text=None, confidence="0"),
        _field(status="invalid", value=None, confidence="0.3"),
        _field(status="invalid", confidence="0.3"),
        _field(confidence="0.80"),
    ],
)
def test_field_accepts_consistent_data(data: dict[str, Any]) -> None:
    """Consistent value/status/confidence combinations are accepted."""
    ExtractedField[str].model_validate(data)


@pytest.mark.parametrize(
    "data",
    [
        _field(status="missing"),
        _field(status="missing", value=None, confidence="0.10"),
        _field(status="ok", value=None),
        _field(status="uncertain", value=None, confidence="0.5"),
        _field(confidence="0.79"),
        _field(confidence="1.01"),
        _field(confidence="-0.1"),
        _field(status="unknown"),
    ],
)
def test_field_rejects_inconsistent_data(data: dict[str, Any]) -> None:
    """Each broken consistency rule raises a ValidationError."""
    with pytest.raises(ValidationError):
        ExtractedField[str].model_validate(data)


@pytest.mark.parametrize("key", ["value", "raw_text", "confidence", "status", "evidence"])
def test_field_requires_every_key(key: str) -> None:
    """All five keys are required in input."""
    data = _field()
    del data[key]
    with pytest.raises(ValidationError):
        ExtractedField[str].model_validate(data)


def test_field_rejects_unknown_key() -> None:
    """Unknown keys are refused."""
    with pytest.raises(ValidationError):
        ExtractedField[str].model_validate(_field(extra=1))


def test_field_missing_helper() -> None:
    """``missing()`` builds a valid missing field."""
    field = ExtractedField[DecimalValue].missing()
    assert field.status == "missing"
    assert field.value is None
    assert field.raw_text is None
    assert field.evidence is None
    assert field.confidence == 0


def test_field_from_import_helper() -> None:
    """``from_import()`` builds an ok field with structured-import evidence."""
    field = ExtractedField[DecimalValue].from_import(
        Decimal("100.000"), document_id=DOC_ID, locator="$.line_items[0].quantity"
    )
    assert field.status == "ok"
    assert field.confidence == Decimal("1.00")
    assert field.raw_text == "100.000"
    assert field.evidence is not None
    assert field.evidence.source == "structured_import"
    assert field.evidence.locator == "$.line_items[0].quantity"
    assert json.loads(field.model_dump_json())["value"] == "100.000"


def test_field_date_and_decimal_types() -> None:
    """Dates parse from ISO strings and decimals keep their scale."""
    date_field = ExtractedField[dt.date].model_validate(_field(value="2026-11-03"))
    assert date_field.value == dt.date(2026, 11, 3)
    assert json.loads(date_field.model_dump_json())["value"] == "2026-11-03"
    amount = ExtractedField[DecimalValue].model_validate(_field(value="32.5000"))
    assert json.loads(amount.model_dump_json())["value"] == "32.5000"
    with pytest.raises(ValidationError):
        ExtractedField[DecimalValue].model_validate(_field(value=32.5))


def test_field_schema_titles_are_readable() -> None:
    """Parametrized models have short titles in the JSON schema."""
    assert ExtractedField[DecimalValue].__name__ == "ExtractedField[Decimal]"
    assert ExtractedField[str].__name__ == "ExtractedField[str]"
    assert UNCERTAIN_THRESHOLD == Decimal("0.80")


# --- normalize_party_name / Party -----------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Atlas Fournitures S.A.R.L.", "atlas fournitures"),
        ("SOCIÉTÉ GÉNÉRALE DU PAPIER SA", "societe generale du papier"),
        ("  Bureau-Pro  Ltd. ", "bureau pro"),
        ("Dupont & Fils, Inc", "dupont fils"),
        ("SA", ""),
    ],
)
def test_normalize_party_name(raw: str, expected: str) -> None:
    """Names are folded, stripped of punctuation and of legal forms."""
    assert normalize_party_name(raw) == expected


def _party(name: str | None, normalized: str) -> dict[str, Any]:
    if name is None:
        field = _field(status="missing", value=None, raw_text=None, confidence="0")
    else:
        field = _field(value=name, raw_text=name)
    return {"name": field, "normalized_name": normalized}


def test_party_accepts_consistent_names() -> None:
    """A normalized name derived from the name is accepted; optional keys default to None."""
    party = Party.model_validate(_party("Atlas Fournitures S.A.R.L.", "atlas fournitures"))
    assert party.tax_id is None
    assert Party.model_validate(_party(None, "")).normalized_name == ""


@pytest.mark.parametrize(
    "data",
    [
        _party("Atlas Fournitures S.A.R.L.", "Atlas Fournitures"),
        _party("Atlas Fournitures S.A.R.L.", ""),
        _party(None, "atlas"),
    ],
)
def test_party_rejects_inconsistent_normalized_name(data: dict[str, Any]) -> None:
    """A normalized name that does not match the name is rejected."""
    with pytest.raises(ValidationError):
        Party.model_validate(data)
