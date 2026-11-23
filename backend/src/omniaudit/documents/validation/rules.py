"""Validation rules V01-V09: pure functions returning typed issues, in document order."""

from decimal import MAX_EMAX, MAX_PREC, MIN_EMIN, Context, Decimal

from omniaudit.documents.validation.currencies import ISO_4217_CODES
from omniaudit.documents.validation.issues import (
    DEFAULT_TOLERANCES,
    ValidationIssue,
    ValidationTolerances,
    make_issue,
)
from omniaudit.documents.validation.units import normalize_unit
from omniaudit.shared.schemas import (
    ExtractedField,
    GoodsReceivedNote,
    Invoice,
    LineItem,
    PurchaseOrder,
)

DocumentData = Invoice | PurchaseOrder | GoodsReceivedNote
"""Business payload of an extracted document."""

Path = tuple[str | int, ...]

_EXACT = Context(prec=MAX_PREC, Emax=MAX_EMAX, Emin=MIN_EMIN)
"""Arithmetic context that never rounds, whatever the ambient context of the caller."""


def _dotted(path: Path) -> str:
    """Readable form of a path, e.g. ``line_items[0].unit``."""
    text = ""
    for part in path:
        text += f"[{part}]" if isinstance(part, int) else f"{'.' if text else ''}{part}"
    return text


def _fmt(value: Decimal) -> str:
    """Plain decimal text (no exponent, no float)."""
    return format(value, "f")


def _priced_lines(data: DocumentData) -> list[tuple[int, LineItem]]:
    """Indexed lines of an invoice or a purchase order (empty for a goods received note)."""
    if isinstance(data, Invoice | PurchaseOrder):
        return list(enumerate(data.line_items))
    return []


def check_required_fields(data: DocumentData) -> list[ValidationIssue]:
    """V01: report every required field whose status is ``missing``."""
    issues: list[ValidationIssue] = []

    def check(field: ExtractedField, path: Path) -> None:
        if field.status == "missing":
            issues.append(
                make_issue("V01", path, f"Champ obligatoire absent du document : {_dotted(path)}")
            )

    if isinstance(data, Invoice):
        check(data.invoice_number, ("invoice_number",))
        check(data.invoice_date, ("invoice_date",))
    elif isinstance(data, PurchaseOrder):
        check(data.po_number, ("po_number",))
        check(data.po_date, ("po_date",))
    else:
        check(data.grn_number, ("grn_number",))
        check(data.grn_date, ("grn_date",))
        check(data.po_number, ("po_number",))
    check(data.supplier.name, ("supplier", "name"))
    if not isinstance(data, GoodsReceivedNote):
        check(data.buyer.name, ("buyer", "name"))
        check(data.currency, ("currency",))

    for i, line in enumerate(data.line_items):
        base: Path = ("line_items", i)
        check(line.item_reference, (*base, "item_reference"))
        check(line.description, (*base, "description"))
        check(line.quantity, (*base, "quantity"))
        check(line.unit, (*base, "unit"))
        if isinstance(line, LineItem):
            check(line.unit_price, (*base, "unit_price"))
            check(line.line_total, (*base, "line_total"))

    if not isinstance(data, GoodsReceivedNote):
        for name in ("subtotal", "tax_total", "total_excl_tax", "total_incl_tax"):
            check(getattr(data.totals, name), ("totals", name))
    return issues


def check_currency(data: DocumentData) -> list[ValidationIssue]:
    """V02: the currency of an invoice or a purchase order must be an ISO 4217 code."""
    if isinstance(data, GoodsReceivedNote):
        return []
    value = data.currency.value
    if value is None or value in ISO_4217_CODES:
        return []
    return [
        make_issue(
            "V02", ("currency",), f"Devise {value!r} absente de la norme ISO 4217 (ex. MAD, EUR)"
        )
    ]


def check_dates(data: DocumentData) -> list[ValidationIssue]:
    """V03: the due date of an invoice must not precede its invoice date."""
    if not isinstance(data, Invoice) or data.due_date is None:
        return []
    due, issued = data.due_date.value, data.invoice_date.value
    if due is None or issued is None or due >= issued:
        return []
    return [
        make_issue(
            "V03",
            ("due_date",),
            f"Date d'échéance {due.isoformat()} antérieure à la date de facture "
            f"{issued.isoformat()}",
        )
    ]


