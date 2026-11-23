"""Tests for rules V01-V09 (pure functions over the typed payload)."""

import copy
import json
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from omniaudit.documents.validation import (
    DEFAULT_TOLERANCES,
    ValidationIssue,
    ValidationTolerances,
    check_currency,
    check_dates,
    check_grand_total,
    check_line_totals,
    check_non_negative,
    check_po_reference,
    check_required_fields,
    check_subtotal,
    check_units,
)
from omniaudit.shared.schemas import GoodsReceivedNote, Invoice, PurchaseOrder

FIXTURES = Path(__file__).parent / "fixtures"
MISSING: dict[str, Any] = {
    "value": None,
    "raw_text": None,
    "confidence": "0",
    "status": "missing",
    "evidence": None,
}


def _data(name: str) -> dict[str, Any]:
    raw = json.loads((FIXTURES / f"{name}_valid.json").read_text(encoding="utf-8"))
    return copy.deepcopy(raw["data"])


def _set(data: dict[str, Any], path: list[str | int], value: Any) -> None:
    node: Any = data
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value


def _set_value(data: dict[str, Any], path: list[str | int], value: Any) -> None:
    _set(data, [*path, "value"], value)


def _make_missing(data: dict[str, Any], path: list[str | int]) -> None:
    _set(data, path, copy.deepcopy(MISSING))
    if path[-1] == "name" and path[0] in ("supplier", "buyer"):
        data[path[0]]["normalized_name"] = ""


def _invoice(*edits: Callable[[dict[str, Any]], None]) -> Invoice:
    data = _data("invoice")
    for edit in edits:
        edit(data)
    return Invoice.model_validate(data)


def _po(*edits: Callable[[dict[str, Any]], None]) -> PurchaseOrder:
    data = _data("purchase_order")
    for edit in edits:
        edit(data)
    return PurchaseOrder.model_validate(data)


def _grn(*edits: Callable[[dict[str, Any]], None]) -> GoodsReceivedNote:
    data = _data("goods_received_note")
    for edit in edits:
        edit(data)
    return GoodsReceivedNote.model_validate(data)


def _line(index: int, name: str, value: Any) -> Callable[[dict[str, Any]], None]:
    return lambda d: _set_value(d, ["line_items", index, name], value)


def _totals(name: str, value: Any) -> Callable[[dict[str, Any]], None]:
    return lambda d: _set_value(d, ["totals", name], value)


def _line_with_fields(index: int, **values: Any) -> Callable[[dict[str, Any]], None]:
    """Set several line fields; a ``None`` value removes the optional field entirely."""

    def apply(d: dict[str, Any]) -> None:
        line = d["line_items"][index]
        for name, value in values.items():
            if value is None:
                line[name] = None
            elif name in ("discount_rate", "discount_amount"):
                field = copy.deepcopy(line["quantity"])
                field["value"] = value
                line[name] = field
            else:
                line[name]["value"] = value

    return apply


def _only(issues: list[ValidationIssue]) -> ValidationIssue:
    assert len(issues) == 1, issues
    return issues[0]


# ---------------------------------------------------------------- issue model


def test_issue_json_path_and_text() -> None:
    issue = _only(check_currency(_invoice(lambda d: _set_value(d, ["currency"], "DH"))))
    assert issue.json_path == "$.data.currency"
    assert issue.as_text() == f"INVALID_CURRENCY $.data.currency : {issue.message}"
    nested = ValidationIssue(
        rule="V04",
        code="LINE_TOTAL_MISMATCH",
        severity="warning",
        path=("line_items", 0, "line_total"),
        message="x",
    )
    assert nested.json_path == "$.data.line_items[0].line_total"
    root = ValidationIssue(
        rule="V09", code="MISSING_PO_NUMBER", severity="warning", path=(), message="x"
    )
    assert root.json_path == "$.data"
    envelope = ValidationIssue(
        rule="V10",
        code="SCHEMA_VALIDATION_ERROR",
        severity="error",
        path=("processed_at",),
        message="x",
    )
    assert envelope.json_path == "$.processed_at"


def test_issue_is_frozen_and_strict() -> None:
    issue = _only(check_currency(_invoice(lambda d: _set_value(d, ["currency"], "DH"))))
    with pytest.raises(ValidationError):
        issue.message = "autre"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        ValidationIssue(
            rule="V99",  # type: ignore[arg-type]
            code="MISSING_PO_NUMBER",
            severity="warning",
            path=(),
            message="x",
        )


# ------------------------------------------------------------------------ V01


