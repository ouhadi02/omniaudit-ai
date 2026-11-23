"""Tests for ``validate_document`` and ``validate_document_json`` (consequences, V10)."""

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omniaudit.documents.validation import (
    ValidationResult,
    validate_document,
    validate_document_json,
)
from omniaudit.shared.schemas import ExtractedDocument

FIXTURES = Path(__file__).parent / "fixtures"
NAMES = ["invoice", "purchase_order", "goods_received_note"]
MISSING: dict[str, Any] = {
    "value": None,
    "raw_text": None,
    "confidence": "0",
    "status": "missing",
    "evidence": None,
}


def _raw(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}_valid.json").read_text(encoding="utf-8"))


def _doc(name: str, *edits: Callable[[dict[str, Any]], None]) -> ExtractedDocument:
    raw = _raw(name)
    for edit in edits:
        edit(raw["data"])
    return ExtractedDocument.model_validate(raw)


def _set(path: list[str | int], value: Any) -> Callable[[dict[str, Any]], None]:
    def apply(data: dict[str, Any]) -> None:
        node: Any = data
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value

    return apply


def _value(path: list[str | int], value: Any) -> Callable[[dict[str, Any]], None]:
    return _set([*path, "value"], value)


def _data(result: ValidationResult) -> Any:
    assert result.document is not None
    assert result.document.data is not None
    return result.document.data


def _status(data: Any, *path: str | int) -> str:
    node = data
    for part in path:
        node = node[part] if isinstance(part, int) else getattr(node, part)
    return node.status


# ----------------------------------------------------------------- valid fixtures


@pytest.mark.parametrize("name", NAMES)
def test_valid_fixtures_give_no_issue(name: str) -> None:
    document = _doc(name)
    result = validate_document(document)
    assert result.issues == []
    assert result.is_valid is True
    assert result.document == document


@pytest.mark.parametrize("name", NAMES)
def test_valid_fixtures_through_json(name: str) -> None:
    text = (FIXTURES / f"{name}_valid.json").read_text(encoding="utf-8")
    result = validate_document_json(text)
    assert result.issues == []
    assert result.is_valid is True
    assert result.document == ExtractedDocument.model_validate_json(text)


# ----------------------------------------------------------------- consequences


def test_invalid_statuses_are_applied_and_values_kept() -> None:
    document = _doc(
        "invoice",
        _value(["currency"], "DH"),
        _value(["due_date"], "2000-01-01"),
        _value(["line_items", 0, "quantity"], "-1.000"),
        _value(["line_items", 1, "unit_price"], "-3.0000"),
    )
    result = validate_document(document)
    data = _data(result)
    assert {i.rule for i in result.errors} == {"V02", "V03", "V07"}
    assert result.is_valid is False
    assert data.currency.status == "invalid"
    assert data.currency.value == "DH"
    assert data.currency.raw_text == document.data.currency.raw_text  # type: ignore[union-attr]
    assert data.currency.confidence == document.data.currency.confidence  # type: ignore[union-attr]
    assert data.currency.evidence == document.data.currency.evidence  # type: ignore[union-attr]
    assert data.due_date.status == "invalid"
    assert data.line_items[0].quantity.status == "invalid"
    assert str(data.line_items[0].quantity.value) == "-1.000"
    assert data.line_items[1].unit_price.status == "invalid"
    assert data.line_items[1].unit_price.value is not None
    assert data.line_items[0].unit_price.status == "ok"


def test_warning_only_rules_do_not_change_statuses() -> None:
    document = _doc("invoice", _value(["line_items", 0, "line_total"], "1.00"))
    result = validate_document(document)
    assert [i.rule for i in result.issues] == ["V04", "V05"]
    assert result.is_valid is True
    assert _data(result).line_items[0].line_total.status == "ok"


def test_unit_alias_is_normalized_without_warning() -> None:
    document = _doc("invoice", _value(["line_items", 0, "unit"], "pièce"))
    result = validate_document(document)
    line = _data(result).line_items[0]
    assert line.unit.value == "PCE"
    assert line.unit.raw_text == document.data.line_items[0].unit.raw_text  # type: ignore[union-attr]
    assert result.issues == []
    assert result.document.warnings == []  # type: ignore[union-attr]


def test_unknown_unit_becomes_other_with_warning() -> None:
    result = validate_document(_doc("invoice", _value(["line_items", 1, "unit"], "xyz")))
    assert _data(result).line_items[1].unit.value == "OTHER"
    assert [i.rule for i in result.issues] == ["V08"]
    assert result.document.warnings == [result.issues[0].as_text()]  # type: ignore[union-attr]
    assert result.issues[0].as_text().startswith("UNKNOWN_UNIT $.data.line_items[1].unit : ")


def test_warnings_hold_each_issue_text_and_errors_are_unchanged() -> None:
    document = _doc(
        "invoice",
        _set(["po_number"], None),
        _value(["currency"], "DH"),
        _value(["totals", "total_incl_tax"], "1.00"),
    )
    result = validate_document(document)
    assert {i.rule for i in result.issues} == {"V02", "V06", "V09"}
    assert result.document.warnings == [i.as_text() for i in result.issues]  # type: ignore[union-attr]
    assert result.document.errors == document.errors  # type: ignore[union-attr]


def test_existing_warnings_are_kept_and_not_duplicated() -> None:
    raw = _raw("invoice")
    raw["warnings"] = ["avertissement existant"]
    raw["data"]["po_number"] = None
    document = ExtractedDocument.model_validate(raw)
    first = validate_document(document)
    assert first.document.warnings[0] == "avertissement existant"  # type: ignore[union-attr]
    assert len(first.document.warnings) == 2  # type: ignore[union-attr]
    second = validate_document(first.document)  # type: ignore[arg-type]
    assert second.document.warnings == first.document.warnings  # type: ignore[union-attr]


