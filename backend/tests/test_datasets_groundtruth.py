"""Tests of the common ground-truth models."""

from typing import Any, get_args

import pytest
from pydantic import ValidationError

from omniaudit.datasets.groundtruth import (
    FIELD_KINDS,
    FORMAT_VERSION,
    KEY_FIELD_PATHS,
    FieldTruth,
    LineItemTruth,
    RealDocumentTruth,
    WordBox,
)
from omniaudit.shared.schemas import Invoice


def _fields() -> dict[str, Any]:
    """Valid ``fields`` payload: three annotated, the others not annotated."""
    fields: dict[str, Any] = {path: {"status": "not_annotated"} for path in KEY_FIELD_PATHS}
    fields["supplier.name"] = {"value": "ACME", "raw_text": "acme", "status": "ok"}
    fields["invoice_date"] = {"value": "2018-12-25", "raw_text": "25/12/2018", "status": "ok"}
    fields["totals.total_incl_tax"] = {"value": "9.00", "raw_text": "9.00", "status": "ok"}
    return fields


def _document(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "dataset": "sroie",
        "dataset_version": "v1",
        "doc_id": "000",
        "split": "dev",
        "split_origin": "seeded",
        "language": "en",
        "image": "extracted/x/data/img/000.jpg",
        "image_width": 100,
        "image_height": 200,
        "words": [{"text": "HELLO", "bbox": [1, 2, 30, 40]}],
        "fields": _fields(),
        "line_items": [],
        "warnings": [],
    }
    data.update(changes)
    return data


def test_round_trip_is_unchanged() -> None:
    document = RealDocumentTruth.model_validate(_document())
    assert document.format_version == FORMAT_VERSION
    again = RealDocumentTruth.model_validate_json(document.model_dump_json())
    assert again == document
    assert again.model_dump_json() == document.model_dump_json()


def test_every_key_field_resolves_on_the_shared_invoice_model() -> None:
    assert set(FIELD_KINDS) == set(KEY_FIELD_PATHS)
    for path in KEY_FIELD_PATHS:
        model: Any = Invoice
        for part in path.split("."):
            assert part in model.model_fields, path
            annotation = model.model_fields[part].annotation
            model = next(
                (a for a in (annotation, *get_args(annotation)) if hasattr(a, "model_fields")), None
            )
            if model is None:
                break


@pytest.mark.parametrize(
    "changes",
    [
        {"fields": {k: v for k, v in _fields().items() if k != "currency"}},
        {"fields": {**_fields(), "extra": {"status": "missing"}}},
        {"image": "../img/000.jpg"},
        {"image": "extracted\\x\\000.jpg"},
        {"image": "/abs/000.jpg"},
        {"doc_id": "../000"},
        {"words": [{"text": "A", "bbox": [5, 2, 5, 9]}]},
        {"words": [{"text": "A", "bbox": [1, 2, 101, 9]}]},
        {"words": [{"text": "A", "bbox": [1, 2, 9, 201]}]},
        {"words": [{"text": " ", "bbox": [1, 2, 9, 9]}]},
        {"image_width": 0},
        {"split": "other"},
        {"language": "english"},
        {"format_version": "2.0"},
    ],
)
def test_document_rejects(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        RealDocumentTruth.model_validate(_document(**changes))


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("totals.total_incl_tax", 9.0),
        ("totals.total_incl_tax", "9,00"),
        ("invoice_date", "25/12/2018"),
        ("invoice_date", "2018-02-31"),
        ("currency", "myr"),
    ],
)
def test_value_must_follow_its_kind(path: str, value: Any) -> None:
    fields = _fields()
    fields[path] = {"value": value, "raw_text": "x", "status": "ok"}
    with pytest.raises(ValidationError):
        RealDocumentTruth.model_validate(_document(fields=fields))


@pytest.mark.parametrize(
    "payload",
    [
        {"status": "ok"},
        {"status": "missing", "value": "x"},
        {"status": "missing", "raw_text": "x"},
        {"status": "not_annotated", "value": "x"},
        {"status": "invalid", "raw_text": "x"},
        {"status": "invalid", "warning": "w"},
        {"status": "invalid", "raw_text": "x", "warning": "w", "value": "1"},
        {"status": "unknown"},
    ],
)
def test_field_status_rules(payload: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        FieldTruth.model_validate(payload)


def test_field_statuses_accept_valid_forms() -> None:
    FieldTruth(status="missing")
    FieldTruth(status="not_annotated")
    FieldTruth(value="1", raw_text="1", status="ok")
    FieldTruth(raw_text="abc", status="invalid", warning="illisible")


def test_models_are_frozen_and_strict() -> None:
    word = WordBox(text="A", bbox=(1, 2, 3, 4))
    with pytest.raises(ValidationError):
        word.text = "B"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        WordBox.model_validate({"text": "A", "bbox": [1, 2, 3, 4], "extra": 1})


def test_line_items_need_unique_numbers() -> None:
    truth = FieldTruth(status="missing")
    line = {"description": truth, "quantity": truth, "unit_price": truth, "line_total": truth}
    lines = [LineItemTruth(line_number=1, **line), LineItemTruth(line_number=1, **line)]
    with pytest.raises(ValidationError):
        RealDocumentTruth.model_validate(_document(line_items=lines))
    with pytest.raises(ValidationError):
        LineItemTruth(line_number=0, **line)
    RealDocumentTruth.model_validate(_document(line_items=[lines[0]]))


@pytest.mark.parametrize(
    ("name", "value"),
    [("quantity", "nonsense"), ("unit_price", "-3"), ("line_total", "9,00"), ("quantity", "1e3")],
)
def test_line_item_amounts_follow_the_decimal_rule(name: str, value: str) -> None:
    missing = FieldTruth(status="missing")
    fields = {
        "description": missing,
        "quantity": missing,
        "unit_price": missing,
        "line_total": missing,
    }
    fields[name] = FieldTruth(value=value, raw_text=value, status="ok")
    line = LineItemTruth(line_number=1, **fields)
    with pytest.raises(ValidationError):
        RealDocumentTruth.model_validate(_document(line_items=[line]))
    fields[name] = FieldTruth(value="3.50", raw_text="3.50", status="ok")
    RealDocumentTruth.model_validate(_document(line_items=[LineItemTruth(line_number=1, **fields)]))


def test_currency_must_be_a_real_iso_code() -> None:
    fields = _fields()
    fields["currency"] = {"value": "ZZZ", "raw_text": "ZZZ", "status": "ok"}
    with pytest.raises(ValidationError):
        RealDocumentTruth.model_validate(_document(fields=fields))
    fields["currency"] = {"value": "MYR", "raw_text": "MYR", "status": "ok"}
    RealDocumentTruth.model_validate(_document(fields=fields))
