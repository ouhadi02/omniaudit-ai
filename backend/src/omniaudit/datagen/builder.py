"""Build the documents of a scenario from its plan."""

import datetime as dt
import hashlib
import uuid
from decimal import Decimal
from typing import Literal

from omniaudit.datagen.catalogue import BUYER, SupplierProfile
from omniaudit.datagen.models import GENERATOR_VERSION, Scenario
from omniaudit.datagen.plan import (
    Amounts,
    Plan,
    PricedLine,
    compute_amounts,
    grn_number_text,
    numbered_grns,
    shipping_for,
)
from omniaudit.shared.schemas import (
    DecimalValue,
    ExtractedDocument,
    ExtractedField,
    GoodsReceivedLineItem,
    GoodsReceivedNote,
    Invoice,
    LineItem,
    Party,
    PurchaseOrder,
    TaxBreakdownEntry,
    Totals,
    normalize_party_name,
)

DocumentKind = Literal["invoice", "purchase_order", "goods_received_note"]


def _text(value: str, doc_id: uuid.UUID, path: str) -> ExtractedField[str]:
    """Text field anchored to ``$.<path>`` of the structured document."""
    return ExtractedField[str].from_import(value, document_id=doc_id, locator=f"$.{path}")


def _num(value: Decimal, doc_id: uuid.UUID, path: str) -> ExtractedField[DecimalValue]:
    """Decimal field anchored to ``$.<path>`` of the structured document."""
    return ExtractedField[DecimalValue].from_import(value, document_id=doc_id, locator=f"$.{path}")


def _day(value: dt.date, doc_id: uuid.UUID, path: str) -> ExtractedField[dt.date]:
    """Date field anchored to ``$.<path>`` of the structured document."""
    return ExtractedField[dt.date].from_import(value, document_id=doc_id, locator=f"$.{path}")


def _party(name: str, address: str, country: str, ice: str, doc_id: uuid.UUID, role: str) -> Party:
    """Build a supplier or buyer from its catalogue values."""
    return Party(
        name=_text(name, doc_id, f"{role}.name"),
        normalized_name=normalize_party_name(name),
        tax_id=_text(ice, doc_id, f"{role}.tax_id"),
        address=_text(address, doc_id, f"{role}.address"),
        country=_text(country, doc_id, f"{role}.country"),
    )


def _supplier_party(supplier: SupplierProfile, doc_id: uuid.UUID) -> Party:
    """Supplier party of a document."""
    address = f"{supplier.address}, {supplier.city}"
    return _party(supplier.name, address, supplier.country, supplier.ice, doc_id, "supplier")


def _buyer_party(doc_id: uuid.UUID) -> Party:
    """Buyer party of a document."""
    address = f"{BUYER.address}, {BUYER.city}"
    return _party(BUYER.name, address, BUYER.country, BUYER.ice, doc_id, "buyer")


def _priced_items(lines: tuple[PricedLine, ...], doc_id: uuid.UUID) -> list[LineItem]:
    """Line items of a purchase order or an invoice."""
    items = []
    for i, line in enumerate(lines):
        base = f"line_items[{i}]"
        article = line.article
        discount = line.discount_rate
        items.append(
            LineItem(
                line_number=i + 1,
                item_reference=_text(article.reference, doc_id, f"{base}.item_reference"),
                description=_text(article.description, doc_id, f"{base}.description"),
                quantity=_num(line.quantity, doc_id, f"{base}.quantity"),
                unit=_text(article.unit, doc_id, f"{base}.unit"),
                unit_price=_num(line.unit_price, doc_id, f"{base}.unit_price"),
                line_total=_num(line.total, doc_id, f"{base}.line_total"),
                discount_rate=(
                    None if discount is None else _num(discount, doc_id, f"{base}.discount_rate")
                ),
                tax_rate=_num(line.tax_rate, doc_id, f"{base}.tax_rate"),
            )
        )
    return items


