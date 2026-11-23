"""Round-trip, coherence and arithmetic tests for the canonical fixtures."""

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from omniaudit.shared.schemas import ExtractedDocument, GoodsReceivedNote, Invoice, PurchaseOrder

FIXTURES = Path(__file__).parent / "fixtures"
NAMES = ["invoice_valid.json", "purchase_order_valid.json", "goods_received_note_valid.json"]


def _text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _doc(name: str) -> ExtractedDocument:
    return ExtractedDocument.model_validate_json(_text(name))


def _value(field: Any) -> Any:
    return field.value


@pytest.mark.parametrize("name", NAMES)
def test_round_trip_is_canonical(name: str) -> None:
    """Fixtures validate, dump to the exact same JSON and survive a second round trip."""
    text = _text(name)
    doc = ExtractedDocument.model_validate_json(text)
    assert doc.data is not None
    assert doc.model_dump(mode="json") == json.loads(text)
    assert json.loads(doc.model_dump_json()) == json.loads(text)
    assert ExtractedDocument.model_validate_json(doc.model_dump_json()) == doc


def test_fixture_classes() -> None:
    """Each fixture holds the matching typed data."""
    assert isinstance(_doc(NAMES[0]).data, Invoice)
    assert isinstance(_doc(NAMES[1]).data, PurchaseOrder)
    assert isinstance(_doc(NAMES[2]).data, GoodsReceivedNote)


def test_fixtures_describe_one_coherent_purchase() -> None:
    """Same case, supplier, PO number, currency and item references across the files."""
    invoice, po, grn = (_doc(n) for n in NAMES)
    assert isinstance(invoice.data, Invoice)
    assert isinstance(po.data, PurchaseOrder)
    assert isinstance(grn.data, GoodsReceivedNote)
    assert invoice.case_id == po.case_id == grn.case_id
    assert len({invoice.document_id, po.document_id, grn.document_id}) == 3
    assert (
        invoice.data.supplier.normalized_name
        == po.data.supplier.normalized_name
        == grn.data.supplier.normalized_name
    )
    assert _value(invoice.data.po_number) == _value(po.data.po_number) == _value(grn.data.po_number)
    assert _value(invoice.data.currency) == _value(po.data.currency) == "MAD"
    refs = [
        [_value(line.item_reference) for line in d.line_items]
        for d in (invoice.data, po.data, grn.data)
    ]
    assert refs[0] == refs[1] == refs[2]
    assert len(refs[0]) == 2


def test_import_fixtures_use_structured_evidence() -> None:
    """PO and GRN fields carry structured-import evidence with a JSON path locator."""
    po = _doc(NAMES[1]).data
    grn = _doc(NAMES[2]).data
    assert isinstance(po, PurchaseOrder)
    assert isinstance(grn, GoodsReceivedNote)
    for line in (po.line_items[0].quantity, grn.line_items[0].quantity):
        assert line.evidence is not None
        assert line.evidence.source == "structured_import"
    assert po.line_items[0].quantity.evidence.locator == "$.line_items[0].quantity"  # type: ignore[union-attr]
    quantity_rejected = grn.line_items[1].quantity_rejected
    assert quantity_rejected is not None
    assert _value(quantity_rejected) == Decimal("2.000")
    assert grn.line_items[1].condition is not None
    assert grn.line_items[0].quantity_rejected is None


def test_invoice_fixture_features() -> None:
    """Native evidence everywhere a value exists, one missing and one uncertain field."""
    inv = _doc(NAMES[0]).data
    assert isinstance(inv, Invoice)
    fields = [
        inv.invoice_number,
        inv.invoice_date,
        inv.due_date,
        inv.po_number,
        inv.supplier.name,
        inv.totals.total_incl_tax,
        *(line.quantity for line in inv.line_items),
    ]
    for field in fields:
        assert field is not None
        assert field.evidence is not None
        assert field.evidence.source == "native_text"
        assert field.evidence.page == 1
        assert field.evidence.bbox is not None
    assert inv.grn_number is not None
    assert inv.grn_number.status == "missing"
    assert inv.contract_reference is not None
    assert inv.contract_reference.status == "uncertain"
    assert inv.contract_reference.confidence < Decimal("0.80")
    assert inv.totals.tax_breakdown is not None
    assert {e.rate for e in inv.totals.tax_breakdown} == {Decimal("20.00"), Decimal("10.00")}


@pytest.mark.parametrize("name", NAMES[:2])
def test_priced_documents_arithmetic_is_exact(name: str) -> None:
    """Line totals, subtotal, taxes and the gross total are exact."""
    data = _doc(name).data
    assert isinstance(data, Invoice | PurchaseOrder)
    for line in data.line_items:
        assert _value(line.quantity) * _value(line.unit_price) == _value(line.line_total)
    totals = data.totals
    assert sum(_value(line.line_total) for line in data.line_items) == _value(totals.subtotal)
    assert _value(totals.subtotal) == _value(totals.total_excl_tax)
    assert _value(totals.total_excl_tax) + _value(totals.tax_total) == _value(totals.total_incl_tax)
    assert totals.tax_breakdown is not None
    for entry in totals.tax_breakdown:
        base = sum(
            _value(line.line_total)
            for line in data.line_items
            if _value(line.tax_rate) == entry.rate
        )
        assert base == entry.base
        assert base * entry.rate / 100 == entry.amount
    assert sum(e.amount for e in totals.tax_breakdown) == _value(totals.tax_total)
    assert sum(e.base for e in totals.tax_breakdown) == _value(totals.subtotal)