def test_v01_valid_documents_have_no_issue() -> None:
    assert check_required_fields(_invoice()) == []
    assert check_required_fields(_po()) == []
    assert check_required_fields(_grn()) == []


def test_v01_invoice_missing_fields_in_document_order() -> None:
    invoice = _invoice(
        lambda d: _make_missing(d, ["invoice_number"]),
        lambda d: _make_missing(d, ["supplier", "name"]),
        lambda d: _make_missing(d, ["line_items", 1, "unit_price"]),
        lambda d: _make_missing(d, ["totals", "tax_total"]),
    )
    issues = check_required_fields(invoice)
    assert [i.path for i in issues] == [
        ("invoice_number",),
        ("supplier", "name"),
        ("line_items", 1, "unit_price"),
        ("totals", "tax_total"),
    ]
    first = issues[0]
    assert (first.rule, first.code, first.severity) == (
        "V01",
        "MISSING_REQUIRED_FIELD",
        "warning",
    )


def test_v01_optional_missing_field_gives_no_issue() -> None:
    invoice = _invoice(
        lambda d: _make_missing(d, ["due_date"]),
        lambda d: _make_missing(d, ["po_number"]),
        lambda d: _make_missing(d, ["supplier", "tax_id"]),
    )
    assert check_required_fields(invoice) == []


def test_v01_purchase_order_missing_fields() -> None:
    po = _po(
        lambda d: _make_missing(d, ["po_number"]),
        lambda d: _make_missing(d, ["buyer", "name"]),
        lambda d: _make_missing(d, ["totals", "total_incl_tax"]),
    )
    assert [i.path for i in check_required_fields(po)] == [
        ("po_number",),
        ("buyer", "name"),
        ("totals", "total_incl_tax"),
    ]


def test_v01_goods_received_note_missing_fields() -> None:
    grn = _grn(
        lambda d: _make_missing(d, ["grn_number"]),
        lambda d: _make_missing(d, ["po_number"]),
        lambda d: _make_missing(d, ["line_items", 0, "quantity"]),
        lambda d: _make_missing(d, ["received_by"]),
    )
    issues = check_required_fields(grn)
    assert [i.path for i in issues] == [
        ("grn_number",),
        ("po_number",),
        ("line_items", 0, "quantity"),
    ]
    assert {i.rule for i in issues} == {"V01"}


# ------------------------------------------------------------------------ V02


@pytest.mark.parametrize("code", ["MAD", "EUR", "USD"])
def test_v02_valid_currency(code: str) -> None:
    assert check_currency(_invoice(lambda d: _set_value(d, ["currency"], code))) == []
    assert check_currency(_po(lambda d: _set_value(d, ["currency"], code))) == []


@pytest.mark.parametrize("code", ["mad", "MAD ", "DH", "XXX1", "€"])
def test_v02_invalid_currency(code: str) -> None:
    issue = _only(check_currency(_invoice(lambda d: _set_value(d, ["currency"], code))))
    assert (issue.rule, issue.code, issue.severity) == ("V02", "INVALID_CURRENCY", "error")
    assert issue.path == ("currency",)
    assert repr(code) in issue.message


def test_v02_skips_none_value_and_goods_received_note() -> None:
    assert check_currency(_invoice(lambda d: _make_missing(d, ["currency"]))) == []
    assert check_currency(_grn()) == []


# ------------------------------------------------------------------------ V03


def test_v03_due_date_rules() -> None:
    assert check_dates(_invoice()) == []
    invoice_date = _data("invoice")["invoice_date"]["value"]
    assert check_dates(_invoice(lambda d: _set_value(d, ["due_date"], invoice_date))) == []
    issue = _only(check_dates(_invoice(lambda d: _set_value(d, ["due_date"], "2000-01-01"))))
    assert (issue.rule, issue.code, issue.severity) == (
        "V03",
        "DUE_DATE_BEFORE_INVOICE_DATE",
        "error",
    )
    assert issue.path == ("due_date",)
    assert "2000-01-01" in issue.message


def test_v03_skips_missing_dates_and_other_types() -> None:
    assert check_dates(_invoice(lambda d: _make_missing(d, ["due_date"]))) == []
    assert check_dates(_invoice(lambda d: _set(d, ["due_date"], None))) == []
    assert check_dates(_invoice(lambda d: _make_missing(d, ["invoice_date"]))) == []
    assert check_dates(_po()) == []
    assert check_dates(_grn()) == []


# ------------------------------------------------------------------------ V04


def test_v04_valid_documents() -> None:
    assert check_line_totals(_invoice()) == []
    assert check_line_totals(_po()) == []
    assert check_line_totals(_grn()) == []


