"""Business documents and the extraction envelope."""

import datetime as dt
from collections.abc import Sequence
from typing import Annotated, Any, Literal, Self

from pydantic import (
    UUID4,
    AwareDatetime,
    Field,
    ValidationInfo,
    field_serializer,
    field_validator,
    model_validator,
)

from omniaudit.shared.schemas.fields import ExtractedField
from omniaudit.shared.schemas.lines import GoodsReceivedLineItem, LineItem, Totals
from omniaudit.shared.schemas.parties import Party
from omniaudit.shared.schemas.types import ConfidenceValue, SchemaModel

SCHEMA_VERSION = "1.0"
"""Version of the shared data contract."""


def _check_unique_line_numbers(lines: Sequence[LineItem | GoodsReceivedLineItem]) -> None:
    """Raise if two lines share the same ``line_number``."""
    numbers = [line.line_number for line in lines]
    if len(numbers) != len(set(numbers)):
        raise ValueError("line_number en double dans line_items")


class Invoice(SchemaModel):
    """Supplier invoice."""

    invoice_number: ExtractedField[str]
    invoice_date: ExtractedField[dt.date]
    supplier: Party
    buyer: Party
    currency: ExtractedField[str]
    line_items: Annotated[list[LineItem], Field(min_length=1)]
    totals: Totals
    due_date: ExtractedField[dt.date] | None = None
    payment_terms: ExtractedField[str] | None = None
    po_number: ExtractedField[str] | None = None
    grn_number: ExtractedField[str] | None = None
    contract_reference: ExtractedField[str] | None = None
    notes: ExtractedField[str] | None = None

    @field_validator("line_items")
    @classmethod
    def _unique_lines(cls, lines: list[LineItem]) -> list[LineItem]:
        """Line numbers must be unique."""
        _check_unique_line_numbers(lines)
        return lines


class PurchaseOrder(SchemaModel):
    """Purchase order."""

    po_number: ExtractedField[str]
    po_date: ExtractedField[dt.date]
    supplier: Party
    buyer: Party
    currency: ExtractedField[str]
    line_items: Annotated[list[LineItem], Field(min_length=1)]
    totals: Totals
    expected_delivery_date: ExtractedField[dt.date] | None = None
    delivery_address: ExtractedField[str] | None = None
    payment_terms: ExtractedField[str] | None = None
    contract_reference: ExtractedField[str] | None = None

    @field_validator("line_items")
    @classmethod
    def _unique_lines(cls, lines: list[LineItem]) -> list[LineItem]:
        """Line numbers must be unique."""
        _check_unique_line_numbers(lines)
        return lines


class GoodsReceivedNote(SchemaModel):
    """Goods received note."""

    grn_number: ExtractedField[str]
    grn_date: ExtractedField[dt.date]
    po_number: ExtractedField[str]
    supplier: Party
    line_items: Annotated[list[GoodsReceivedLineItem], Field(min_length=1)]
    received_by: ExtractedField[str] | None = None
    delivery_note_number: ExtractedField[str] | None = None

    @field_validator("line_items")
    @classmethod
    def _unique_lines(cls, lines: list[GoodsReceivedLineItem]) -> list[GoodsReceivedLineItem]:
        """Line numbers must be unique."""
        _check_unique_line_numbers(lines)
        return lines


class DocumentError(SchemaModel):
    """An error recorded while processing a document."""

    code: str
    message: str


_DATA_MODELS: dict[str, type[SchemaModel]] = {
    "invoice": Invoice,
    "purchase_order": PurchaseOrder,
    "goods_received_note": GoodsReceivedNote,
}


class ExtractedDocument(SchemaModel):
    """Envelope around the data extracted from one document."""

    schema_version: Literal["1.0"]
    document_id: UUID4
    case_id: UUID4
    document_type: Literal[
        "invoice", "purchase_order", "goods_received_note", "contract", "unknown"
    ]
    type_confidence: ConfidenceValue
    file_name: Annotated[str, Field(min_length=1)]
    file_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    page_count: Annotated[int, Field(ge=1)]
    pdf_kind: Literal["native", "scanned", "mixed"]
    language: Literal["fr", "en", "ar", "mixed"]
    processed_at: AwareDatetime
    pipeline_version: str
    data: Invoice | PurchaseOrder | GoodsReceivedNote | None
    warnings: list[str]
    errors: list[DocumentError]

    @field_validator("data", mode="before")
    @classmethod
    def _parse_data(cls, data: Any, info: ValidationInfo) -> Any:
        """Parse ``data`` as the model that matches ``document_type``."""
        model = _DATA_MODELS.get(info.data.get("document_type", ""))
        if model is not None and isinstance(data, dict):
            return model.model_validate(data)
        return data

    @field_validator("processed_at")
    @classmethod
    def _to_utc(cls, value: dt.datetime) -> dt.datetime:
        """Store the timestamp in UTC."""
        return value.astimezone(dt.UTC)

    @field_serializer("processed_at", when_used="json")
    def _serialize_processed_at(self, value: dt.datetime) -> str:
        """Write the timestamp in ISO 8601 with a ``Z`` suffix."""
        return value.isoformat().replace("+00:00", "Z")

    @model_validator(mode="after")
    def _check_data_matches_type(self) -> Self:
        """``data`` must match ``document_type`` (and be null for contract/unknown)."""
        expected = _DATA_MODELS.get(self.document_type)
        if expected is None:
            if self.data is not None:
                raise ValueError(f"data doit être null pour document_type={self.document_type}")
        elif not isinstance(self.data, expected):
            raise ValueError(f"data doit être de type {expected.__name__}")
        return self
