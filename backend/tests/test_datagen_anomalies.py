"""Tests of the labelled anomaly injection, the clean ratio and the statistics."""

import re
import uuid
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from omniaudit.datagen import (
    ANOMALY_TYPES,
    AnomalyType,
    DatasetStatistics,
    Scenario,
    compute_statistics,
    generate_dataset,
    generate_scenario,
)
from omniaudit.documents.validation import validate_document, validate_document_json
from omniaudit.shared.schemas import ExtractedDocument, GoodsReceivedNote, Invoice, PurchaseOrder

CENT = Decimal("0.01")
MORO_RATES = {Decimal(r) for r in ("20.00", "14.00", "10.00", "7.00", "0.00")}


@pytest.fixture(scope="module")
def big() -> list[Scenario]:
    """Two hundred scenarios of seed 42 with the default options."""
    return generate_dataset(42, 200)


def _by_type(scenarios: list[Scenario], anomaly: AnomalyType) -> list[Scenario]:
    """The scenarios whose label has the given type."""
    return [s for s in scenarios if s.anomalies and s.anomalies[0].type == anomaly]


def _invoice(doc: ExtractedDocument) -> Invoice:
    """Typed invoice payload of a document."""
    assert isinstance(doc.data, Invoice)
    return doc.data


def _po(doc: ExtractedDocument) -> PurchaseOrder:
    """Typed purchase order payload of a document."""
    assert isinstance(doc.data, PurchaseOrder)
    return doc.data


def _grn(doc: ExtractedDocument) -> GoodsReceivedNote:
    """Typed goods received note payload of a document."""
    assert isinstance(doc.data, GoodsReceivedNote)
    return doc.data


def _received(scenario: Scenario) -> tuple[dict[str, Decimal], dict[str, Decimal]]:
    """Received and rejected quantity per article reference over every note."""
    received: Counter[str] = Counter()
    rejected: Counter[str] = Counter()
    for note in scenario.goods_received_notes:
        for line in _grn(note).line_items:
            assert line.item_reference.value is not None and line.quantity.value is not None
            received[line.item_reference.value] += line.quantity.value
            if line.quantity_rejected is not None and line.quantity_rejected.value is not None:
                rejected[line.item_reference.value] += line.quantity_rejected.value
    return dict(received), dict(rejected)


def _resolve(node: Any, path: str) -> Any:
    """Value found at a JSON path such as ``line_items[1].unit_price`` of a document payload."""
    for name, index in re.findall(r"([A-Za-z_]+)(?:\[(\d+)\])?", path):
        node = node[name]
        if index:
            node = node[int(index)]
    if isinstance(node, dict) and "value" in node:
        return node["value"]
    return node


# ---- dataset arguments, ratio and balance (AC2, AC3)


def test_default_ratio_and_balance(big: list[Scenario]) -> None:
    """60 clean and 140 anomalous cases of 200, each type 17 or 18 times."""
    stats = compute_statistics(big)
    assert (stats.total, stats.clean, stats.anomalous) == (200, 60, 140)
    assert list(stats.by_type) == list(ANOMALY_TYPES)
    assert set(stats.by_type.values()) <= {17, 18}
    assert sum(stats.by_type.values()) == 140
    assert [s.scenario_id for s in big] == [f"SC-{i:04d}" for i in range(1, 201)]


def test_ratio_edge_cases() -> None:
    """Ratios 0 and 1, rounding half up, and a restricted list of types."""
    assert sum(s.is_clean for s in generate_dataset(42, 10)) == 3
    assert sum(s.is_clean for s in generate_dataset(42, 5)) == 2
    assert not any(s.is_clean for s in generate_dataset(42, 12, clean_ratio=Decimal(0)))
    clean = generate_dataset(42, 6, clean_ratio=Decimal(1))
    assert clean == [generate_scenario(42, i) for i in range(1, 7)]
    only = generate_dataset(42, 20, anomaly_types=["wrong_vat"])
    assert {s.anomalies[0].type for s in only if not s.is_clean} == {"wrong_vat"}
    assert generate_dataset(42, 3, clean_ratio=Decimal(1), anomaly_types=[])[0].is_clean


