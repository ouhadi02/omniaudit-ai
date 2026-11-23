"""Tests for the decimal and confidence scalar types."""

import json
from decimal import Decimal

import pytest
from pydantic import ValidationError

from omniaudit.shared.schemas import ConfidenceValue, DecimalValue, SchemaModel


class _Money(SchemaModel):
    amount: DecimalValue


class _Score(SchemaModel):
    score: ConfidenceValue


@pytest.mark.parametrize("text", ["100.000", "32.5000", "0.00", "-5.10", "7"])
def test_decimal_scale_is_preserved(text: str) -> None:
    """A decimal string serializes back to the exact same string."""
    dumped = json.loads(_Money.model_validate_json(f'{{"amount": "{text}"}}').model_dump_json())
    assert dumped == {"amount": text}


def test_decimal_accepts_decimal_and_int() -> None:
    """Decimal and int inputs are accepted."""
    assert _Money(amount=Decimal("1.50")).amount == Decimal("1.50")
    assert _Money(amount=3).amount == Decimal(3)


def test_decimal_has_no_exponent_notation() -> None:
    """Large and small values serialize in plain notation."""
    assert _Money(amount=Decimal("1E+2")).model_dump_json() == '{"amount":"100"}'
    assert _Money(amount=Decimal("0.0000001")).model_dump_json() == '{"amount":"0.0000001"}'


@pytest.mark.parametrize(
    "bad", [1.5, True, False, "1 250,00", "1,5", "NaN", "Infinity", "", "1e3", None]
)
def test_decimal_rejects_invalid_inputs(bad: object) -> None:
    """Floats, booleans, formatted strings and non-finite values are rejected."""
    with pytest.raises(ValidationError):
        _Money(amount=bad)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad", [Decimal("NaN"), Decimal("Infinity")])
def test_decimal_rejects_non_finite_decimal(bad: Decimal) -> None:
    """Non-finite Decimal objects are rejected."""
    with pytest.raises(ValidationError):
        _Money(amount=bad)


def test_decimal_rejects_json_number() -> None:
    """A JSON number is a float and is refused for amounts."""
    with pytest.raises(ValidationError, match="flottant"):
        _Money.model_validate_json('{"amount": 1250.5}')


def test_confidence_parses_json_number_exactly() -> None:
    """A confidence written as a JSON number keeps its decimal text."""
    score = _Score.model_validate_json('{"score": 0.97}').score
    assert score == Decimal("0.97")
    assert str(score) == "0.97"
    assert _Score.model_validate_json('{"score": 0.97}').model_dump_json() == '{"score":"0.97"}'


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("0.99999999999999999", "0.99999999999999999"),
        ("0.80000000000000001", "0.80000000000000001"),
        ("0.90", "0.90"),
        ("1.0", "1.0"),
    ],
)
def test_confidence_json_number_keeps_full_precision(text: str, expected: str) -> None:
    """High-precision JSON numbers are not rounded through a binary float."""
    score = _Score.model_validate_json(f'{{"score": {text}}}').score
    assert score == Decimal(expected)
    assert str(score) == expected


@pytest.mark.parametrize("text", ["1.00000000000000001", "-0.00000000000000001", "1e400", "2.5"])
def test_confidence_json_number_out_of_range_is_rejected(text: str) -> None:
    """A JSON number outside [0, 1] is rejected even when a float would round it to 1."""
    with pytest.raises(ValidationError):
        _Score.model_validate_json(f'{{"score": {text}}}')


def test_invalid_json_raises_validation_error() -> None:
    """Malformed JSON still raises the standard Pydantic error."""
    with pytest.raises(ValidationError):
        _Score.model_validate_json('{"score": ')


@pytest.mark.parametrize("good", ["0", "0.00", "1", "1.00", Decimal("0.5"), 0, 1, 0.5])
def test_confidence_accepts_unit_interval(good: object) -> None:
    """Values in [0, 1] are accepted."""
    assert 0 <= _Score(score=good).score <= 1  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad", ["1.01", "-0.01", 2, -1, 1.5, True, "NaN", float("nan"), float("inf")]
)
def test_confidence_rejects_out_of_range_and_invalid(bad: object) -> None:
    """Out-of-range values, booleans and NaN are rejected."""
    with pytest.raises(ValidationError):
        _Score(score=bad)  # type: ignore[arg-type]


@pytest.mark.parametrize("text", ["20", "0", "-1", "1000000000000000000000"])
def test_integer_json_number_is_rejected_for_decimal(text: str) -> None:
    """A JSON integer token is refused for DecimalValue, like a fractional one."""
    with pytest.raises(ValidationError):
        _Money.model_validate_json(f'{{"amount": {text}}}')
    assert _Money(amount=int(text)).amount == Decimal(text)  # a Python int stays accepted


def test_integer_json_number_is_accepted_for_confidence() -> None:
    """Confidence accepts the JSON integers 0 and 1 and still enforces [0, 1]."""
    assert _Score.model_validate_json('{"score": 1}').score == Decimal(1)
    assert _Score.model_validate_json('{"score": 0}').score == Decimal(0)
    with pytest.raises(ValidationError):
        _Score.model_validate_json('{"score": 2}')
    with pytest.raises(ValidationError):
        _Score.model_validate_json('{"score": -1}')
