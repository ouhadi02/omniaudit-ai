"""Tests of the deterministic scenario generator and of its catalogue."""

import datetime as dt
import json
import re
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest

import omniaudit.datagen as datagen
from omniaudit.datagen import Scenario, generate_dataset, generate_scenario
from omniaudit.datagen.catalogue import ARTICLES, SUPPLIERS
from omniaudit.documents.validation import UNIT_CODES, validate_document, validate_document_json
from omniaudit.shared.schemas import ExtractedDocument, Invoice, PurchaseOrder

CENT = Decimal("0.01")


@pytest.fixture(scope="module")
def dataset() -> list[Scenario]:
    """Fifty clean scenarios of seed 42."""
    return generate_dataset(42, 50, clean_ratio=Decimal(1))


@pytest.fixture(scope="module")
def mixed() -> list[Scenario]:
    """Fifty scenarios of seed 42 with the default clean ratio and every anomaly type."""
    return generate_dataset(42, 50)


def _all_documents(scenario: Scenario) -> list[ExtractedDocument]:
    """The purchase order, the goods received notes, the invoice and the prior invoices."""
    return [
        scenario.purchase_order,
        *scenario.goods_received_notes,
        scenario.invoice,
        *scenario.prior_invoices,
    ]


def test_determinism_and_seed() -> None:
    """AC2: same seed, same objects; another seed, another dataset."""
    assert generate_dataset(42, 5) == generate_dataset(42, 5)
    assert generate_dataset(43, 5) != generate_dataset(42, 5)
    assert generate_scenario(42, 1) != generate_scenario(42, 2)


def test_count_must_be_positive() -> None:
    """AC8: a dataset of zero scenarios is refused, with a French message."""
    with pytest.raises(ValueError, match="scénarios"):
        generate_dataset(42, 0)
    with pytest.raises(ValueError):
        generate_scenario(42, 0)


def test_documents_pass_validation(mixed: list[Scenario]) -> None:
    """AC3: V01-V10 find nothing, even with anomalies, and the scenario round-trips."""
    for scenario in mixed:
        for document in _all_documents(scenario):
            result = validate_document(document)
            assert result.issues == []
            assert result.is_valid
            json_result = validate_document_json(document.model_dump_json())
            assert json_result.issues == []
            assert json_result.is_valid
        assert Scenario.model_validate_json(scenario.model_dump_json()) == scenario


def test_coherence(dataset: list[Scenario]) -> None:
    """AC4: invoice, purchase order, receipts and contract agree."""
    for scenario in dataset:
        po, invoice = scenario.purchase_order.data, scenario.invoice.data
        assert po is not None and invoice is not None
        assert len(po.line_items) == len(invoice.line_items)
        prices = {p.item_reference: p.unit_price for p in scenario.contract.prices}
        received: Counter[str] = Counter()
        for note in scenario.goods_received_notes:
            assert note.data is not None
            assert note.data.po_number.value == po.po_number.value
            assert note.data.supplier.name.value == po.supplier.name.value
            for grn_line in note.data.line_items:
                assert grn_line.quantity.value is not None
                received[grn_line.item_reference.value or ""] += grn_line.quantity.value
        for po_line, inv_line in zip(po.line_items, invoice.line_items, strict=True):
            for name in ("item_reference", "quantity", "unit", "unit_price", "line_total"):
                assert getattr(po_line, name).value == getattr(inv_line, name).value
            assert (po_line.discount_rate is None) == (inv_line.discount_rate is None)
            if po_line.discount_rate is not None and inv_line.discount_rate is not None:
                assert po_line.discount_rate.value == inv_line.discount_rate.value
            reference = po_line.item_reference.value
            assert reference is not None
            assert prices[reference] == po_line.unit_price.value
            assert received[reference] == po_line.quantity.value
        assert (
            po.supplier.name.value == invoice.supplier.name.value == scenario.contract.supplier_name
        )
        assert po.currency.value == invoice.currency.value == scenario.contract.currency
        assert invoice.po_number is not None and invoice.po_number.value == po.po_number.value
        assert invoice.contract_reference is not None
        assert invoice.contract_reference.value == scenario.contract.contract_reference
        assert invoice.grn_number is not None
        last = scenario.goods_received_notes[-1].data
        assert last is not None and invoice.grn_number.value == last.grn_number.value

        dates = [scenario.contract.start_date, po.po_date.value]
        for note in scenario.goods_received_notes:
            assert note.data is not None
            dates.append(note.data.grn_date.value)
        dates += [invoice.invoice_date.value, scenario.contract.end_date]
        assert dates[0] <= dates[1] < dates[2]
        assert dates[2:] == sorted(dates[2:])
        assert invoice.due_date is not None and invoice.due_date.value is not None
        gap = invoice.due_date.value - invoice.invoice_date.value
        assert gap == dt.timedelta(days=scenario.contract.payment_days)