def test_bad_dataset_arguments() -> None:
    """Float or out-of-range ratio, bad types and a zero count are refused in French."""
    bad: list[dict[str, Any]] = [
        {"clean_ratio": 0.3},
        {"clean_ratio": Decimal("1.5")},
        {"clean_ratio": Decimal("-0.1")},
        {"clean_ratio": Decimal("NaN")},
        {"anomaly_types": ["foo"]},
        {"anomaly_types": ["wrong_vat", "wrong_vat"]},
        {"anomaly_types": []},
    ]
    for options in bad:
        with pytest.raises(ValueError, match="[a-z]"):
            generate_dataset(42, 10, **options)
    with pytest.raises(ValueError, match="scénarios"):
        generate_dataset(42, 0)
    with pytest.raises(ValueError, match="inconnu"):
        generate_scenario(42, 1, "foo")  # type: ignore[arg-type]


def test_determinism() -> None:
    """Same arguments, same objects; another seed, another dataset."""
    assert generate_dataset(42, 30) == generate_dataset(42, 30)
    assert generate_dataset(43, 30) != generate_dataset(42, 30)
    for anomaly in ANOMALY_TYPES:
        assert generate_scenario(42, 7, anomaly) == generate_scenario(42, 7, anomaly)


def test_allocation_depends_only_on_its_arguments() -> None:
    """The anomaly of an index does not depend on how the scenarios are built."""
    first = generate_dataset(42, 40)
    again = generate_dataset(42, 40, clean_ratio=Decimal("0.30"), anomaly_types=ANOMALY_TYPES)
    assert [s.anomalies for s in first] == [s.anomalies for s in again]


# ---- validity and internal consistency (AC4, AC7)


def test_every_document_is_valid(big: list[Scenario]) -> None:
    """V01-V10 find nothing in any document, and every scenario round-trips."""
    for scenario in big:
        documents = [
            scenario.purchase_order,
            *scenario.goods_received_notes,
            scenario.invoice,
            *scenario.prior_invoices,
        ]
        for document in documents:
            result = validate_document(document)
            assert result.issues == [] and result.is_valid
            json_result = validate_document_json(document.model_dump_json())
            assert json_result.issues == [] and json_result.is_valid
        assert Scenario.model_validate_json(scenario.model_dump_json()) == scenario


def _expected_totals(data: Invoice | PurchaseOrder) -> tuple[Decimal, ...]:
    """Subtotal, tax total, total excl. and incl. tax recomputed from the lines."""
    bases: dict[Decimal, Decimal] = {}
    subtotal = Decimal(0)
    for line in data.line_items:
        assert line.quantity.value is not None and line.unit_price.value is not None
        assert line.tax_rate is not None and line.tax_rate.value is not None
        rate = line.discount_rate.value if line.discount_rate and line.discount_rate.value else 0
        gross = line.quantity.value * line.unit_price.value * (100 - Decimal(rate)) / 100
        total = gross.quantize(CENT, ROUND_HALF_UP)
        assert line.line_total.value == total
        subtotal += total
        bases[line.tax_rate.value] = bases.get(line.tax_rate.value, Decimal(0)) + total
    shipping = Decimal(0)
    if data.totals.shipping_cost is not None and data.totals.shipping_cost.value is not None:
        shipping = data.totals.shipping_cost.value
        bases[Decimal("20.00")] = bases.get(Decimal("20.00"), Decimal(0)) + shipping
    breakdown = [
        (rate, base, (base * rate / 100).quantize(CENT, ROUND_HALF_UP))
        for rate, base in sorted(bases.items(), reverse=True)
        if base != 0
    ]
    assert data.totals.tax_breakdown is not None
    assert [(e.rate, e.base, e.amount) for e in data.totals.tax_breakdown] == breakdown
    tax = sum((amount for _, _, amount in breakdown), Decimal(0))
    return subtotal, tax, subtotal + shipping, subtotal + shipping + tax


def test_totals_and_shipping_after_injection(big: list[Scenario]) -> None:
    """Totals follow the lines of each document; the invoice shipping is the order's."""
    for scenario in big:
        invoice, order = _invoice(scenario.invoice), _po(scenario.purchase_order)
        for data in (invoice, order):
            subtotal, tax, excl, incl = _expected_totals(data)
            totals = data.totals
            assert (totals.subtotal.value, totals.tax_total.value) == (subtotal, tax)
            assert (totals.total_excl_tax.value, totals.total_incl_tax.value) == (excl, incl)
        po_ship = order.totals.shipping_cost
        inv_ship = invoice.totals.shipping_cost
        assert (po_ship is None) == (inv_ship is None)
        if po_ship is not None and inv_ship is not None:
            assert po_ship.value == inv_ship.value == scenario.contract.shipping_fee
        below = order.totals.subtotal.value < scenario.contract.shipping_free_threshold  # type: ignore[operator]
        assert below == (po_ship is not None)


