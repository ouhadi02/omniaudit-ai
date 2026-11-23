"""Anomaly injection: transform a clean plan so that it holds one labelled discrepancy.

Every injector draws only from its own random stream, never from the plan's, and leaves each
document internally consistent: the discrepancy lies between documents.
"""

import datetime as dt
import random
from collections.abc import Callable
from dataclasses import replace
from decimal import ROUND_HALF_UP, Decimal

from omniaudit.datagen.catalogue import ARTICLES
from omniaudit.datagen.models import AnomalyLabel, AnomalyType
from omniaudit.datagen.plan import (
    CENT,
    INTEGER_UNITS,
    MILLI,
    GrnLinePlan,
    GrnPlan,
    Plan,
    PricedLine,
    PriorInvoicePlan,
    grn_number_text,
    money,
    new_uuid,
    numbered_grns,
    priced_line,
    quantity_for,
    split_quantity,
)

VAT_RATES = (Decimal("20.00"), Decimal("14.00"), Decimal("10.00"), Decimal("7.00"), Decimal("0.00"))
CURRENCIES = ("MAD", "EUR", "USD")
_PRICE_RATES = (3, 5, 8, 10, 15)

Injector = Callable[[Plan, random.Random], Plan]


def _f(value: Decimal) -> str:
    """Plain decimal text for descriptions."""
    return format(value, "f")


def _swap(lines: tuple[PricedLine, ...], i: int, line: PricedLine) -> tuple[PricedLine, ...]:
    """Copy of ``lines`` with the line ``i`` replaced."""
    return (*lines[:i], line, *lines[i + 1 :])


def _price_increase(plan: Plan, rng: random.Random) -> Plan:
    """Invoice unit price above the contract price."""
    i = rng.randrange(len(plan.invoice_lines))
    line = plan.invoice_lines[i]
    rate = Decimal(rng.choice(_PRICE_RATES))
    price = max(money(line.unit_price * (100 + rate) / 100), line.unit_price + CENT)
    new = priced_line(
        line.article, line.quantity, line.discount_rate, unit_price=price, tax_rate=line.tax_rate
    )
    label = AnomalyLabel(
        type="price_increase",
        document="invoice",
        line_number=i + 1,
        field=f"line_items[{i}].unit_price",
        expected=line.unit_price,
        actual=price,
        description=(
            f"Prix unitaire facturé {_f(price)} au lieu du prix contractuel {_f(line.unit_price)} "
            f"pour {line.article.reference} (ligne {i + 1})"
        ),
    )
    return replace(plan, invoice_lines=_swap(plan.invoice_lines, i, new), label=label)


def _excess_quantity(plan: Plan, rng: random.Random) -> Plan:
    """Invoice quantity above the ordered and received quantity."""
    i = rng.randrange(len(plan.invoice_lines))
    line = plan.invoice_lines[i]
    if line.article.unit in INTEGER_UNITS:
        extra = rng.randint(1, max(1, int(line.quantity * Decimal("0.2"))))
        quantity = (line.quantity + extra).quantize(MILLI)
    else:
        percent = Decimal(rng.randint(500, 2000)).scaleb(-2)
        quantity = (line.quantity * (100 + percent) / 100).quantize(MILLI, rounding=ROUND_HALF_UP)
        if quantity <= line.quantity:
            quantity = line.quantity + MILLI
    new = priced_line(
        line.article,
        quantity,
        line.discount_rate,
        unit_price=line.unit_price,
        tax_rate=line.tax_rate,
    )
    label = AnomalyLabel(
        type="excess_quantity",
        document="invoice",
        line_number=i + 1,
        field=f"line_items[{i}].quantity",
        expected=line.quantity,
        actual=quantity,
        description=(
            f"Quantité facturée {_f(quantity)} supérieure à la quantité reçue {_f(line.quantity)} "
            f"pour {line.article.reference} (ligne {i + 1})"
        ),
    )
    return replace(plan, invoice_lines=_swap(plan.invoice_lines, i, new), label=label)


def _short_delivery(
    plan: Plan, rng: random.Random, number: int
) -> tuple[tuple[GrnPlan, ...], int] | None:
    """Reduce the line ``number`` in the last delivery that can lose a drawn shortfall.

    Returns the new deliveries and the 1-based number of the changed note, or ``None`` when no
    shortfall of at least one step (at most half of the ordered quantity) is possible.
    """
    ordered = plan.po_lines[number - 1].quantity
    integer = plan.po_lines[number - 1].article.unit in INTEGER_UNITS
    step = Decimal(1) if integer else MILLI
    most = int(ordered / 2 / step)
    if most < 1:
        return None
    shortfall = (step * rng.randint(1, most)).quantize(MILLI)
    for note_number, grn in reversed(numbered_grns(plan)):
        carried = next((ln for ln in grn.lines if ln.line_number == number), None)
        if carried is None:
            continue
        if carried.quantity > shortfall or (carried.quantity == shortfall and len(grn.lines) > 1):
            lines = tuple(
                replace(ln, quantity=ln.quantity - shortfall) if ln is carried else ln
                for ln in grn.lines
                if ln is not carried or carried.quantity > shortfall
            )
            return tuple(replace(g, lines=lines) if g is grn else g for g in plan.grns), note_number
    return None