def test_totals_recomputed(dataset: list[Scenario]) -> None:
    """AC4: every total is recomputed from the lines with Decimal."""
    for scenario in dataset:
        for document in (scenario.purchase_order, scenario.invoice):
            data = document.data
            assert isinstance(data, Invoice | PurchaseOrder)
            bases: dict[Decimal, Decimal] = {}
            subtotal = Decimal(0)
            for line in data.line_items:
                assert line.quantity.value and line.unit_price.value and line.tax_rate
                gross = line.quantity.value * line.unit_price.value
                rate = line.discount_rate.value if line.discount_rate else Decimal(0)
                total = (gross * (100 - (rate or 0)) / 100).quantize(CENT, ROUND_HALF_UP)
                assert line.line_total.value == total
                subtotal += total
                tax_rate = line.tax_rate.value
                assert tax_rate is not None
                bases[tax_rate] = bases.get(tax_rate, Decimal(0)) + total
            shipping = Decimal(0)
            if subtotal < scenario.contract.shipping_free_threshold:
                shipping = scenario.contract.shipping_fee
                assert data.totals.shipping_cost is not None
                assert data.totals.shipping_cost.value == shipping
                rate = scenario.contract.shipping_tax_rate
                bases[rate] = bases.get(rate, Decimal(0)) + shipping
            else:
                assert data.totals.shipping_cost is None
            breakdown = data.totals.tax_breakdown
            assert breakdown is not None
            expected = [
                (rate, base, (base * rate / 100).quantize(CENT, ROUND_HALF_UP))
                for rate, base in sorted(bases.items(), reverse=True)
            ]
            assert [(e.rate, e.base, e.amount) for e in breakdown] == expected
            tax_total = sum((amount for _, _, amount in expected), Decimal(0))
            assert data.totals.subtotal.value == subtotal
            assert data.totals.total_excl_tax.value == subtotal + shipping
            assert data.totals.tax_total.value == tax_total
            assert data.totals.total_incl_tax.value == subtotal + shipping + tax_total


def test_variety(dataset: list[Scenario]) -> None:
    """AC5: the dataset covers several receipt counts, rates, currencies and shipping cases."""
    grn_counts = {len(s.goods_received_notes) for s in dataset}
    assert len(grn_counts) >= 2
    rates = set()
    discounted = shipped = 0
    for scenario in dataset:
        invoice = scenario.invoice.data
        assert invoice is not None
        rates |= {line.tax_rate.value for line in invoice.line_items if line.tax_rate}
        discounted += any(line.discount_rate for line in invoice.line_items)
        shipped += invoice.totals.shipping_cost is not None
    assert len(rates) >= 3
    currencies = Counter(s.contract.currency for s in dataset)
    assert currencies["EUR"] >= 1
    assert currencies["MAD"] > len(dataset) / 2
    assert discounted >= 1
    assert 1 <= shipped < len(dataset)
    numbers = [
        d.data.model_dump()[key]["value"]
        for s in dataset
        for d, key in [
            (s.purchase_order, "po_number"),
            (s.invoice, "invoice_number"),
            *[(n, "grn_number") for n in s.goods_received_notes],
        ]
        if d.data is not None
    ]
    assert len(numbers) == len(set(numbers))
    assert len({s.case_id for s in dataset}) == len(dataset)
    assert len({s.contract.contract_reference for s in dataset}) == len(dataset)