def test_documents_agree_except_for_the_label(big: list[Scenario]) -> None:
    """Received quantities equal the ordered ones unless the case is a partial receipt."""
    for scenario in big:
        received, _ = _received(scenario)
        partial = bool(scenario.anomalies) and scenario.anomalies[0].type == "partial_receipt"
        for line in _po(scenario.purchase_order).line_items:
            reference = line.item_reference.value
            assert reference is not None
            if not partial:
                assert received[reference] == line.quantity.value
        for note in scenario.goods_received_notes:
            for grn_line in _grn(note).line_items:
                assert grn_line.quantity.value is not None and grn_line.quantity.value > 0
                assert grn_line.quantity_rejected is not None
                assert grn_line.quantity_rejected.value is not None
                assert 0 <= grn_line.quantity_rejected.value <= grn_line.quantity.value
        assert len(scenario.goods_received_notes) == len(
            {_grn(n).grn_number.value for n in scenario.goods_received_notes}
        )
        assert _invoice(scenario.invoice).grn_number is not None
        last = _grn(scenario.goods_received_notes[-1]).grn_number.value
        assert _invoice(scenario.invoice).grn_number.value == last  # type: ignore[union-attr]


# ---- locality: the anomalous case differs from its clean twin only where allowed (AC5)


def _diff(a: Any, b: Any, path: str = "") -> list[str]:
    """Paths at which two JSON trees differ (a missing element counts as a difference)."""
    if isinstance(a, dict) and isinstance(b, dict):
        out: list[str] = []
        for key in sorted(set(a) | set(b)):
            out += _diff(a.get(key), b.get(key), f"{path}.{key}" if path else key)
        return out
    if isinstance(a, list) and isinstance(b, list):
        out = []
        for i in range(max(len(a), len(b))):
            left = a[i] if i < len(a) else None
            right = b[i] if i < len(b) else None
            out += _diff(left, right, f"{path}[{i}]")
        return out
    return [] if a == b else [path]


def _envelope(doc: ExtractedDocument) -> dict[str, Any]:
    """Envelope of a document without its payload and its hash."""
    return doc.model_dump(exclude={"data", "file_sha256"})


_ALLOWED_INVOICE_FIELDS: dict[str, tuple[str, ...]] = {
    "price_increase": (r"unit_price", r"line_total"),
    "excess_quantity": (r"quantity", r"line_total"),
    "partial_receipt": (),
    "contract_discount": (r"discount_rate", r"line_total", r"quantity"),
    "wrong_vat": (r"tax_rate",),
    "unknown_line": (r"",),
    "duplicate": (),
    "currency_mismatch": (),
}


@pytest.mark.parametrize("anomaly", ANOMALY_TYPES)
def test_locality(anomaly: AnomalyType) -> None:
    """Only the documents and fields of the catalogue differ from the clean twin."""
    for index in range(1, 16):
        clean = generate_scenario(42, index)
        dirty = generate_scenario(42, index, anomaly)
        assert dirty.case_id == clean.case_id and dirty.contract == clean.contract
        assert dirty.scenario_id == clean.scenario_id and not dirty.is_clean
        assert len(dirty.anomalies) == 1 and dirty.anomalies[0].type == anomaly
        assert clean.is_clean and clean.anomalies == [] and clean.prior_invoices == []
        assert bool(dirty.prior_invoices) == (anomaly == "duplicate")
        label = dirty.anomalies[0]
        if anomaly != "contract_discount":
            assert _po(dirty.purchase_order) == _po(clean.purchase_order)
            assert dirty.purchase_order == clean.purchase_order
        if anomaly not in ("contract_discount", "partial_receipt"):
            assert dirty.goods_received_notes == clean.goods_received_notes
        if anomaly == "partial_receipt":
            assert len(dirty.goods_received_notes) == len(clean.goods_received_notes)
            for new, old in zip(
                dirty.goods_received_notes, clean.goods_received_notes, strict=True
            ):
                assert _envelope(new) == _envelope(old)
                assert _grn(new).grn_number == _grn(old).grn_number
        assert _envelope(dirty.invoice) == _envelope(clean.invoice)
        differences = _diff(
            dirty.invoice.data.model_dump(),  # type: ignore[union-attr]
            clean.invoice.data.model_dump(),  # type: ignore[union-attr]
        )
        if anomaly in ("partial_receipt", "duplicate"):
            assert differences == []
            assert dirty.invoice.file_sha256 == clean.invoice.file_sha256
            continue
        assert differences and dirty.invoice.file_sha256 != clean.invoice.file_sha256
        line = (label.line_number or 1) - 1
        fields = "|".join(_ALLOWED_INVOICE_FIELDS[anomaly])
        allowed = [r"totals\..*"]
        if anomaly == "currency_mismatch":
            allowed = [r"currency\..*"]
        elif anomaly == "unknown_line":
            allowed.append(rf"line_items\[{line}\].*")
        else:
            allowed.append(rf"line_items\[{line}\]\.({fields})(\..*)?")
        for path in differences:
            assert any(re.fullmatch(pattern, path) for pattern in allowed), path