def check_line_totals(
    data: DocumentData, tolerances: ValidationTolerances = DEFAULT_TOLERANCES
) -> list[ValidationIssue]:
    """V04: ``line_total = quantity x unit_price - discount`` within the tolerance."""
    issues: list[ValidationIssue] = []
    for i, line in _priced_lines(data):
        quantity, price = line.quantity.value, line.unit_price.value
        actual = line.line_total.value
        if quantity is None or price is None or actual is None:
            continue
        gross = _EXACT.multiply(quantity, price)
        if line.discount_amount is not None and line.discount_amount.value is not None:
            discount = line.discount_amount.value
        elif line.discount_rate is not None and line.discount_rate.value is not None:
            discount = _EXACT.scaleb(_EXACT.multiply(gross, line.discount_rate.value), Decimal(-2))
        else:
            discount = Decimal(0)
        expected = _EXACT.subtract(gross, discount)
        gap = _EXACT.abs(_EXACT.subtract(actual, expected))
        if gap > tolerances.line_total:
            issues.append(
                make_issue(
                    "V04",
                    ("line_items", i, "line_total"),
                    f"Total de ligne {line.line_number} : attendu {_fmt(expected)}, "
                    f"trouvé {_fmt(actual)} (écart {_fmt(gap)} > tolérance "
                    f"{_fmt(tolerances.line_total)})",
                    expected=expected,
                    actual=actual,
                )
            )
    return issues


def check_subtotal(
    data: DocumentData, tolerances: ValidationTolerances = DEFAULT_TOLERANCES
) -> list[ValidationIssue]:
    """V05: the sum of the line totals must equal ``totals.subtotal`` within the tolerance."""
    if isinstance(data, GoodsReceivedNote):
        return []
    line_totals = [line.line_total.value for line in data.line_items]
    actual = data.totals.subtotal.value
    if actual is None or any(total is None for total in line_totals):
        return []
    expected = Decimal(0)
    for total in line_totals:
        if total is not None:
            expected = _EXACT.add(expected, total)
    gap = _EXACT.abs(_EXACT.subtract(actual, expected))
    if gap <= tolerances.subtotal:
        return []
    return [
        make_issue(
            "V05",
            ("totals", "subtotal"),
            f"Sous-total : attendu {_fmt(expected)} (somme des lignes), trouvé {_fmt(actual)} "
            f"(écart {_fmt(gap)} > tolérance {_fmt(tolerances.subtotal)})",
            expected=expected,
            actual=actual,
        )
    ]


def check_grand_total(
    data: DocumentData, tolerances: ValidationTolerances = DEFAULT_TOLERANCES
) -> list[ValidationIssue]:
    """V06: ``total_excl_tax + tax_total = total_incl_tax`` within the tolerance."""
    if isinstance(data, GoodsReceivedNote):
        return []
    totals = data.totals
    excl, tax, actual = (
        totals.total_excl_tax.value,
        totals.tax_total.value,
        totals.total_incl_tax.value,
    )
    if excl is None or tax is None or actual is None:
        return []
    expected = _EXACT.add(excl, tax)
    gap = _EXACT.abs(_EXACT.subtract(actual, expected))
    if gap <= tolerances.total:
        return []
    return [
        make_issue(
            "V06",
            ("totals", "total_incl_tax"),
            f"Total TTC : attendu {_fmt(expected)} (HT + taxes), trouvé {_fmt(actual)} "
            f"(écart {_fmt(gap)} > tolérance {_fmt(tolerances.total)})",
            expected=expected,
            actual=actual,
        )
    ]


def check_non_negative(data: DocumentData) -> list[ValidationIssue]:
    """V07: quantities and unit prices (rejected quantities for a GRN) must not be negative."""
    issues: list[ValidationIssue] = []
    for i, line in enumerate(data.line_items):
        if isinstance(line, LineItem):
            fields = (("quantity", line.quantity), ("unit_price", line.unit_price))
        else:
            fields = (("quantity", line.quantity), ("quantity_rejected", line.quantity_rejected))
        for name, field in fields:
            if field is not None and field.value is not None and field.value < 0:
                issues.append(
                    make_issue(
                        "V07",
                        ("line_items", i, name),
                        f"Valeur négative interdite pour {name} "
                        f"(ligne {line.line_number}) : {_fmt(field.value)}",
                    )
                )
    return issues


def check_units(data: DocumentData) -> list[ValidationIssue]:
    """V08: every line unit must be a normalized code or a known alias."""
    issues: list[ValidationIssue] = []
    for i, line in enumerate(data.line_items):
        value = line.unit.value
        if value is not None and value != "OTHER" and normalize_unit(value) == "OTHER":
            issues.append(
                make_issue(
                    "V08",
                    ("line_items", i, "unit"),
                    f"Unité {value!r} inconnue (ligne {line.line_number}) : remplacée par OTHER",
                )
            )
    return issues


def check_po_reference(data: DocumentData) -> list[ValidationIssue]:
    """V09: an invoice without ``po_number`` cannot be matched to a purchase order."""
    if not isinstance(data, Invoice):
        return []
    if data.po_number is not None and data.po_number.value is not None:
        return []
    return [
        make_issue(
            "V09",
            (),
            "Facture sans numéro de bon de commande : le rapprochement ne pourra pas conclure "
            "« conforme »",
        )
    ]