def test_v04_mismatch_reports_exact_decimals() -> None:
    invoice = _invoice(_line(0, "line_total", "3255.00"))
    issue = _only(check_line_totals(invoice))
    assert (issue.rule, issue.code, issue.severity) == ("V04", "LINE_TOTAL_MISMATCH", "warning")
    assert issue.path == ("line_items", 0, "line_total")
    assert issue.expected == Decimal("3250.00")
    assert issue.actual == Decimal("3255.00")
    assert "attendu 3250" in issue.message
    assert "trouvé 3255.00" in issue.message
    assert "écart 5" in issue.message


def test_v04_discount_amount() -> None:
    edit = _line_with_fields(0, discount_amount="250.00", line_total="3000.00")
    assert check_line_totals(_invoice(edit)) == []
    wrong = _line_with_fields(0, discount_amount="250.00", line_total="3250.00")
    issue = _only(check_line_totals(_invoice(wrong)))
    assert issue.expected == Decimal("3000.00")


def test_v04_discount_rate() -> None:
    edit = _line_with_fields(0, discount_rate="10.00", line_total="2925.00")
    assert check_line_totals(_invoice(edit)) == []
    wrong = _line_with_fields(0, discount_rate="10.00", line_total="3250.00")
    issue = _only(check_line_totals(_invoice(wrong)))
    assert issue.expected == Decimal("2925.00")


def test_v04_discount_amount_wins_over_rate() -> None:
    edit = _line_with_fields(
        0, discount_amount="250.00", discount_rate="50.00", line_total="3000.00"
    )
    assert check_line_totals(_invoice(edit)) == []


def test_v04_exact_decimal_with_three_and_four_decimals() -> None:
    # 12.345 x 0.1234 = 1.523373 exactly; a float computation would not compare equal.
    edit = _line_with_fields(0, quantity="12.345", unit_price="0.1234", line_total="1.523373")
    tolerances = ValidationTolerances(line_total=Decimal("0"))
    assert check_line_totals(_invoice(edit), tolerances) == []
    off_by_one = _line_with_fields(0, quantity="12.345", unit_price="0.1234", line_total="1.523374")
    issue = _only(check_line_totals(_invoice(off_by_one), tolerances))
    assert issue.expected == Decimal("1.523373")
    assert issue.actual == Decimal("1.523374")


def test_v04_boundary() -> None:
    assert check_line_totals(_invoice(_line(0, "line_total", "3250.01"))) == []
    assert check_line_totals(_invoice(_line(0, "line_total", "3249.99"))) == []
    assert len(check_line_totals(_invoice(_line(0, "line_total", "3250.011")))) == 1
    assert len(check_line_totals(_invoice(_line(0, "line_total", "3249.989")))) == 1


def test_v04_custom_tolerance_changes_outcome() -> None:
    invoice = _invoice(_line(0, "line_total", "3250.05"))
    assert len(check_line_totals(invoice)) == 1
    assert check_line_totals(invoice, ValidationTolerances(line_total=Decimal("0.05"))) == []
    strict = ValidationTolerances(line_total=Decimal("0"))
    assert len(check_line_totals(_invoice(_line(0, "line_total", "3250.01")), strict)) == 1


def test_v04_skips_lines_with_missing_values() -> None:
    invoice = _invoice(lambda d: _make_missing(d, ["line_items", 0, "unit_price"]))
    assert check_line_totals(invoice) == []


def test_v04_applies_to_purchase_order() -> None:
    issue = _only(check_line_totals(_po(_line(1, "line_total", "1.00"))))
    assert issue.path == ("line_items", 1, "line_total")


# ------------------------------------------------------------------------ V05


def test_v05_valid_and_mismatch() -> None:
    assert check_subtotal(_invoice()) == []
    assert check_subtotal(_po()) == []
    assert check_subtotal(_grn()) == []
    issue = _only(check_subtotal(_invoice(_totals("subtotal", "3800.00"))))
    assert (issue.rule, issue.code, issue.severity) == ("V05", "SUBTOTAL_MISMATCH", "warning")
    assert issue.path == ("totals", "subtotal")
    assert issue.expected == Decimal("3750.00")
    assert issue.actual == Decimal("3800.00")


def test_v05_boundary_and_custom_tolerance() -> None:
    assert check_subtotal(_invoice(_totals("subtotal", "3750.01"))) == []
    assert check_subtotal(_invoice(_totals("subtotal", "3749.99"))) == []
    over = _invoice(_totals("subtotal", "3750.011"))
    assert len(check_subtotal(over)) == 1
    assert check_subtotal(over, ValidationTolerances(subtotal=Decimal("0.02"))) == []
    # the line_total tolerance does not leak into V05
    assert len(check_subtotal(over, ValidationTolerances(line_total=Decimal("1")))) == 1