def test_contract_discount_changes_order_only_when_needed(big: list[Scenario]) -> None:
    """When no line qualified, the order and receipts are rebuilt; otherwise they are intact."""
    rebuilt = untouched = 0
    for index in range(1, 80):
        clean = generate_scenario(42, index)
        dirty = generate_scenario(42, index, "contract_discount")
        if dirty.purchase_order == clean.purchase_order:
            untouched += 1
            assert dirty.goods_received_notes == clean.goods_received_notes
        else:
            rebuilt += 1
            assert _po(dirty.purchase_order).po_number == _po(clean.purchase_order).po_number
    assert rebuilt >= 1 and untouched >= 1


# ---- label truth (AC6)


def test_labels_point_to_real_values(big: list[Scenario]) -> None:
    """Each label names an existing line and field whose value is the label's actual value."""
    for scenario in big:
        for label in scenario.anomalies:
            assert label.document == "invoice" and label.description
            payload = _invoice(scenario.invoice).model_dump()
            if label.line_number is not None:
                assert f"line_items[{label.line_number - 1}]" in (label.field or "")
                assert label.line_number <= len(payload["line_items"])
            found = _resolve(payload, label.field or "")
            if label.type == "duplicate":
                assert found == label.actual
            elif label.type == "contract_discount":
                assert found is None and label.actual is None
            else:
                assert found == label.actual, label.type


def test_price_increase(big: list[Scenario]) -> None:
    """Invoiced price above the order price, which is the contract price."""
    cases = _by_type(big, "price_increase")
    assert cases
    for s in cases:
        label = s.anomalies[0]
        i = (label.line_number or 0) - 1
        inv, po = _invoice(s.invoice).line_items[i], _po(s.purchase_order).line_items[i]
        contract = {p.item_reference: p.unit_price for p in s.contract.prices}
        assert inv.unit_price.value is not None and po.unit_price.value is not None
        assert inv.unit_price.value >= po.unit_price.value + CENT
        assert po.unit_price.value == contract[po.item_reference.value or ""] == label.expected
        assert label.actual == inv.unit_price.value


def test_excess_quantity(big: list[Scenario]) -> None:
    """Invoiced quantity above the received quantity, which equals the ordered one."""
    cases = _by_type(big, "excess_quantity")
    assert cases
    for s in cases:
        label = s.anomalies[0]
        i = (label.line_number or 0) - 1
        inv, po = _invoice(s.invoice).line_items[i], _po(s.purchase_order).line_items[i]
        received, _ = _received(s)
        got = received[po.item_reference.value or ""]
        assert inv.quantity.value is not None and inv.quantity.value > got == po.quantity.value
        assert label.expected == got and label.actual == inv.quantity.value


