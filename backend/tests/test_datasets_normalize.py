"""Table-driven tests of the field normalisation."""

from pathlib import Path

import pytest

from omniaudit.datasets.normalize import (
    normalize_amount,
    normalize_currency,
    normalize_date,
    normalize_field,
    normalize_idr_amount,
    normalize_quantity,
    normalize_text,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("25/12/2018", "2018-12-25"),
        ("25/12/18", "2018-12-25"),
        ("25-12-2018", "2018-12-25"),
        ("25-12-18", "2018-12-25"),
        ("25.12.2018", "2018-12-25"),
        ("1/2/2018", "2018-02-01"),
        ("2018/12/25", "2018-12-25"),
        ("2018-12-25", "2018-12-25"),
        ("20181225", "2018-12-25"),
        ("25 DEC 2018", "2018-12-25"),
        ("25 dec 18", "2018-12-25"),
        ("25 Dec 2018", "2018-12-25"),
        ("25-DEC-2018", "2018-12-25"),
        ("25/Dec/2018", "2018-12-25"),
        ("29 FEB 2020", "2020-02-29"),
        ("DATE: 25/12/2018 10:30:45", "2018-12-25"),
        ("(25/12/2018)", "2018-12-25"),
        ("  25/12/2018  ", "2018-12-25"),
    ],
)
def test_dates_ok(raw: str, expected: str) -> None:
    truth = normalize_date(raw)
    assert (truth.status, truth.value, truth.raw_text) == ("ok", expected, raw)


@pytest.mark.parametrize(
    "raw",
    [
        "31/02/2018",
        "29 FEB 2019",
        "12/28/2017",
        "20181332",
        "hello",
        "25/12",
        "2018",
        "12 XYZ 2018",
    ],
)
def test_dates_invalid(raw: str) -> None:
    truth = normalize_date(raw)
    assert truth.status == "invalid"
    assert truth.value is None
    assert truth.raw_text == raw
    assert truth.warning


def test_date_with_two_different_dates_is_invalid() -> None:
    assert normalize_date("01/02/2018 and 03/04/2018").status == "invalid"
    assert normalize_date("01/02/2018 and 1 FEB 2018").value == "2018-02-01"


@pytest.mark.parametrize(
    "raw",
    ["refA25/12/2018B", "A25/12/2018", "25/12/2018B", "ref20181225x", "31/02/2018 25/12/2018"],
)
def test_date_must_be_a_whole_token_and_not_mix_with_an_impossible_date(raw: str) -> None:
    truth = normalize_date(raw)
    assert (truth.status, truth.value) == ("invalid", None)


def test_currency_must_be_a_real_iso_4217_code() -> None:
    assert normalize_currency("ZZZ").status == "invalid"
    assert normalize_currency("abc").status == "invalid"
    assert normalize_currency("myr").value == "MYR"
    assert normalize_currency("EUR").status == "ok"


def test_day_first_is_the_only_rule_between_readings() -> None:
    assert normalize_date("01/02/2018").value == "2018-02-01"
    assert normalize_date("01/02/2018", day_first=False).value == "2018-01-02"
    assert normalize_date("2018/01/02", day_first=False).value == "2018-01-02"


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_blank_is_missing(raw: str | None) -> None:
    for function in (normalize_text, normalize_date, normalize_amount, normalize_currency):
        truth = function(raw)
        assert (truth.status, truth.value, truth.raw_text) == ("missing", None, None)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("9.00", "9.00"),
        ("9", "9"),
        ("99.9", "99.9"),
        ("RM 1,234.50", "1234.50"),
        ("RM9.00", "9.00"),
        ("$12.30", "12.30"),
        ("MYR 4.00", "4.00"),
        ("9,50", "9.50"),
        ("9,5", "9.5"),
        ("1,234", "1234"),
        ("1,234,567.89", "1234567.89"),
        ("1 234.50", "1234.50"),
        ("0.00", "0.00"),
        ("12.00 RM", "12.00"),
    ],
)
def test_amounts_ok(raw: str, expected: str) -> None:
    truth = normalize_amount(raw)
    assert (truth.status, truth.value, truth.raw_text) == ("ok", expected, raw)


@pytest.mark.parametrize(
    "raw", ["-3.00", "abc", "RM", "1.2.3", "12,34,56", "1,23.45", "1.234,50", "9.", ".50", "1x2"]
)
def test_amounts_invalid(raw: str) -> None:
    truth = normalize_amount(raw)
    assert (truth.status, truth.value, truth.raw_text) == ("invalid", None, raw)
    assert truth.warning


