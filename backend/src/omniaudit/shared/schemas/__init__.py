"""Shared Pydantic v2 schemas for extracted documents (contract version 1.0)."""

from omniaudit.shared.schemas.documents import (
    SCHEMA_VERSION,
    DocumentError,
    ExtractedDocument,
    GoodsReceivedNote,
    Invoice,
    PurchaseOrder,
)
from omniaudit.shared.schemas.evidence import Evidence
from omniaudit.shared.schemas.fields import UNCERTAIN_THRESHOLD, ExtractedField, FieldStatus
from omniaudit.shared.schemas.lines import (
    GoodsReceivedLineItem,
    LineItem,
    TaxBreakdownEntry,
    Totals,
)
from omniaudit.shared.schemas.parties import Party, normalize_party_name
from omniaudit.shared.schemas.types import ConfidenceValue, DecimalValue, SchemaModel

__all__ = [
    "SCHEMA_VERSION",
    "UNCERTAIN_THRESHOLD",
    "ConfidenceValue",
    "DecimalValue",
    "DocumentError",
    "Evidence",
    "ExtractedDocument",
    "ExtractedField",
    "FieldStatus",
    "GoodsReceivedLineItem",
    "GoodsReceivedNote",
    "Invoice",
    "LineItem",
    "Party",
    "PurchaseOrder",
    "SchemaModel",
    "TaxBreakdownEntry",
    "Totals",
    "normalize_party_name",
]