def test_partial_receipt_both_variants(big: list[Scenario]) -> None:
    """Accepted quantity below the invoiced one; short deliveries and rejections both occur."""
    cases = _by_type(big, "partial_receipt")
    short = rejection = 0
    for s in cases:
        label = s.anomalies[0]
        i = (label.line_number or 0) - 1
        inv, po = _invoice(s.invoice).line_items[i], _po(s.purchase_order).line_items[i]
        reference = po.item_reference.value or ""
        received, rejected = _received(s)
        accepted = received[reference] - rejected.get(reference, Decimal(0))
        assert inv.quantity.value == po.quantity.value
        assert accepted < (inv.quantity.value or 0)
        assert label.expected == accepted and label.actual == inv.quantity.value
        if rejected.get(reference, Decimal(0)) > 0:
            rejection += 1
            conditions = [
                line.condition.value
                for note in s.goods_received_notes
                for line in _grn(note).line_items
                if line.condition is not None and line.item_reference.value == reference
            ]
            assert "damaged" in conditions
        else:
            short += 1
            assert received[reference] < (po.quantity.value or 0)
    assert short >= 1 and rejection >= 1


def test_partial_receipt_never_empties_a_note() -> None:
    """Every index of several seeds keeps at least one line per note and a positive gap."""
    for seed in (1, 2, 3):
        for index in range(1, 60):
            s = generate_scenario(seed, index, "partial_receipt")
            assert all(_grn(n).line_items for n in s.goods_received_notes)
            label = s.anomalies[0]
            assert (label.expected or 0) < (label.actual or 0)  # type: ignore[operator]


def test_contract_discount(big: list[Scenario]) -> None:
    """Discounted order line at or above the threshold; the invoice omits the discount."""
    cases = _by_type(big, "contract_discount")
    assert cases
    for s in cases:
        label = s.anomalies[0]
        i = (label.line_number or 0) - 1
        inv, po = _invoice(s.invoice).line_items[i], _po(s.purchase_order).line_items[i]
        assert po.discount_rate is not None
        assert po.discount_rate.value == s.contract.volume_discount_rate == label.expected
        assert po.quantity.value is not None
        assert po.quantity.value >= s.contract.volume_discount_threshold
        assert inv.discount_rate is None and label.actual is None
        assert inv.line_total.value is not None and po.line_total.value is not None
        assert inv.line_total.value > po.line_total.value
        assert inv.quantity.value == po.quantity.value
        received, _ = _received(s)
        assert received[po.item_reference.value or ""] == po.quantity.value


def test_wrong_vat(big: list[Scenario]) -> None:
    """Invoiced VAT rate different from the order's, both Moroccan rates."""
    cases = _by_type(big, "wrong_vat")
    assert cases
    for s in cases:
        label = s.anomalies[0]
        i = (label.line_number or 0) - 1
        inv, po = _invoice(s.invoice).line_items[i], _po(s.purchase_order).line_items[i]
        assert inv.tax_rate is not None and po.tax_rate is not None
        assert inv.tax_rate.value != po.tax_rate.value
        assert {inv.tax_rate.value, po.tax_rate.value} <= MORO_RATES
        assert label.expected == po.tax_rate.value and label.actual == inv.tax_rate.value


def test_unknown_line(big: list[Scenario]) -> None:
    """The extra last line is neither ordered, nor under contract, nor received."""
    cases = _by_type(big, "unknown_line")
    assert cases
    for s in cases:
        label = s.anomalies[0]
        invoice, po = _invoice(s.invoice), _po(s.purchase_order)
        assert label.line_number == len(invoice.line_items) == len(po.line_items) + 1
        reference = invoice.line_items[-1].item_reference.value
        assert reference == label.actual and label.expected is None
        assert reference not in {ln.item_reference.value for ln in po.line_items}
        assert reference not in {p.item_reference for p in s.contract.prices}
        assert reference not in _received(s)[0]
        assert invoice.line_items[-1].discount_rate is None


