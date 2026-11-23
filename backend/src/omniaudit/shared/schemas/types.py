"""Scalar types shared by every schema: exact decimals and confidence scores."""

import json
import re
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Self

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, PlainSerializer

_DECIMAL_PATTERN = re.compile(r"-?\d+(\.\d+)?")


class _JsonNumber(Decimal):
    """A JSON number kept as its exact decimal text (never converted to a binary float)."""


class _JsonInt(int):
    """A JSON integer token, distinguished from a Python ``int`` supplied by calling code."""


class SchemaModel(BaseModel):
    """Base of every shared model: rejects unknown keys and parses JSON numbers exactly.

    The default Pydantic JSON parser converts numbers to binary floats, which loses digits
    (``0.99999999999999999`` becomes ``1.0``). ``model_validate_json`` is therefore overridden
    to read numbers as exact decimals. Models must be validated through this method (not a
    ``TypeAdapter``) for JSON numbers to keep their precision.
    """

    model_config = ConfigDict(extra="forbid")

    @classmethod
    def model_validate_json(cls, json_data: str | bytes | bytearray, **kwargs: Any) -> Self:
        """Validate a JSON document, reading numbers from their exact text."""
        try:
            data = json.loads(json_data, parse_float=_JsonNumber, parse_int=_JsonInt)
        except ValueError:
            # Invalid JSON: let Pydantic raise its standard ``ValidationError``.
            return super().model_validate_json(json_data, **kwargs)
        return cls.model_validate(data, **kwargs)


def _parse_decimal(value: Any) -> Decimal:
    """Convert an accepted input (str, Decimal, int) to ``Decimal`` or raise ``ValueError``."""
    if isinstance(value, bool):
        raise ValueError("un booléen n'est pas un montant décimal valide")
    if isinstance(value, float | _JsonNumber | _JsonInt):
        raise ValueError(
            'un nombre flottant est interdit : utiliser une chaîne décimale ("1250.50")'
        )
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("NaN et l'infini sont interdits")
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):
        if not _DECIMAL_PATTERN.fullmatch(value):
            raise ValueError(
                f"chaîne décimale invalide {value!r} : point décimal, sans espace ni séparateur"
            )
        return Decimal(value)
    raise ValueError(f"type non supporté pour une valeur décimale : {type(value).__name__}")


def _parse_confidence(value: Any) -> Decimal:
    """Like ``_parse_decimal`` but also accepts JSON numbers, parsed from their text."""
    if isinstance(value, _JsonNumber):
        return Decimal(value)
    if isinstance(value, _JsonInt):
        return Decimal(int(value))
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError("NaN et l'infini sont interdits")
        try:
            return Decimal(repr(value))
        except InvalidOperation as exc:  # pragma: no cover - repr of a finite float is valid
            raise ValueError("score de confiance invalide") from exc
    return _parse_decimal(value)


def _check_unit_interval(value: Decimal) -> Decimal:
    """Ensure a confidence lies in [0, 1]."""
    if not Decimal(0) <= value <= Decimal(1):
        raise ValueError("la confiance doit être comprise entre 0 et 1")
    return value


def _serialize_decimal(value: Decimal) -> str:
    """Write a decimal as a plain string, keeping its scale and avoiding exponents."""
    return format(value, "f")


DecimalValue = Annotated[
    Decimal,
    BeforeValidator(_parse_decimal),
    PlainSerializer(_serialize_decimal, return_type=str, when_used="json"),
]
"""Exact decimal for amounts, quantities and rates. JSON form is a string."""

ConfidenceValue = Annotated[
    Decimal,
    BeforeValidator(_parse_confidence),
    AfterValidator(_check_unit_interval),
    PlainSerializer(_serialize_decimal, return_type=str, when_used="json"),
]
"""Decimal score in [0, 1]. Accepts JSON numbers on input, serialized as a string."""
