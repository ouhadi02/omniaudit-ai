"""Deterministic generation of clean audit scenarios from a seed."""

import datetime as dt
import hashlib
import random
import uuid
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from omniaudit.datagen.catalogue import (
    ARTICLES,
    BUYER,
    RECEIVERS,
    SUPPLIERS,
    Article,
    SupplierProfile,
)
from omniaudit.datagen.models import (
    GENERATOR_VERSION,
    ContractPrice,
    ContractTerms,
    Scenario,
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

_CENT = Decimal("0.01")
_MILLI = Decimal("0.001")
_INTEGER_UNITS = frozenset({"PCE", "BOX", "PAL", "H"})
DocumentKind = Literal["invoice", "purchase_order", "goods_received_note"]


def _money(value: Decimal) -> Decimal:
    """Round an amount to two decimals, half up."""
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _text(value: str, doc_id: uuid.UUID, path: str) -> ExtractedField[str]:
    """Text field anchored to ``$.<path>`` of the structured document."""
    return ExtractedField[str].from_import(value, document_id=doc_id, locator=f"$.{path}")


def _num(value: Decimal, doc_id: uuid.UUID, path: str) -> ExtractedField[DecimalValue]:
    """Decimal field anchored to ``$.<path>`` of the structured document."""
    return ExtractedField[DecimalValue].from_import(value, document_id=doc_id, locator=f"$.{path}")


def _day(value: dt.date, doc_id: uuid.UUID, path: str) -> ExtractedField[dt.date]:
    """Date field anchored to ``$.<path>`` of the structured document."""
    return ExtractedField[dt.date].from_import(value, document_id=doc_id, locator=f"$.{path}")


@dataclass(frozen=True)
class _Line:
    """A priced line of the ground truth."""

    article: Article
    quantity: Decimal
    discount_rate: Decimal | None
    total: Decimal


@dataclass(frozen=True)
class _Amounts:
    """Document totals of the ground truth."""

    subtotal: Decimal
    shipping_cost: Decimal | None
    total_excl_tax: Decimal
    breakdown: tuple[tuple[Decimal, Decimal, Decimal], ...]
    tax_total: Decimal
    total_incl_tax: Decimal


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


def _quantity(rng: random.Random, unit: str, threshold: Decimal) -> Decimal:
    """Draw an ordered quantity: whole units for countable units, 3 decimals otherwise."""
    if unit in ("PCE", "BOX"):
        if rng.random() < 0.3:
            whole = rng.randint(int(threshold), int(threshold) * 3)
        else:
            whole = rng.randint(1, 30)
        return Decimal(whole).quantize(_MILLI)
    if unit == "PAL":
        return Decimal(rng.randint(1, 8)).quantize(_MILLI)
    if unit == "H":
        return Decimal(rng.randint(2, 40)).quantize(_MILLI)
    return Decimal(rng.randint(1000, 80000)).scaleb(-3).quantize(_MILLI)


def _amounts(lines: list[_Line], fee: Decimal, free_from: Decimal, ship_rate: Decimal) -> _Amounts:
    """Compute subtotal, shipping, tax breakdown and totals from the lines."""
    subtotal = sum((line.total for line in lines), Decimal(0))
    shipping = None if subtotal >= free_from else fee
    bases: dict[Decimal, Decimal] = {}
    for line in lines:
        rate = line.article.tax_rate
        bases[rate] = bases.get(rate, Decimal(0)) + line.total
    if shipping is not None:
        bases[ship_rate] = bases.get(ship_rate, Decimal(0)) + shipping
    breakdown = tuple(
        (rate, base, _money(base * rate / 100))
        for rate, base in sorted(bases.items(), reverse=True)
        if base != 0
    )
    total_excl = subtotal + (shipping or Decimal(0))
    tax_total = sum((amount for _, _, amount in breakdown), Decimal(0))
    return _Amounts(subtotal, shipping, total_excl, breakdown, tax_total, total_excl + tax_total)


def _priced_items(lines: list[_Line], doc_id: uuid.UUID) -> list[LineItem]:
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
                unit_price=_num(article.unit_price, doc_id, f"{base}.unit_price"),
                line_total=_num(line.total, doc_id, f"{base}.line_total"),
                discount_rate=(
                    None if discount is None else _num(discount, doc_id, f"{base}.discount_rate")
                ),
                tax_rate=_num(article.tax_rate, doc_id, f"{base}.tax_rate"),
            )
        )
    return items


def _totals(amounts: _Amounts, doc_id: uuid.UUID) -> Totals:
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