def test_text_collapses_whitespace_and_keeps_case() -> None:
    truth = normalize_text("  Shop \t Two\n  SDN  BHD ")
    assert (truth.status, truth.value) == ("ok", "Shop Two SDN BHD")
    assert truth.raw_text == "  Shop \t Two\n  SDN  BHD "


def test_currency() -> None:
    assert normalize_currency("myr").value == "MYR"
    assert normalize_currency(" EUR ").value == "EUR"
    assert normalize_currency("RM").status == "invalid"
    assert normalize_currency("EURO").status == "invalid"


def test_normalize_field_dispatches_by_kind() -> None:
    assert normalize_field("invoice_date", "25/12/2018").value == "2018-12-25"
    assert normalize_field("totals.total_incl_tax", "RM 9,50").value == "9.50"
    assert normalize_field("currency", "eur").value == "EUR"
    assert normalize_field("supplier.name", " a  b ").value == "a b"


def test_no_binary_float_in_the_datasets_package() -> None:
    package = Path(__file__).resolve().parents[1] / "src" / "omniaudit" / "datasets"
    for path in package.rglob("*.py"):
        assert "float(" not in path.read_text(encoding="utf-8"), path


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("16,500", "16500"),
        ("60.000", "60000"),
        ("1.000.000", "1000000"),
        ("9,999,999", "9999999"),
        ("45500", "45500"),
        ("99,999.99", "99999.99"),
        ("99,999.00", "99999.00"),
        ("9.999,99", "9999.99"),
        ("99.999,99", "99999.99"),
        ("99999.99", "99999.99"),
        ("1,5", "1.5"),
        ("Rp 12.000", "12000"),
        ("Rp. 12,000", "12000"),
        ("Rp.12.000", "12000"),
        ("RP12000", "12000"),
        ("IDR 12.000", "12000"),
        ("idr12,000", "12000"),
        ("Rp 99999.99", "99999.99"),
        ("[45,500]", "45500"),
        ("@16,500", "16500"),
        ("@ 16.500", "16500"),
        ("1 500", "1500"),
        ("99 999", "99999"),
        ("  7  ", "7"),
        ("0", "0"),
    ],
)
def test_idr_amount_ok(raw: str, expected: str) -> None:
    truth = normalize_idr_amount(raw)
    assert (truth.status, truth.value, truth.raw_text) == ("ok", expected, raw)


@pytest.mark.parametrize(
    "raw",
    [
        "-1,000",
        "1,000-",
        "1,000 -",
        "(9)",
        "-",
        "abc",
        "Rp",
        "Rp ",
        "1,00,000",
        "1071.000",
        "154,000,00",
        "22.000.00",
        "1.000,000",
        "1,000.000,00",
        "1 500,5 5",
        "9 9",
        "10% 4,818",
        "1.5.5",
        "*46000",
        ".48000",
        "40,000.",
        "TOTAL 47,499",
        "1,234 ,5",
        "12 345,67 8",
        "[45,500",
    ],
)
def test_idr_amount_invalid(raw: str) -> None:
    truth = normalize_idr_amount(raw)
    assert (truth.status, truth.value, truth.raw_text) == ("invalid", None, raw)
    assert truth.warning


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_idr_amount_blank(raw: str | None) -> None:
    assert normalize_idr_amount(raw).status == "missing"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1", "1"),
        ("x2", "2"),
        ("X2", "2"),
        ("x 2", "2"),
        ("2X", "2"),
        ("2x", "2"),
        ("2 x", "2"),
        ("2 X", "2"),
        ("1.00", "1.00"),
        ("0,5", "0.5"),
        ("0", "0"),
        ("2Prs", "2"),
        ("3 pcs", "3"),
        ("9.999X", "9.999"),
        ("12", "12"),
        ("x2pcs", "2"),
        ("x 2 Prs", "2"),
    ],
)
def test_quantity_ok(raw: str, expected: str) -> None:
    truth = normalize_quantity(raw)
    assert (truth.status, truth.value, truth.raw_text) == ("ok", expected, raw)


@pytest.mark.parametrize("raw", ["abc", "1.2.3", "*2", "x", "xabc", "2 3", "1.00.", "-1", "1,2,3"])
def test_quantity_invalid(raw: str) -> None:
    truth = normalize_quantity(raw)
    assert (truth.status, truth.value) == ("invalid", None)
    assert truth.warning


@pytest.mark.parametrize("raw", [None, "", "  "])
def test_quantity_blank(raw: str | None) -> None:
    assert normalize_quantity(raw).status == "missing"
