"""Line items and totals."""

from typing import Annotated

from pydantic import Field

from omniaudit.shared.schemas.fields import ExtractedField
from omniaudit.shared.schemas.types import DecimalValue, SchemaModel


class LineItem(SchemaModel):
    """A priced line of an invoice or a purchase order."""

    line_number: Annotated[int, Field(ge=1)]
    item_reference: ExtractedField[str]
    description: ExtractedField[str]
    quantity: ExtractedField[DecimalValue]
    unit: ExtractedField[str]
    unit_price: ExtractedField[DecimalValue]
    line_total: ExtractedField[DecimalValue]
    discount_rate: ExtractedField[DecimalValue] | None = None
    discount_amount: ExtractedField[DecimalValue] | None = None
    tax_rate: ExtractedField[DecimalValue] | None = None


class GoodsReceivedLineItem(SchemaModel):
    """A received line of a goods received note (no price)."""

    line_number: Annotated[int, Field(ge=1)]
    item_reference: ExtractedField[str]
    description: ExtractedField[str]
    quantity: ExtractedField[DecimalValue]
    unit: ExtractedField[str]
    quantity_rejected: ExtractedField[DecimalValue] | None = None
    condition: ExtractedField[str] | None = None


class TaxBreakdownEntry(SchemaModel):
    """Tax base and amount for one rate."""

    rate: DecimalValue
    base: DecimalValue
    amount: DecimalValue


class Totals(SchemaModel):
    """Document totals."""

    subtotal: ExtractedField[DecimalValue]
    tax_total: ExtractedField[DecimalValue]
    total_excl_tax: ExtractedField[DecimalValue]
    total_incl_tax: ExtractedField[DecimalValue]
    global_discount: ExtractedField[DecimalValue] | None = None
    shipping_cost: ExtractedField[DecimalValue] | None = None
    tax_breakdown: list[TaxBreakdownEntry] | None = None