def _totals(amounts: Amounts, doc_id: uuid.UUID) -> Totals:
    """Totals block of a purchase order or an invoice."""
    shipping = amounts.shipping_cost
    return Totals(
        subtotal=_num(amounts.subtotal, doc_id, "totals.subtotal"),
        tax_total=_num(amounts.tax_total, doc_id, "totals.tax_total"),
        total_excl_tax=_num(amounts.total_excl_tax, doc_id, "totals.total_excl_tax"),
        total_incl_tax=_num(amounts.total_incl_tax, doc_id, "totals.total_incl_tax"),
        shipping_cost=None if shipping is None else _num(shipping, doc_id, "totals.shipping_cost"),
        tax_breakdown=[
            TaxBreakdownEntry(rate=rate, base=base, amount=amount)
            for rate, base, amount in amounts.breakdown
        ],
    )


def _envelope(
    document_type: DocumentKind,
    doc_id: uuid.UUID,
    case_id: uuid.UUID,
    file_name: str,
    day: dt.date,
    data: Invoice | PurchaseOrder | GoodsReceivedNote,
    hour: int = 9,
    file_sha256: str | None = None,
) -> ExtractedDocument:
    """Wrap a document payload in the shared extraction envelope.

    The SHA-256 is computed from ``data`` unless ``file_sha256`` is given: an exact resubmission
    is the same source file, so it keeps the hash of the original while its extracted fields
    carry its own document identifier as evidence.
    """
    digest = file_sha256 or hashlib.sha256(data.model_dump_json().encode("utf-8")).hexdigest()
    return ExtractedDocument(
        schema_version="1.0",
        document_id=doc_id,
        case_id=case_id,
        document_type=document_type,
        type_confidence=Decimal("1.00"),
        file_name=file_name,
        file_sha256=digest,
        page_count=1,
        pdf_kind="native",
        language="fr",
        processed_at=dt.datetime.combine(day, dt.time(hour, 0), tzinfo=dt.UTC),
        pipeline_version=GENERATOR_VERSION,
        data=data,
        warnings=[],
        errors=[],
    )


def _purchase_order(plan: Plan) -> ExtractedDocument:
    """Purchase order document of the plan."""
    doc_id = plan.po_id
    amounts = compute_amounts(
        plan.po_lines, shipping_for(plan.po_lines, plan.contract), plan.contract.shipping_tax_rate
    )
    data = PurchaseOrder(
        po_number=_text(plan.po_number, doc_id, "po_number"),
        po_date=_day(plan.po_date, doc_id, "po_date"),
        supplier=_supplier_party(plan.supplier, doc_id),
        buyer=_buyer_party(doc_id),
        currency=_text(plan.supplier.currency, doc_id, "currency"),
        line_items=_priced_items(plan.po_lines, doc_id),
        totals=_totals(amounts, doc_id),
        expected_delivery_date=_day(plan.grns[0].day, doc_id, "expected_delivery_date"),
        delivery_address=_text(f"{BUYER.address}, {BUYER.city}", doc_id, "delivery_address"),
        payment_terms=_text(plan.payment_terms, doc_id, "payment_terms"),
        contract_reference=_text(plan.contract.contract_reference, doc_id, "contract_reference"),
    )
    return _envelope(
        "purchase_order", doc_id, plan.case_id, "purchase_order.json", plan.po_date, data
    )


