"""Negative and structural tests for the document envelope."""

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from omniaudit.shared.schemas import (
    SCHEMA_VERSION,
    ExtractedDocument,
    GoodsReceivedNote,
    Invoice,
    PurchaseOrder,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _invoice() -> dict[str, Any]:
    return _load("invoice_valid.json")


def _mutated(name: str, mutate: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
    doc = copy.deepcopy(_load(name))
    mutate(doc)
    return doc


def _set(path: list[str | int], value: Any) -> Callable[[dict[str, Any]], None]:
    def apply(doc: dict[str, Any]) -> None:
        node: Any = doc
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value

    return apply


def _delete(path: list[str | int]) -> Callable[[dict[str, Any]], None]:
    def apply(doc: dict[str, Any]) -> None:
        node: Any = doc
        for key in path[:-1]:
            node = node[key]
        del node[path[-1]]

    return apply


def _duplicate_line_number(doc: dict[str, Any]) -> None:
    doc["data"]["line_items"][1]["line_number"] = 1


def _type_as_purchase_order(doc: dict[str, Any]) -> None:
    doc["document_type"] = "purchase_order"


def test_schema_version_constant() -> None:
    """The contract version is 1.0."""
    assert SCHEMA_VERSION == "1.0"


@pytest.mark.parametrize(
    ("name", "mutate"),
    [
        ("invoice_valid.json", _set(["unexpected"], 1)),
        ("invoice_valid.json", _set(["schema_version"], "2.0")),
        (
            "invoice_valid.json",
            _set(
                ["file_sha256"], "E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855"
            ),
        ),
        (
            "invoice_valid.json",
            _set(
                ["file_sha256"], "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b85"
            ),
        ),
        ("invoice_valid.json", _set(["processed_at"], "2026-11-23T10:15:00")),
        ("invoice_valid.json", _set(["file_name"], "")),
        ("invoice_valid.json", _set(["page_count"], 0)),
        ("invoice_valid.json", _set(["pdf_kind"], "other")),
        ("invoice_valid.json", _set(["language"], "de")),
        ("invoice_valid.json", _set(["document_id"], "00000000-0000-0000-0000-000000000000")),
        ("invoice_valid.json", _set(["type_confidence"], "1.5")),
        ("invoice_valid.json", _set(["document_type"], "receipt")),
        ("invoice_valid.json", _type_as_purchase_order),
        ("invoice_valid.json", _set(["data"], None)),
        ("invoice_valid.json", _set(["data", "unexpected"], 1)),
        ("invoice_valid.json", _set(["data", "line_items"], [])),
        ("invoice_valid.json", _duplicate_line_number),
        ("invoice_valid.json", _delete(["data", "invoice_number", "confidence"])),
        ("invoice_valid.json", _delete(["data", "supplier"])),
        ("purchase_order_valid.json", _duplicate_line_number),
        ("goods_received_note_valid.json", _duplicate_line_number),
        ("goods_received_note_valid.json", _set(["data", "line_items", 0, "unit_price"], {})),
        ("goods_received_note_valid.json", _set(["data", "totals"], {})),
        ("goods_received_note_valid.json", _set(["document_type"], "invoice")),
    ],
)
def test_envelope_rejects_invalid_documents(
    name: str, mutate: Callable[[dict[str, Any]], None]
) -> None:
    """Every structural violation raises a ValidationError."""
    with pytest.raises(ValidationError):
        ExtractedDocument.model_validate(_mutated(name, mutate))


@pytest.mark.parametrize("document_type", ["contract", "unknown"])
def test_contract_and_unknown_require_null_data(document_type: str) -> None:
    """Contract and unknown documents carry no data, and any data is refused."""
    doc = _mutated("invoice_valid.json", _set(["document_type"], document_type))
    with pytest.raises(ValidationError):
        ExtractedDocument.model_validate(doc)
    doc["data"] = None
    assert ExtractedDocument.model_validate(doc).data is None


def test_grn_line_with_unit_price_is_rejected() -> None:
    """A price key inside a GRN line is an unknown key."""
    grn = _load("goods_received_note_valid.json")
    grn["data"]["line_items"][0]["unit_price"] = copy.deepcopy(
        grn["data"]["line_items"][0]["quantity"]
    )
    with pytest.raises(ValidationError, match="unit_price"):
        ExtractedDocument.model_validate(grn)


def test_data_is_parsed_as_the_precise_class() -> None:
    """``data`` is a typed model, not a dict."""
    expected = {
        "invoice_valid.json": Invoice,
        "purchase_order_valid.json": PurchaseOrder,
        "goods_received_note_valid.json": GoodsReceivedNote,
    }
    for name, cls in expected.items():
        assert isinstance(ExtractedDocument.model_validate(_load(name)).data, cls)


def test_processed_at_is_converted_to_utc() -> None:
    """An offset timestamp is stored and serialized in UTC with a Z suffix."""
    doc = _mutated("invoice_valid.json", _set(["processed_at"], "2026-11-23T11:15:00+01:00"))
    model = ExtractedDocument.model_validate(doc)
    assert json.loads(model.model_dump_json())["processed_at"] == "2026-11-23T10:15:00Z"


def test_type_confidence_accepts_json_number() -> None:
    """The spec example writes confidence as a JSON number."""
    text = (FIXTURES / "invoice_valid.json").read_text(encoding="utf-8")
    text = text.replace('"type_confidence": "0.97"', '"type_confidence": 0.97')
    assert '"type_confidence": 0.97' in text
    assert str(ExtractedDocument.model_validate_json(text).type_confidence) == "0.97"


def test_type_confidence_json_number_is_exact_and_bounded() -> None:
    """The envelope parses type_confidence from its number text and enforces [0, 1]."""
    text = (FIXTURES / "invoice_valid.json").read_text(encoding="utf-8")
    exact = text.replace('"type_confidence": "0.97"', '"type_confidence": 0.99999999999999999')
    assert str(ExtractedDocument.model_validate_json(exact).type_confidence) == (
        "0.99999999999999999"
    )
    over = text.replace('"type_confidence": "0.97"', '"type_confidence": 1.00000000000000001')
    with pytest.raises(ValidationError):
        ExtractedDocument.model_validate_json(over)


def test_amount_json_number_is_rejected_in_document() -> None:
    """An amount written as a JSON number is refused in a full envelope."""
    text = (FIXTURES / "invoice_valid.json").read_text(encoding="utf-8")
    assert '"total_incl_tax": {' in text
    data = json.loads(text)
    amount = data["data"]["totals"]["total_incl_tax"]["value"]
    bad = text.replace(f'"value": "{amount}"', f'"value": {amount}', 1)
    assert bad != text
    with pytest.raises(ValidationError):
        ExtractedDocument.model_validate_json(bad)


def test_integer_json_numbers_are_rejected_for_amounts_in_document() -> None:
    """Integer JSON tokens are refused for amounts, quantities and rates, like fractions."""
    text = (FIXTURES / "invoice_valid.json").read_text(encoding="utf-8")
    data = json.loads(text)
    entry = data["data"]["totals"]["tax_breakdown"][0]
    for key in ("rate", "base", "amount"):
        broken = json.loads(text)
        broken["data"]["totals"]["tax_breakdown"][0][key] = 100
        raw = json.dumps(broken)
        assert f'"{key}": 100' in raw
        with pytest.raises(ValidationError):
            ExtractedDocument.model_validate_json(raw)
        assert entry[key]  # fixture stores decimal strings

    as_python = json.loads(text)
    as_python["data"]["totals"]["tax_breakdown"][0]["base"] = 100
    ExtractedDocument.model_validate(as_python)  # a Python int stays accepted


def test_json_schema_generation() -> None:
    """JSON schemas can be generated and serialized (constrained LLM output)."""
    schema = ExtractedDocument.model_json_schema()
    json.dumps(schema)
    json.dumps(Invoice.model_json_schema())
    titles = {definition.get("title") for definition in schema["$defs"].values()}
    assert "ExtractedField[Decimal]" in titles
    assert "ExtractedField[str]" in titles