def _rejection(plan: Plan, rng: random.Random, number: int) -> tuple[tuple[GrnPlan, ...], int]:
    """Mark a drawn quantity of the line ``number`` as rejected (damaged) in one delivery."""
    options = [
        (note_number, grn, ln)
        for note_number, grn in numbered_grns(plan)
        for ln in grn.lines
        if ln.line_number == number
    ]
    note_number, grn, carried = rng.choice(options)
    integer = plan.po_lines[number - 1].article.unit in INTEGER_UNITS
    if integer:
        rejected = Decimal(rng.randint(1, int(carried.quantity)))
    else:
        rejected = Decimal(rng.randint(1, int(carried.quantity.scaleb(3)))).scaleb(-3)
    changed = replace(carried, rejected=rejected.quantize(MILLI), condition="damaged")
    lines = tuple(changed if ln is carried else ln for ln in grn.lines)
    return tuple(replace(g, lines=lines) if g is grn else g for g in plan.grns), note_number


def _partial_receipt(plan: Plan, rng: random.Random) -> Plan:
    """Receipts lower than the invoiced (= ordered) quantity: short delivery or rejection."""
    i = rng.randrange(len(plan.invoice_lines))
    number = i + 1
    variant = rng.choice(["short", "rejection"])
    outcome = _short_delivery(plan, rng, number) if variant == "short" else None
    if outcome is None:
        variant = "rejection"
        grns, note_number = _rejection(plan, rng, number)
    else:
        grns, note_number = outcome
    accepted = Decimal(0)
    for grn in grns:
        for ln in grn.lines:
            if ln.line_number == number:
                accepted += ln.quantity - ln.rejected
    invoiced = plan.invoice_lines[i].quantity
    how = "livraison incomplète" if variant == "short" else "marchandise refusée (état « damaged »)"
    label = AnomalyLabel(
        type="partial_receipt",
        document="invoice",
        line_number=number,
        field=f"line_items[{i}].quantity",
        expected=accepted.quantize(MILLI),
        actual=invoiced,
        description=(
            f"Quantité facturée {_f(invoiced)} supérieure à la quantité acceptée "
            f"{_f(accepted.quantize(MILLI))} pour {plan.invoice_lines[i].article.reference} "
            f"(ligne {number}) : {how} sur le bon de réception "
            f"{grn_number_text(plan, note_number)}"
        ),
    )
    return replace(plan, grns=grns, label=label)


def _contract_discount(plan: Plan, rng: random.Random) -> Plan:
    """The contract volume discount is not applied on the invoice."""
    contract = plan.contract
    po_lines, grns = plan.po_lines, plan.grns
    qualifying = [i for i, ln in enumerate(po_lines) if ln.discount_rate is not None]
    if qualifying:
        i = rng.choice(qualifying)
    else:
        i = rng.randrange(len(po_lines))
        article = po_lines[i].article
        quantity = contract.volume_discount_threshold
        if article.unit not in INTEGER_UNITS:
            quantity += Decimal(rng.randint(0, 10000)).scaleb(-3)
        quantity = quantity.quantize(MILLI)
        po_lines = _swap(po_lines, i, priced_line(article, quantity, contract.volume_discount_rate))
        parts = split_quantity(rng, quantity, article.unit, len(grns))
        grns = tuple(
            replace(
                g,
                lines=tuple(
                    sorted(
                        [
                            *(ln for ln in g.lines if ln.line_number != i + 1),
                            *(
                                [GrnLinePlan(i + 1, parts[k], Decimal("0.000"), "good")]
                                if parts[k] != 0
                                else []
                            ),
                        ],
                        key=lambda ln: ln.line_number,
                    )
                ),
            )
            for k, g in enumerate(grns)
        )
    line = po_lines[i]
    undiscounted = priced_line(line.article, line.quantity, None)
    rate = line.discount_rate
    label = AnomalyLabel(
        type="contract_discount",
        document="invoice",
        line_number=i + 1,
        field=f"line_items[{i}].discount_rate",
        expected=rate,
        actual=None,
        description=(
            f"Remise contractuelle de {_f(rate or Decimal(0))} % non appliquée pour "
            f"{line.article.reference} (ligne {i + 1}) : quantité {_f(line.quantity)} "
            f"≥ seuil {_f(contract.volume_discount_threshold)}"
        ),
    )
    return replace(
        plan,
        po_lines=po_lines,
        invoice_lines=_swap(po_lines, i, undiscounted),
        grns=grns,
        label=label,
    )