def _split(rng: random.Random, quantity: Decimal, unit: str, parts: int) -> list[Decimal]:
    """Split a quantity over ``parts`` deliveries; the pieces sum exactly to the quantity."""
    decimal_unit = unit not in _INTEGER_UNITS
    steps = int(quantity.scaleb(3)) if decimal_unit else int(quantity)
    used = min(parts, steps)
    cuts = sorted(rng.sample(range(1, steps), used - 1))
    sizes = [b - a for a, b in zip([0, *cuts], [*cuts, steps], strict=True)]
    slots = sorted(rng.sample(range(parts), used))
    result = [Decimal(0).quantize(_MILLI)] * parts
    for slot, size in zip(slots, sizes, strict=True):
        result[slot] = Decimal(size).scaleb(-3 if decimal_unit else 0).quantize(_MILLI)
    return result


def _envelope(
    document_type: DocumentKind,
    doc_id: uuid.UUID,
    case_id: uuid.UUID,
    file_name: str,
    day: dt.date,
    data: Invoice | PurchaseOrder | GoodsReceivedNote,
) -> ExtractedDocument:
    """Wrap a document payload in the shared extraction envelope."""
    digest = hashlib.sha256(data.model_dump_json().encode("utf-8")).hexdigest()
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
        processed_at=dt.datetime.combine(day, dt.time(9, 0), tzinfo=dt.UTC),
        pipeline_version=GENERATOR_VERSION,
        data=data,
        warnings=[],
        errors=[],
    )


def _new_uuid(rng: random.Random) -> uuid.UUID:
    """Draw a version 4 UUID from the scenario random generator."""
    return uuid.UUID(int=rng.getrandbits(128), version=4)