def test_discount_in_demo_dataset() -> None:
    """A 20-case dataset of seed 42 contains a discounted line."""
    found = any(
        line.discount_rate is not None
        for scenario in generate_dataset(42, 20, clean_ratio=Decimal(1))
        for line in (scenario.invoice.data.line_items if scenario.invoice.data else [])
    )
    assert found


def test_all_clean(dataset: list[Scenario]) -> None:
    """A clean ratio of 1 produces only clean scenarios, equal to the single-case generator."""
    assert all(s.is_clean and s.anomalies == [] and s.prior_invoices == [] for s in dataset)
    assert dataset == [generate_scenario(42, i) for i in range(1, 51)]


def test_envelope_and_locators(dataset: list[Scenario]) -> None:
    """Documents come from a structured import with a JSON-path locator."""
    scenario = dataset[0]
    for document in _all_documents(scenario):
        assert document.schema_version == "1.0"
        assert document.pipeline_version == datagen.GENERATOR_VERSION
        assert document.pdf_kind == "native" and document.language == "fr"
        assert document.warnings == [] and document.errors == []
        raw = json.loads(document.model_dump_json())
        locators = set(re.findall(r'"locator": "([^"]+)"', document.model_dump_json(indent=2)))
        assert locators and all(loc.startswith("$.") for loc in locators)
        assert all(
            e["source"] == "structured_import" and e["document_id"] == str(document.document_id)
            for e in _evidences(raw["data"])
        )
    invoice = scenario.invoice
    assert invoice.data is not None
    assert invoice.data.line_items[0].unit_price.evidence is not None
    assert invoice.data.line_items[0].unit_price.evidence.locator == "$.line_items[0].unit_price"


def _evidences(node: object) -> list[dict[str, str]]:
    """Every evidence object found in a JSON tree."""
    found: list[dict[str, str]] = []
    if isinstance(node, dict):
        if "evidence" in node and isinstance(node["evidence"], dict):
            found.append(node["evidence"])
        for value in node.values():
            found += _evidences(value)
    elif isinstance(node, list):
        for value in node:
            found += _evidences(value)
    return found


def test_no_float_in_json(mixed: list[Scenario]) -> None:
    """AC7: amounts, quantities and rates are written as decimal strings."""
    for scenario in mixed[:10]:
        text = scenario.model_dump_json()
        assert not re.search(r'":\s*-?\d+\.\d+[,}\]]', text)
        assert re.search(r'"quantity":\s*\{"value":"\d+\.\d{3}"', text)


def test_source_avoids_global_randomness() -> None:
    """AC7: the generator never uses global random state, uuid4 or the wall clock."""
    package = Path(datagen.__file__).parent
    for path in package.rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert "uuid4" not in source, path.name
        assert "datetime.now" not in source and "utcnow" not in source, path.name
        assert not re.search(r"\brandom\.(?!Random\b)\w+", source), path.name
        assert not re.search(r"\bfloat\(", source), path.name


def test_catalogue() -> None:
    """AC10: size, uniqueness, VAT rates, units and currencies of the catalogue."""
    assert len(SUPPLIERS) >= 6 and len(ARTICLES) >= 30
    references = [a.reference for a in ARTICLES]
    assert len(references) == len(set(references))
    assert len({s.name for s in SUPPLIERS}) == len(SUPPLIERS)
    assert {a.tax_rate for a in ARTICLES} == {
        Decimal("20.00"),
        Decimal("14.00"),
        Decimal("10.00"),
        Decimal("7.00"),
        Decimal("0.00"),
    }
    assert {a.unit for a in ARTICLES} == UNIT_CODES - {"OTHER"}
    assert any(s.currency == "EUR" for s in SUPPLIERS)
    assert all(re.fullmatch(r"00\d{13}", s.ice) for s in SUPPLIERS)
    assert all(a.unit_price == a.unit_price.quantize(CENT) for a in ARTICLES)
    categories = {a.category for a in ARTICLES}
    assert all(set(s.categories) <= categories for s in SUPPLIERS)