def _goods_received_notes(plan: Plan) -> list[ExtractedDocument]:
    """One goods received note per delivery that carries lines, numbered from 1."""
    notes = []
    for number, grn in numbered_grns(plan):
        doc_id = grn.doc_id
        items = []
        for position, line in enumerate(grn.lines):
            po_line = plan.po_lines[line.line_number - 1]
            base = f"line_items[{position}]"
            items.append(
                GoodsReceivedLineItem(
                    line_number=line.line_number,
                    item_reference=_text(
                        po_line.article.reference, doc_id, f"{base}.item_reference"
                    ),
                    description=_text(po_line.article.description, doc_id, f"{base}.description"),
                    quantity=_num(line.quantity, doc_id, f"{base}.quantity"),
                    unit=_text(po_line.article.unit, doc_id, f"{base}.unit"),
                    quantity_rejected=_num(line.rejected, doc_id, f"{base}.quantity_rejected"),
                    condition=_text(line.condition, doc_id, f"{base}.condition"),
                )
            )
        year, index = plan.po_date.year, plan.index
        data = GoodsReceivedNote(
            grn_number=_text(grn_number_text(plan, number), doc_id, "grn_number"),
            grn_date=_day(grn.day, doc_id, "grn_date"),
            po_number=_text(plan.po_number, doc_id, "po_number"),
            supplier=_supplier_party(plan.supplier, doc_id),
            line_items=items,
            received_by=_text(grn.receiver, doc_id, "received_by"),
            delivery_note_number=_text(
                f"BL-{year}-{index:05d}-{number}", doc_id, "delivery_note_number"
            ),
        )
        notes.append(
            _envelope(
                "goods_received_note", doc_id, plan.case_id, f"grn_{number}.json", grn.day, data
            )
        )
    return notes


def _invoice_data(plan: Plan, doc_id: uuid.UUID, day: dt.date, due: dt.date) -> Invoice:
    """Invoice payload; its shipping cost is the one of the purchase order."""
    po_shipping = shipping_for(plan.po_lines, plan.contract)
    amounts = compute_amounts(plan.invoice_lines, po_shipping, plan.contract.shipping_tax_rate)
    last_number = numbered_grns(plan)[-1][0]
    return Invoice(
        invoice_number=_text(plan.invoice_number, doc_id, "invoice_number"),
        invoice_date=_day(day, doc_id, "invoice_date"),
        supplier=_supplier_party(plan.supplier, doc_id),
        buyer=_buyer_party(doc_id),
        currency=_text(plan.invoice_currency, doc_id, "currency"),
        line_items=_priced_items(plan.invoice_lines, doc_id),
        totals=_totals(amounts, doc_id),
        due_date=_day(due, doc_id, "due_date"),
        payment_terms=_text(plan.payment_terms, doc_id, "payment_terms"),
        po_number=_text(plan.po_number, doc_id, "po_number"),
        grn_number=_text(grn_number_text(plan, last_number), doc_id, "grn_number"),
        contract_reference=_text(plan.contract.contract_reference, doc_id, "contract_reference"),
    )


def build_scenario(plan: Plan) -> Scenario:
    """Build the scenario (documents, contract, labels) described by a plan."""
    data = _invoice_data(plan, plan.invoice_id, plan.invoice_date, plan.due_date)
    invoice = _envelope(
        "invoice", plan.invoice_id, plan.case_id, "invoice.json", plan.invoice_date, data
    )
    priors: list[ExtractedDocument] = []
    if plan.prior is not None:
        prior = plan.prior
        prior_data = _invoice_data(plan, prior.doc_id, prior.invoice_date, prior.due_date)
        priors.append(
            _envelope(
                "invoice",
                prior.doc_id,
                prior.case_id,
                "prior_invoice_1.json",
                prior.invoice_date,
                prior_data,
                hour=8 if prior.exact else 9,
                file_sha256=invoice.file_sha256 if prior.exact else None,
            )
        )
    return Scenario(
        scenario_id=f"SC-{plan.index:04d}",
        seed=plan.seed,
        generator_version=GENERATOR_VERSION,
        case_id=plan.case_id,
        language="fr",
        is_clean=plan.label is None,
        anomalies=[] if plan.label is None else [plan.label],
        contract=plan.contract,
        purchase_order=_purchase_order(plan),
        goods_received_notes=_goods_received_notes(plan),
        invoice=invoice,
        prior_invoices=priors,
    )