def generate_scenario(seed: int, index: int) -> Scenario:
    """Generate the clean scenario number ``index`` (1-based) of the dataset ``seed``.

    The result depends only on ``seed`` and ``index``.
    """
    if index < 1:
        raise ValueError("L'indice du scénario doit être supérieur ou égal à 1")
    rng = random.Random(f"{seed}:{index}")
    supplier = rng.choice(SUPPLIERS)
    pool = [a for a in ARTICLES if a.category in supplier.categories]
    chosen = rng.sample(pool, rng.randint(2, min(8, len(pool))))
    others = [a for a in pool if a not in chosen]
    extras = rng.sample(others, min(len(others), rng.randint(0, 2)))

    start = dt.date(2025, 1, 1) + dt.timedelta(days=rng.randint(0, 300))
    end = start + dt.timedelta(days=730)
    po_date = start + dt.timedelta(days=rng.randint(30, 400))
    grn_count = rng.choice([1, 1, 2, 2, 3])
    grn_dates = [po_date + dt.timedelta(days=rng.randint(5, 20))]
    for _ in range(grn_count - 1):
        grn_dates.append(grn_dates[-1] + dt.timedelta(days=rng.randint(2, 10)))
    invoice_date = grn_dates[-1] + dt.timedelta(days=rng.randint(1, 10))
    payment_days = rng.choice([30, 45, 60, 90])
    due_date = invoice_date + dt.timedelta(days=payment_days)

    threshold = Decimal(rng.choice([20, 50, 100])).quantize(_MILLI)
    discount = Decimal(rng.choice(["5.00", "7.50", "10.00"]))
    ship_rate = Decimal("20.00")
    free_from = Decimal(rng.choice([1000, 2500, 5000, 10000])).quantize(_CENT)
    fee = Decimal(rng.choice([50, 90, 150, 300])).quantize(_CENT)
    contract = ContractTerms(
        contract_reference=f"CTR-{start.year}-{index:03d}",
        supplier_name=supplier.name,
        buyer_name=BUYER.name,
        start_date=start,
        end_date=end,
        currency=supplier.currency,
        prices=[
            ContractPrice(
                item_reference=a.reference,
                description=a.description,
                unit=a.unit,
                unit_price=a.unit_price,
            )
            for a in sorted([*chosen, *extras], key=lambda a: a.reference)
        ],
        volume_discount_threshold=threshold,
        volume_discount_rate=discount,
        max_price_revision_rate=Decimal(rng.choice(["2.00", "3.00", "5.00"])),
        shipping_free_threshold=free_from,
        shipping_fee=fee,
        shipping_tax_rate=ship_rate,
        payment_days=payment_days,
        late_penalty_rate=Decimal(rng.choice(["0.50", "1.00", "1.50"])),
    )

    lines: list[_Line] = []
    for article in chosen:
        quantity = _quantity(rng, article.unit, threshold)
        rate = discount if quantity >= threshold else None
        gross = quantity * article.unit_price
        total = _money(gross if rate is None else gross * (100 - rate) / 100)
        lines.append(_Line(article, quantity, rate, total))
    amounts = _amounts(lines, fee, free_from, ship_rate)

    per_line_parts = [_split(rng, ln.quantity, ln.article.unit, grn_count) for ln in lines]
    po_number = f"PO-{po_date.year}-{index:05d}"
    invoice_number = f"FAC-{invoice_date.year}-{index:05d}"
    terms = f"{payment_days} jours date de facture"
    case_id = _new_uuid(rng)

    po_id = _new_uuid(rng)
    po_data = PurchaseOrder(
        po_number=_text(po_number, po_id, "po_number"),
        po_date=_day(po_date, po_id, "po_date"),
        supplier=_supplier_party(supplier, po_id),
        buyer=_buyer_party(po_id),
        currency=_text(supplier.currency, po_id, "currency"),
        line_items=_priced_items(lines, po_id),
        totals=_totals(amounts, po_id),
        expected_delivery_date=_day(grn_dates[0], po_id, "expected_delivery_date"),
        delivery_address=_text(f"{BUYER.address}, {BUYER.city}", po_id, "delivery_address"),
        payment_terms=_text(terms, po_id, "payment_terms"),
        contract_reference=_text(contract.contract_reference, po_id, "contract_reference"),
    )
    purchase_order = _envelope(
        "purchase_order", po_id, case_id, "purchase_order.json", po_date, po_data
    )

    notes: list[ExtractedDocument] = []
    grn_numbers: list[str] = []
    for k in range(grn_count):
        grn_id = _new_uuid(rng)
        grn_number = f"BR-{po_date.year}-{index:05d}-{len(notes) + 1}"
        items = []
        for number, (line, parts) in enumerate(zip(lines, per_line_parts, strict=True), start=1):
            if parts[k] == 0:
                continue
            base = f"line_items[{len(items)}]"
            items.append(
                GoodsReceivedLineItem(
                    line_number=number,
                    item_reference=_text(line.article.reference, grn_id, f"{base}.item_reference"),
                    description=_text(line.article.description, grn_id, f"{base}.description"),
                    quantity=_num(parts[k], grn_id, f"{base}.quantity"),
                    unit=_text(line.article.unit, grn_id, f"{base}.unit"),
                    quantity_rejected=_num(Decimal("0.000"), grn_id, f"{base}.quantity_rejected"),
                    condition=_text("good", grn_id, f"{base}.condition"),
                )
            )
        if not items:
            continue
        grn_numbers.append(grn_number)
        grn_data = GoodsReceivedNote(
            grn_number=_text(grn_number, grn_id, "grn_number"),
            grn_date=_day(grn_dates[k], grn_id, "grn_date"),
            po_number=_text(po_number, grn_id, "po_number"),
            supplier=_supplier_party(supplier, grn_id),
            line_items=items,
            received_by=_text(rng.choice(RECEIVERS), grn_id, "received_by"),
            delivery_note_number=_text(
                f"BL-{po_date.year}-{index:05d}-{len(notes) + 1}", grn_id, "delivery_note_number"
            ),
        )
        notes.append(
            _envelope(
                "goods_received_note",
                grn_id,
                case_id,
                f"grn_{len(notes) + 1}.json",
                grn_dates[k],
                grn_data,
            )
        )

    inv_id = _new_uuid(rng)
    invoice_data = Invoice(
        invoice_number=_text(invoice_number, inv_id, "invoice_number"),
        invoice_date=_day(invoice_date, inv_id, "invoice_date"),
        supplier=_supplier_party(supplier, inv_id),
        buyer=_buyer_party(inv_id),
        currency=_text(supplier.currency, inv_id, "currency"),
        line_items=_priced_items(lines, inv_id),
        totals=_totals(amounts, inv_id),
        due_date=_day(due_date, inv_id, "due_date"),
        payment_terms=_text(terms, inv_id, "payment_terms"),
        po_number=_text(po_number, inv_id, "po_number"),
        grn_number=_text(grn_numbers[-1], inv_id, "grn_number"),
        contract_reference=_text(contract.contract_reference, inv_id, "contract_reference"),
    )
    invoice = _envelope("invoice", inv_id, case_id, "invoice.json", invoice_date, invoice_data)

    return Scenario(
        scenario_id=f"SC-{index:04d}",
        seed=seed,
        generator_version=GENERATOR_VERSION,
        case_id=case_id,
        language="fr",
        is_clean=True,
        anomalies=[],
        contract=contract,
        purchase_order=purchase_order,
        goods_received_notes=notes,
        invoice=invoice,
    )


def generate_dataset(seed: int, count: int) -> list[Scenario]:
    """Generate ``count`` clean scenarios (indexes ``1..count``) for ``seed``."""
    if count < 1:
        raise ValueError("Le nombre de scénarios doit être supérieur ou égal à 1")
    return [generate_scenario(seed, index) for index in range(1, count + 1)]