def _evidence_ids(doc: ExtractedDocument) -> set[uuid.UUID]:
    """Every evidence ``document_id`` found in the payload of a document."""
    found: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if "document_id" in node:
                found.add(node["document_id"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(doc.data.model_dump(mode="json"))
    return {uuid.UUID(value) for value in found}


def _without_evidence_ids(data: Invoice) -> str:
    """Invoice payload JSON with the evidence document identifiers removed."""
    return re.sub(r'"document_id":"[0-9a-f-]+"', "", data.model_dump_json())


def test_evidence_points_to_its_own_document(big: list[Scenario]) -> None:
    """Every extracted field cites the document that carries it, prior invoices included."""
    for s in big:
        for doc in [s.purchase_order, s.invoice, *s.goods_received_notes, *s.prior_invoices]:
            assert _evidence_ids(doc) == {doc.document_id}


def test_duplicate_both_variants(big: list[Scenario]) -> None:
    """The earlier copy has the same supplier and number; both variants occur."""
    cases = _by_type(big, "duplicate")
    exact = redated = 0
    for s in cases:
        (prior,) = s.prior_invoices
        invoice, earlier = _invoice(s.invoice), _invoice(prior)
        assert earlier.supplier.name.value == invoice.supplier.name.value
        assert earlier.invoice_number.value == invoice.invoice_number.value
        assert s.anomalies[0].actual == invoice.invoice_number.value
        assert prior.case_id != s.case_id and prior.document_id != s.invoice.document_id
        assert prior.file_name == "prior_invoice_1.json"
        assert prior.processed_at < s.invoice.processed_at
        assert earlier.totals.total_incl_tax.value == invoice.totals.total_incl_tax.value
        assert earlier.totals.tax_breakdown == invoice.totals.tax_breakdown
        last = _grn(s.goods_received_notes[-1]).grn_date.value
        assert earlier.invoice_date.value is not None and last is not None
        assert earlier.invoice_date.value >= last
        assert _evidence_ids(prior) == {prior.document_id}
        if prior.file_sha256 == s.invoice.file_sha256:
            exact += 1
            assert _without_evidence_ids(earlier) == _without_evidence_ids(invoice)
        else:
            redated += 1
            assert earlier.invoice_date.value < (invoice.invoice_date.value or last)
    assert exact >= 1 and redated >= 1


def test_currency_mismatch(big: list[Scenario]) -> None:
    """Invoice currency different from the order and contract currency."""
    cases = _by_type(big, "currency_mismatch")
    assert cases
    for s in cases:
        po_currency = _po(s.purchase_order).currency.value
        currency = _invoice(s.invoice).currency.value
        assert currency != po_currency == s.contract.currency
        assert {currency, po_currency} <= {"MAD", "EUR", "USD"}
        assert s.anomalies[0].expected == po_currency and s.anomalies[0].actual == currency


# ---- models (AC8)


def test_scenario_rules_for_labels_and_prior_invoices() -> None:
    """One label for a dirty case; prior invoices exactly for duplicates, from another case."""
    duplicate = generate_scenario(42, 1, "duplicate")
    plain = generate_scenario(42, 1, "wrong_vat")
    data = duplicate.model_dump()
    assert Scenario.model_validate(data) == duplicate

    def invalid(**changes: Any) -> None:
        with pytest.raises(ValidationError):
            Scenario.model_validate({**data, **changes})

    invalid(prior_invoices=[])
    invalid(anomalies=[*data["anomalies"], *data["anomalies"]])
    invalid(prior_invoices=[duplicate.invoice.model_dump()])
    invalid(
        prior_invoices=[
            duplicate.prior_invoices[0]
            .model_copy(update={"case_id": duplicate.case_id})
            .model_dump()
        ]
    )
    invalid(
        prior_invoices=[
            duplicate.purchase_order.model_copy(
                update={"case_id": plain.purchase_order.case_id}
            ).model_dump()
        ]
    )
    invalid(
        prior_invoices=[
            duplicate.prior_invoices[0]
            .model_copy(update={"document_id": duplicate.invoice.document_id})
            .model_dump()
        ]
    )
    with pytest.raises(ValidationError):
        Scenario.model_validate({**plain.model_dump(), "prior_invoices": data["prior_invoices"]})
    with pytest.raises(ValidationError):
        Scenario.model_validate({**plain.model_dump(), "anomalies": []})


def test_statistics() -> None:
    """All eight keys in order, zeros included, and consistent counts."""
    empty = compute_statistics([])
    assert (empty.total, empty.clean, empty.anomalous) == (0, 0, 0)
    assert list(empty.by_type) == list(ANOMALY_TYPES) and set(empty.by_type.values()) == {0}
    stats = compute_statistics(generate_dataset(42, 10, anomaly_types=["duplicate"]))
    assert stats.by_type["duplicate"] == 7 and stats.clean == 3
    assert list(stats.by_type) == list(ANOMALY_TYPES)
    assert DatasetStatistics.model_validate_json(stats.model_dump_json()) == stats
    with pytest.raises(ValidationError):
        DatasetStatistics(total=1, clean=1, anomalous=0, by_type={"duplicate": 0})
