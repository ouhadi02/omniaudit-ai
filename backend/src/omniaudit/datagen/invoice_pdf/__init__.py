"""Native PDF rendering of the generated invoices, with a ground-truth sidecar of every field."""

from omniaudit.datagen.invoice_pdf.formatting import (
    COUNTRY_NAMES,
    CURRENCY_LABELS,
    FORMATS,
    INTEGER_UNITS,
    MONTH_NAMES,
    Formats,
    format_decimal,
)
from omniaudit.datagen.invoice_pdf.layouts import select_layout
from omniaudit.datagen.invoice_pdf.models import (
    LAYOUTS,
    InvoicePdfTruth,
    LayoutName,
    RenderedField,
)
from omniaudit.datagen.invoice_pdf.render import render_invoice_pdf

__all__ = [
    "COUNTRY_NAMES",
    "CURRENCY_LABELS",
    "FORMATS",
    "INTEGER_UNITS",
    "LAYOUTS",
    "MONTH_NAMES",
    "Formats",
    "InvoicePdfTruth",
    "LayoutName",
    "RenderedField",
    "format_decimal",
    "render_invoice_pdf",
    "select_layout",
]