def test_input_is_not_mutated() -> None:
    document = _doc(
        "invoice",
        _value(["currency"], "DH"),
        _value(["line_items", 0, "unit"], "xyz"),
        _value(["line_items", 1, "unit"], "pièce"),
        _set(["po_number"], None),
    )
    before = copy.deepcopy(document)
    result = validate_document(document)
    assert document == before
    assert result.document is not document
    assert result.document != document


@pytest.mark.parametrize(
    "edits",
    [
        [],
        [_value(["currency"], "DH"), _value(["due_date"], "2000-01-01")],
        [_value(["line_items", 0, "unit"], "xyz"), _value(["line_items", 1, "unit"], "pièces")],
        [_set(["po_number"], None), _value(["totals", "subtotal"], "1.00")],
        [_value(["line_items", 0, "quantity"], "-1.000")],
    ],
)
def test_validation_is_idempotent(edits: list[Callable[[dict[str, Any]], None]]) -> None:
    first = validate_document(_doc("invoice", *edits))
    second = validate_document(first.document)  # type: ignore[arg-type]
    assert second.document == first.document


def test_result_is_valid_against_the_schema() -> None:
    result = validate_document(_doc("invoice", _value(["currency"], "DH")))
    dumped = result.document.model_dump_json()  # type: ignore[union-attr]
    assert ExtractedDocument.model_validate_json(dumped) == result.document


def test_custom_tolerances_are_used() -> None:
    from omniaudit.documents.validation import ValidationTolerances

    document = _doc("invoice", _value(["line_items", 0, "line_total"], "3250.05"))
    assert [i.rule for i in validate_document(document).issues] == ["V04", "V05"]
    loose = ValidationTolerances(line_total="0.05", subtotal="0.05")  # type: ignore[arg-type]
    assert validate_document(document, loose).issues == []


def test_goods_received_note_missing_required_field() -> None:
    document = _doc("goods_received_note", _set(["grn_number"], MISSING))
    result = validate_document(document)
    assert [(i.rule, i.path) for i in result.issues] == [("V01", ("grn_number",))]
    assert result.document.warnings == [result.issues[0].as_text()]  # type: ignore[union-attr]


def test_purchase_order_and_grn_never_get_v09() -> None:
    assert validate_document(_doc("purchase_order")).issues == []
    assert validate_document(_doc("goods_received_note")).issues == []


@pytest.mark.parametrize("document_type", ["contract", "unknown"])
def test_documents_without_data_are_returned_unchanged(document_type: str) -> None:
    raw = _raw("invoice")
    raw["document_type"] = document_type
    raw["data"] = None
    document = ExtractedDocument.model_validate(raw)
    result = validate_document(document)
    assert result.issues == []
    assert result.is_valid is True
    assert result.document == document
    assert result.document is not document


# ------------------------------------------------------------------------ V10


def test_json_with_rule_issues_is_validated() -> None:
    raw = _raw("invoice")
    raw["data"]["currency"]["value"] = "DH"
    result = validate_document_json(json.dumps(raw))
    assert [i.rule for i in result.issues] == ["V02"]
    assert result.document is not None


def test_json_accepts_bytes() -> None:
    raw = (FIXTURES / "invoice_valid.json").read_bytes()
    assert validate_document_json(raw).issues == []


def test_invalid_json_text_gives_v10_without_raising() -> None:
    result = validate_document_json("{not json")
    assert result.document is None
    assert result.is_valid is False
    assert len(result.issues) >= 1
    assert {(i.rule, i.code, i.severity) for i in result.issues} == {
        ("V10", "SCHEMA_VALIDATION_ERROR", "error")
    }


@pytest.mark.parametrize("raw", ["", "[]", "null", "42", b"\xff\xfe\x00"])
def test_non_document_input_never_raises(raw: str | bytes) -> None:
    result = validate_document_json(raw)
    assert result.document is None
    assert result.issues
    assert all(i.rule == "V10" for i in result.issues)


def test_unknown_key_gives_v10_with_path() -> None:
    raw = _raw("invoice")
    raw["unexpected"] = 1
    result = validate_document_json(json.dumps(raw))
    assert result.document is None
    issue = result.issues[0]
    assert (issue.rule, issue.code, issue.severity) == ("V10", "SCHEMA_VALIDATION_ERROR", "error")
    assert issue.path == ("unexpected",)
    assert issue.json_path == "$.unexpected"
    assert issue.message.startswith("Document non conforme au schéma")


def test_naive_processed_at_gives_v10() -> None:
    raw = _raw("invoice")
    raw["processed_at"] = "2026-11-23T10:15:00"
    result = validate_document_json(json.dumps(raw))
    assert result.document is None
    assert result.issues
    assert result.issues[0].path == ("processed_at",)
    assert result.issues[0].json_path == "$.processed_at"


def test_one_issue_per_schema_error() -> None:
    raw = _raw("invoice")
    raw["unexpected"] = 1
    raw["page_count"] = 0
    result = validate_document_json(json.dumps(raw))
    assert {i.path for i in result.issues} >= {("unexpected",), ("page_count",)}


def test_nested_schema_error_has_non_empty_path() -> None:
    raw = _raw("invoice")
    raw["data"]["line_items"][0]["quantity"]["status"] = "bogus"
    result = validate_document_json(json.dumps(raw))
    assert result.document is None
    assert all(i.path for i in result.issues)