def test_v05_skipped_when_a_value_is_none() -> None:
    wrong = _totals("subtotal", "1.00")
    assert (
        check_subtotal(_invoice(wrong, lambda d: _make_missing(d, ["line_items", 0, "line_total"])))
        == []
    )
    assert check_subtotal(_invoice(lambda d: _make_missing(d, ["totals", "subtotal"]))) == []


# ------------------------------------------------------------------------ V06


def test_v06_valid_and_mismatch() -> None:
    assert check_grand_total(_invoice()) == []
    assert check_grand_total(_po()) == []
    assert check_grand_total(_grn()) == []
    invoice = _invoice()
    totals = invoice.totals
    expected = totals.total_excl_tax.value + totals.tax_total.value  # type: ignore[operator]
    issue = _only(check_grand_total(_invoice(_totals("total_incl_tax", "1.00"))))
    assert (issue.rule, issue.code, issue.severity) == ("V06", "TOTAL_MISMATCH", "warning")
    assert issue.path == ("totals", "total_incl_tax")
    assert issue.expected == expected
    assert issue.actual == Decimal("1.00")


def test_v06_boundary_and_custom_tolerance() -> None:
    expected = _invoice().totals
    base = expected.total_excl_tax.value + expected.tax_total.value  # type: ignore[operator]
    at_limit = _invoice(_totals("total_incl_tax", format(base + Decimal("0.01"), "f")))
    over = _invoice(_totals("total_incl_tax", format(base + Decimal("0.011"), "f")))
    assert check_grand_total(at_limit) == []
    assert len(check_grand_total(over)) == 1
    assert check_grand_total(over, ValidationTolerances(total=Decimal("0.5"))) == []


def test_v06_skipped_when_a_value_is_none() -> None:
    assert check_grand_total(_invoice(lambda d: _make_missing(d, ["totals", "tax_total"]))) == []


# --------------------------------------------------------------- tolerances


def test_tolerances_defaults_and_validation() -> None:
    assert DEFAULT_TOLERANCES == ValidationTolerances()
    assert DEFAULT_TOLERANCES.line_total == Decimal("0.01")
    assert DEFAULT_TOLERANCES.subtotal == Decimal("0.01")
    assert DEFAULT_TOLERANCES.total == Decimal("0.01")
    assert ValidationTolerances(line_total="0.05").line_total == Decimal("0.05")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        ValidationTolerances(line_total=Decimal("-0.01"))
    with pytest.raises(ValidationError):
        ValidationTolerances(total=0.01)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        ValidationTolerances(unknown=Decimal("1"))  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        DEFAULT_TOLERANCES.total = Decimal("1")  # type: ignore[misc]


# ------------------------------------------------------------------------ V07


def test_v07_valid_documents() -> None:
    assert check_non_negative(_invoice()) == []
    assert check_non_negative(_po()) == []
    assert check_non_negative(_grn()) == []


def test_v07_negative_invoice_fields_one_issue_each() -> None:
    issues = check_non_negative(
        _invoice(_line(0, "quantity", "-1.000"), _line(0, "unit_price", "-2.0000"))
    )
    assert [i.path for i in issues] == [
        ("line_items", 0, "quantity"),
        ("line_items", 0, "unit_price"),
    ]
    assert {(i.rule, i.code, i.severity) for i in issues} == {("V07", "NEGATIVE_VALUE", "error")}


def test_v07_zero_is_allowed() -> None:
    assert check_non_negative(_invoice(_line(0, "quantity", "0.000"))) == []


def test_v07_purchase_order_and_grn() -> None:
    assert [i.path for i in check_non_negative(_po(_line(1, "unit_price", "-1.0000")))] == [
        ("line_items", 1, "unit_price")
    ]

    def reject(d: dict[str, Any]) -> None:
        line = d["line_items"][0]
        line["quantity_rejected"] = copy.deepcopy(line["quantity"])
        line["quantity_rejected"]["value"] = "-1.000"

    issues = check_non_negative(_grn(_line(1, "quantity", "-5.000"), reject))
    assert [i.path for i in issues] == [
        ("line_items", 0, "quantity_rejected"),
        ("line_items", 1, "quantity"),
    ]


# ------------------------------------------------------------------------ V08


def test_v08_known_units_and_aliases_pass() -> None:
    assert check_units(_invoice()) == []
    assert check_units(_invoice(_line(0, "unit", "pièces"))) == []
    assert check_units(_invoice(_line(0, "unit", "OTHER"))) == []


