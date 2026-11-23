"""Clean plan of a scenario: every random draw of the clean case, before any document exists."""

import datetime as dt
import random
import uuid
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from omniaudit.datagen.catalogue import (
    ARTICLES,
    BUYER,
    RECEIVERS,
    SUPPLIERS,
    Article,
    SupplierProfile,
)
from omniaudit.datagen.models import AnomalyLabel, ContractPrice, ContractTerms

CENT = Decimal("0.01")
MILLI = Decimal("0.001")
INTEGER_UNITS = frozenset({"PCE", "BOX", "PAL", "H"})
SHIPPING_TAX_RATE = Decimal("20.00")


def money(value: Decimal) -> Decimal:
    """Round an amount to two decimals, half up."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def new_uuid(rng: random.Random) -> uuid.UUID:
    """Draw a version 4 UUID from a random generator."""
    return uuid.UUID(int=rng.getrandbits(128), version=4)


@dataclass(frozen=True)
class PricedLine:
    """A priced line of a purchase order or an invoice."""

    article: Article
    quantity: Decimal
    unit_price: Decimal
    tax_rate: Decimal
    discount_rate: Decimal | None
    total: Decimal


def priced_line(
    article: Article,
    quantity: Decimal,
    discount_rate: Decimal | None,
    *,
    unit_price: Decimal | None = None,
    tax_rate: Decimal | None = None,
) -> PricedLine:
    """Build a line; the total is ``quantity x unit_price`` minus the discount, rounded."""
    price = article.unit_price if unit_price is None else unit_price
    gross = quantity * price
    total = money(gross if discount_rate is None else gross * (100 - discount_rate) / 100)
    rate = article.tax_rate if tax_rate is None else tax_rate
    return PricedLine(article, quantity, price, rate, discount_rate, total)


@dataclass(frozen=True)
class Amounts:
    """Document totals of the ground truth."""

    subtotal: Decimal
    shipping_cost: Decimal | None
    total_excl_tax: Decimal
    breakdown: tuple[tuple[Decimal, Decimal, Decimal], ...]
    tax_total: Decimal
    total_incl_tax: Decimal


def shipping_for(lines: tuple[PricedLine, ...], contract: ContractTerms) -> Decimal | None:
    """Shipping fee of a purchase order: none once the subtotal reaches the free threshold."""
    subtotal = sum((line.total for line in lines), Decimal(0))
    return None if subtotal >= contract.shipping_free_threshold else contract.shipping_fee


def compute_amounts(
    lines: tuple[PricedLine, ...], shipping: Decimal | None, ship_rate: Decimal
) -> Amounts:
    """Compute subtotal, tax breakdown and totals from the lines and a given shipping cost."""
    subtotal = sum((line.total for line in lines), Decimal(0))
    bases: dict[Decimal, Decimal] = {}
    for line in lines:
        bases[line.tax_rate] = bases.get(line.tax_rate, Decimal(0)) + line.total
    if shipping is not None:
        bases[ship_rate] = bases.get(ship_rate, Decimal(0)) + shipping
    breakdown = tuple(
        (rate, base, money(base * rate / 100))
        for rate, base in sorted(bases.items(), reverse=True)
        if base != 0
    )
    total_excl = subtotal + (shipping or Decimal(0))
    tax_total = sum((amount for _, _, amount in breakdown), Decimal(0))
    return Amounts(subtotal, shipping, total_excl, breakdown, tax_total, total_excl + tax_total)


@dataclass(frozen=True)
class GrnLinePlan:
    """A received line: ``line_number`` is the number of the purchase order line."""

    line_number: int
    quantity: Decimal
    rejected: Decimal
    condition: str


@dataclass(frozen=True)
class GrnPlan:
    """A delivery. A delivery without any line produces no document."""

    doc_id: uuid.UUID
    day: dt.date
    receiver: str
    lines: tuple[GrnLinePlan, ...]


@dataclass(frozen=True)
class PriorInvoicePlan:
    """An earlier registration of the invoice (``duplicate`` anomaly)."""

    doc_id: uuid.UUID
    case_id: uuid.UUID
    invoice_date: dt.date
    due_date: dt.date
    exact: bool


@dataclass(frozen=True)
class Plan:
    """Everything needed to build a scenario; anomalies transform it before the build."""

    seed: int
    index: int
    supplier: SupplierProfile
    contract: ContractTerms
    case_id: uuid.UUID
    po_id: uuid.UUID
    po_date: dt.date
    po_number: str
    invoice_id: uuid.UUID
    invoice_number: str
    invoice_date: dt.date
    due_date: dt.date
    payment_terms: str
    po_lines: tuple[PricedLine, ...]
    invoice_lines: tuple[PricedLine, ...]
    grns: tuple[GrnPlan, ...]
    invoice_currency: str
    prior: PriorInvoicePlan | None = None
    label: AnomalyLabel | None = None


def numbered_grns(plan: Plan) -> list[tuple[int, GrnPlan]]:
    """Deliveries that carry lines, with their 1-based document number."""
    return [(n, g) for n, g in enumerate((g for g in plan.grns if g.lines), start=1)]


def grn_number_text(plan: Plan, number: int) -> str:
    """Business number of the ``number``-th goods received note of the case."""
    return f"BR-{plan.po_date.year}-{plan.index:05d}-{number}"


def quantity_for(rng: random.Random, unit: str, threshold: Decimal) -> Decimal:
    """Draw an ordered quantity: whole units for countable units, 3 decimals otherwise."""
    if unit in ("PCE", "BOX"):
        if rng.random() < 0.3:
            whole = rng.randint(int(threshold), int(threshold) * 3)
        else:
            whole = rng.randint(1, 30)
        return Decimal(whole).quantize(MILLI)
    if unit == "PAL":
        return Decimal(rng.randint(1, 8)).quantize(MILLI)
    if unit == "H":
        return Decimal(rng.randint(2, 40)).quantize(MILLI)
    return Decimal(rng.randint(1000, 80000)).scaleb(-3).quantize(MILLI)


def split_quantity(rng: random.Random, quantity: Decimal, unit: str, parts: int) -> list[Decimal]:
    """Split a quantity over ``parts`` deliveries; the pieces sum exactly to the quantity."""
    decimal_unit = unit not in INTEGER_UNITS
    steps = int(quantity.scaleb(3)) if decimal_unit else int(quantity)
    used = min(parts, steps)
    cuts = sorted(rng.sample(range(1, steps), used - 1))
    sizes = [b - a for a, b in zip([0, *cuts], [*cuts, steps], strict=True)]
    slots = sorted(rng.sample(range(parts), used))
    result = [Decimal(0).quantize(MILLI)] * parts
    for slot, size in zip(slots, sizes, strict=True):
        result[slot] = Decimal(size).scaleb(-3 if decimal_unit else 0).quantize(MILLI)
    return result


def draw_plan(seed: int, index: int) -> Plan:
    """Draw the clean plan number ``index`` (1-based) of the dataset ``seed``."""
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

    threshold = Decimal(rng.choice([20, 50, 100])).quantize(MILLI)
    discount = Decimal(rng.choice(["5.00", "7.50", "10.00"]))
    free_from = Decimal(rng.choice([1000, 2500, 5000, 10000])).quantize(CENT)
    fee = Decimal(rng.choice([50, 90, 150, 300])).quantize(CENT)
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
        shipping_tax_rate=SHIPPING_TAX_RATE,
        payment_days=payment_days,
        late_penalty_rate=Decimal(rng.choice(["0.50", "1.00", "1.50"])),
    )

    lines: list[PricedLine] = []
    for article in chosen:
        quantity = quantity_for(rng, article.unit, threshold)
        lines.append(priced_line(article, quantity, discount if quantity >= threshold else None))
    po_lines = tuple(lines)

    splits = [split_quantity(rng, ln.quantity, ln.article.unit, grn_count) for ln in lines]
    case_id = new_uuid(rng)
    po_id = new_uuid(rng)
    grns: list[GrnPlan] = []
    for k in range(grn_count):
        grn_lines = tuple(
            GrnLinePlan(number, parts[k], Decimal("0.000"), "good")
            for number, parts in enumerate(splits, start=1)
            if parts[k] != 0
        )
        grns.append(GrnPlan(new_uuid(rng), grn_dates[k], rng.choice(RECEIVERS), grn_lines))
    invoice_id = new_uuid(rng)
    return Plan(
        seed=seed,
        index=index,
        supplier=supplier,
        contract=contract,
        case_id=case_id,
        po_id=po_id,
        po_date=po_date,
        po_number=f"PO-{po_date.year}-{index:05d}",
        invoice_id=invoice_id,
        invoice_number=f"FAC-{invoice_date.year}-{index:05d}",
        invoice_date=invoice_date,
        due_date=due_date,
        payment_terms=f"{payment_days} jours date de facture",
        po_lines=po_lines,
        invoice_lines=po_lines,
        grns=tuple(grns),
        invoice_currency=supplier.currency,
    )
