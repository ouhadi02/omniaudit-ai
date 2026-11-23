"""Extracted field wrapper: a value with its raw text, confidence, status and evidence."""

from decimal import Decimal
from typing import Annotated, Any, Generic, Literal, Self, TypeVar, get_args, get_origin
from uuid import UUID

from pydantic import model_validator

from omniaudit.shared.schemas.evidence import Evidence
from omniaudit.shared.schemas.types import ConfidenceValue, SchemaModel

T = TypeVar("T")

FieldStatus = Literal["ok", "uncertain", "missing", "invalid"]
"""Lifecycle status of an extracted field."""

UNCERTAIN_THRESHOLD = Decimal("0.80")
"""Minimum confidence for a field to be reported as ``ok``."""


def _type_label(param: Any) -> str:
    """Readable name of a type parameter (``Annotated[Decimal, ...]`` becomes ``Decimal``)."""
    if get_origin(param) is Annotated:
        return _type_label(get_args(param)[0])
    return getattr(param, "__name__", str(param))


class ExtractedField(SchemaModel, Generic[T]):
    """A typed value read from a document, with provenance and a consistency contract."""

    value: T | None
    raw_text: str | None
    confidence: ConfidenceValue
    status: FieldStatus
    evidence: Evidence | None

    @classmethod
    def model_parametrized_name(cls, params: tuple[type[Any], ...]) -> str:
        """Build readable schema titles such as ``ExtractedField[Decimal]``."""
        return f"{cls.__name__}[{', '.join(_type_label(p) for p in params)}]"

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        """Enforce the value/status/confidence rules."""
        if self.status == "missing":
            if self.value is not None or self.confidence != 0:
                raise ValueError("un champ missing a une valeur nulle et une confiance de 0")
        elif self.status in ("ok", "uncertain") and self.value is None:
            raise ValueError(f"un champ {self.status} exige une valeur")
        if self.status == "ok" and self.confidence < UNCERTAIN_THRESHOLD:
            raise ValueError(f"un champ ok exige une confiance >= {UNCERTAIN_THRESHOLD}")
        return self

    @classmethod
    def missing(cls) -> Self:
        """Build a field for a value absent from the document."""
        return cls(
            value=None,
            raw_text=None,
            confidence=Decimal("0"),
            status="missing",
            evidence=None,
        )

    @classmethod
    def from_import(cls, value: Any, *, document_id: UUID, locator: str) -> Self:
        """Build an ``ok`` field from a structured import (confidence 1.00)."""
        return cls(
            value=value,
            raw_text=str(value),
            confidence=Decimal("1.00"),
            status="ok",
            evidence=Evidence(document_id=document_id, source="structured_import", locator=locator),
        )