def test_v08_unknown_unit() -> None:
    issue = _only(check_units(_invoice(_line(1, "unit", "xyz"))))
    assert (issue.rule, issue.code, issue.severity) == ("V08", "UNKNOWN_UNIT", "warning")
    assert issue.path == ("line_items", 1, "unit")
    assert "'xyz'" in issue.message


def test_v08_applies_to_grn_and_skips_missing() -> None:
    assert [i.path for i in check_units(_grn(_line(0, "unit", "m2")))] == [
        ("line_items", 0, "unit")
    ]
    assert check_units(_invoice(lambda d: _make_missing(d, ["line_items", 0, "unit"]))) == []


# ------------------------------------------------------------------------ V09


def test_v09_invoice_with_po_number_passes() -> None:
    assert check_po_reference(_invoice()) == []


@pytest.mark.parametrize(
    "edit",
    [
        lambda d: _set(d, ["po_number"], None),
        lambda d: _make_missing(d, ["po_number"]),
    ],
    ids=["key-null", "field-missing"],
)
def test_v09_invoice_without_po_number(edit: Callable[[dict[str, Any]], None]) -> None:
    issue = _only(check_po_reference(_invoice(edit)))
    assert (issue.rule, issue.code, issue.severity) == ("V09", "MISSING_PO_NUMBER", "warning")
    assert issue.path == ()
    assert issue.json_path == "$.data"


def test_v09_not_applicable_to_po_and_grn() -> None:
    assert check_po_reference(_po()) == []
    assert check_po_reference(_grn()) == []
    assert check_po_reference(_grn(lambda d: _make_missing(d, ["po_number"]))) == []


# ------------------------------------------------- exact arithmetic (any context)

BIG = "10000000000000000000000000000"  # 29 digits, beyond the default 28-digit context
BIG_PLUS_ONE = "10000000000000000000000000001"


def test_v04_exact_beyond_default_precision() -> None:
    edit = _line_with_fields(0, quantity=BIG_PLUS_ONE, unit_price="1", line_total=BIG)
    issue = _only(check_line_totals(_invoice(edit)))
    assert issue.expected == Decimal(BIG_PLUS_ONE)
    assert issue.actual == Decimal(BIG)


def test_v04_discount_rate_exact_beyond_default_precision() -> None:
    edit = _line_with_fields(
        0, quantity=BIG_PLUS_ONE, unit_price="1", discount_rate="50", line_total=BIG
    )
    issue = _only(check_line_totals(_invoice(edit)))
    assert issue.expected == Decimal("5000000000000000000000000000.5")


def test_v05_exact_beyond_default_precision() -> None:
    edits = [_line(i, "line_total", "0") for i in range(1, len(_invoice().line_items))]
    invoice = _invoice(_line(0, "line_total", BIG_PLUS_ONE), *edits, _totals("subtotal", BIG))
    issue = _only(check_subtotal(invoice))
    assert issue.expected == Decimal(BIG_PLUS_ONE)
    assert issue.actual == Decimal(BIG)


def test_v06_exact_beyond_default_precision() -> None:
    invoice = _invoice(
        _totals("total_excl_tax", BIG), _totals("tax_total", "1"), _totals("total_incl_tax", BIG)
    )
    issue = _only(check_grand_total(invoice))
    assert issue.expected == Decimal(BIG_PLUS_ONE)


def test_rules_do_not_depend_on_ambient_decimal_context() -> None:
    from decimal import localcontext

    edit = _line_with_fields(0, quantity=BIG_PLUS_ONE, unit_price="1", line_total=BIG)
    with localcontext() as ctx:
        ctx.prec = 3
        issue = _only(check_line_totals(_invoice(edit)))
        assert issue.expected == Decimal(BIG_PLUS_ONE)
        assert check_line_totals(_invoice()) == []
        assert check_subtotal(_invoice()) == []
        assert check_grand_total(_invoice()) == []


# ------------------------------------------------------------ ISO 4217 content


def test_v02_active_and_withdrawn_codes() -> None:
    active = ("ZWG", "XCG", "VED", "SLE", "MRU", "XAD", "CLF", "USN", "XDR", "EUR")
    for code in (*active, "XAU", "XAG", "XPD", "XPT", "XBA", "XBD", "XTS", "XXX"):
        assert check_currency(_invoice(lambda d, c=code: _set_value(d, ["currency"], c))) == []
    for code in ("ZWL", "ANG", "BGN", "HRK", "SLL"):
        issue = _only(check_currency(_invoice(lambda d, c=code: _set_value(d, ["currency"], c))))
        assert issue.rule == "V02"