def _wrong_vat(plan: Plan, rng: random.Random) -> Plan:
    """Invoice VAT rate of one line different from the true one."""
    i = rng.randrange(len(plan.invoice_lines))
    line = plan.invoice_lines[i]
    rate = rng.choice([r for r in VAT_RATES if r != line.tax_rate])
    new = priced_line(
        line.article, line.quantity, line.discount_rate, unit_price=line.unit_price, tax_rate=rate
    )
    label = AnomalyLabel(
        type="wrong_vat",
        document="invoice",
        line_number=i + 1,
        field=f"line_items[{i}].tax_rate",
        expected=line.tax_rate,
        actual=rate,
        description=(
            f"Taux de TVA facturé {_f(rate)} % au lieu de {_f(line.tax_rate)} % pour "
            f"{line.article.reference} (ligne {i + 1})"
        ),
    )
    return replace(plan, invoice_lines=_swap(plan.invoice_lines, i, new), label=label)


def _unknown_line(plan: Plan, rng: random.Random) -> Plan:
    """An extra invoice line for an article that is neither ordered nor under contract."""
    known = {ln.article.reference for ln in plan.po_lines}
    known |= {price.item_reference for price in plan.contract.prices}
    free = [a for a in ARTICLES if a.reference not in known]
    preferred = [a for a in free if a.category in plan.supplier.categories]
    article = rng.choice(preferred or free)
    quantity = quantity_for(rng, article.unit, plan.contract.volume_discount_threshold)
    n = len(plan.invoice_lines)
    label = AnomalyLabel(
        type="unknown_line",
        document="invoice",
        line_number=n + 1,
        field=f"line_items[{n}].item_reference",
        expected=None,
        actual=article.reference,
        description=(
            f"Ligne {n + 1} facturée pour l'article {article.reference}, absent du bon de "
            "commande, du contrat et des réceptions"
        ),
    )
    lines = (*plan.invoice_lines, priced_line(article, quantity, None))
    return replace(plan, invoice_lines=lines, label=label)


def _duplicate(plan: Plan, rng: random.Random) -> Plan:
    """The same invoice was already registered: exactly, or re-dated with the same number."""
    exact = rng.choice([True, False])
    doc_id, case_id = new_uuid(rng), new_uuid(rng)
    last_grn_day = numbered_grns(plan)[-1][1].day
    shift = 0
    if not exact:
        shift = rng.randint(1, min(15, (plan.invoice_date - last_grn_day).days))
    delta = dt.timedelta(days=shift)
    prior = PriorInvoicePlan(
        doc_id, case_id, plan.invoice_date - delta, plan.due_date - delta, exact
    )
    how = (
        "renvoi à l'identique de la même facture"
        if exact
        else f"même numéro, daté de {shift} jour(s) plus tôt"
    )
    label = AnomalyLabel(
        type="duplicate",
        document="invoice",
        field="invoice_number",
        expected=None,
        actual=plan.invoice_number,
        description=f"Facture {plan.invoice_number} déjà enregistrée : {how}",
    )
    return replace(plan, prior=prior, label=label)


def _currency_mismatch(plan: Plan, rng: random.Random) -> Plan:
    """Invoice currency different from the purchase order and contract currency."""
    currency = rng.choice([c for c in CURRENCIES if c != plan.supplier.currency])
    label = AnomalyLabel(
        type="currency_mismatch",
        document="invoice",
        field="currency",
        expected=plan.supplier.currency,
        actual=currency,
        description=(
            f"Devise de la facture {currency} différente de celle du bon de commande et du "
            f"contrat ({plan.supplier.currency})"
        ),
    )
    return replace(plan, invoice_currency=currency, label=label)


_INJECTORS: dict[AnomalyType, Injector] = {
    "price_increase": _price_increase,
    "excess_quantity": _excess_quantity,
    "partial_receipt": _partial_receipt,
    "contract_discount": _contract_discount,
    "wrong_vat": _wrong_vat,
    "unknown_line": _unknown_line,
    "duplicate": _duplicate,
    "currency_mismatch": _currency_mismatch,
}


def apply_anomaly(plan: Plan, anomaly: AnomalyType) -> Plan:
    """Return ``plan`` with one anomaly injected, drawn from its own random stream."""
    if anomaly not in _INJECTORS:
        raise ValueError(f"Type d'anomalie inconnu : {anomaly!r}")
    rng = random.Random(f"{plan.seed}:{plan.index}:{anomaly}")
    return _INJECTORS[anomaly](plan, rng)
