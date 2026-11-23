"""Specification of the three invoice layouts: fonts, columns, labels and drawing options."""

import hashlib
from dataclasses import dataclass
from typing import Literal

from omniaudit.datagen.catalogue import SUPPLIERS
from omniaudit.datagen.invoice_pdf.formatting import FORMATS, Formats
from omniaudit.datagen.invoice_pdf.models import LAYOUTS, LayoutName
from omniaudit.shared.schemas import Invoice, normalize_party_name

PAGE_WIDTH = 595.2755905511812
"""A4 width in points."""

PAGE_HEIGHT = 841.8897637795277
"""A4 height in points."""


@dataclass(frozen=True)
class Column:
    """A column of the line-item table."""

    key: str
    label: str
    width: float
    align: Literal["left", "right"]


@dataclass(frozen=True)
class Layout:
    """Everything that differs from one layout to another."""

    name: LayoutName
    formats: Formats
    font: str
    bold_font: str
    size: float
    margin: float
    row_height: float
    columns: tuple[Column, ...]
    labels: dict[str, str]
    band: bool
    grid: bool
    shading: bool
    header_rule: bool
    totals_box: bool
    box_width: float
    rate_right: float
    base_right: float


def _columns(spec: list[tuple[str, str, float, Literal["left", "right"]]]) -> tuple[Column, ...]:
    """Build the columns from ``(key, label, width, align)`` tuples."""
    return tuple(Column(*item) for item in spec)


_COMMON_LABELS = {
    "supplier": "Fournisseur",
    "buyer": "Client",
    "tax_id": "ICE",
    "iban": "IBAN",
    "vat": "TVA",
}

LAYOUT_SPECS: dict[LayoutName, Layout] = {
    "classique": Layout(
        name="classique",
        formats=FORMATS["classique"],
        font="Helvetica",
        bold_font="Helvetica-Bold",
        size=9,
        margin=32,
        row_height=16,
        columns=_columns(
            [
                ("item_reference", "Réf.", 54, "left"),
                ("description", "Désignation", 190, "left"),
                ("quantity", "Qté", 36, "right"),
                ("unit", "Unité", 34, "left"),
                ("unit_price", "P.U. HT", 62, "right"),
                ("discount", "Remise", 46, "right"),
                ("tax_rate", "TVA", 46, "right"),
                ("line_total", "Total HT", 63, "right"),
            ]
        ),
        labels={
            **_COMMON_LABELS,
            "title": "FACTURE",
            "invoice_number": "Facture n°",
            "invoice_date": "Date",
            "due_date": "Échéance",
            "currency": "Devise",
            "po_number": "Commande n°",
            "grn_number": "Bon de réception n°",
            "contract_reference": "Contrat réf.",
            "payment_terms": "Conditions de paiement",
            "notes": "Notes",
            "subtotal": "Sous-total HT",
            "shipping": "Frais de transport",
            "discount": "Remise globale",
            "rate": "Taux",
            "base": "Base HT",
            "vat_amount": "Montant TVA",
            "tax_total": "Total TVA",
            "total_excl": "Total HT",
            "total_incl": "Total TTC",
        },
        band=False,
        grid=True,
        shading=False,
        header_rule=False,
        totals_box=False,
        box_width=250,
        rate_right=100,
        base_right=172,
    ),
    "moderne": Layout(
        name="moderne",
        formats=FORMATS["moderne"],
        font="Helvetica",
        bold_font="Helvetica-Bold",
        size=9,
        margin=32,
        row_height=18,
        columns=_columns(
            [
                ("description", "Désignation", 190, "left"),
                ("item_reference", "Réf.", 54, "left"),
                ("unit", "Unité", 36, "left"),
                ("quantity", "Qté", 38, "right"),
                ("unit_price", "P.U. HT", 62, "right"),
                ("discount", "Remise", 46, "right"),
                ("tax_rate", "TVA", 46, "right"),
                ("line_total", "Montant HT", 59, "right"),
            ]
        ),
        labels={
            **_COMMON_LABELS,
            "title": "FACTURE",
            "invoice_number": "Numéro de facture",
            "invoice_date": "Date de facture",
            "due_date": "Date d'échéance",
            "currency": "Devise",
            "po_number": "Bon de commande",
            "grn_number": "Bon de réception",
            "contract_reference": "Contrat",
            "payment_terms": "Conditions de paiement",
            "notes": "Notes",
            "subtotal": "Sous-total HT",
            "shipping": "Frais de transport",
            "discount": "Remise globale",
            "rate": "Taux",
            "base": "Base HT",
            "vat_amount": "Montant TVA",
            "tax_total": "Total TVA",
            "total_excl": "Total HT",
            "total_incl": "Total TTC",
        },
        band=True,
        grid=False,
        shading=True,
        header_rule=False,
        totals_box=True,
        box_width=250,
        rate_right=100,
        base_right=172,
    ),
    "compact": Layout(
        name="compact",
        formats=FORMATS["compact"],
        font="Times-Roman",
        bold_font="Times-Bold",
        size=8,
        margin=30,
        row_height=12,
        columns=_columns(
            [
                ("line_number", "N°", 20, "left"),
                ("item_reference", "Réf.", 52, "left"),
                ("description", "Désignation", 205, "left"),
                ("quantity", "Qté", 36, "right"),
                ("unit", "U.", 28, "left"),
                ("unit_price", "P.U.", 58, "right"),
                ("discount", "Rem.", 40, "right"),
                ("tax_rate", "TVA", 40, "right"),
                ("line_total", "Total", 56, "right"),
            ]
        ),
        labels={
            **_COMMON_LABELS,
            "title": "FACTURE",
            "invoice_number": "Fact. n°",
            "invoice_date": "Date",
            "due_date": "Éch.",
            "currency": "Dev.",
            "po_number": "Réf. cde",
            "grn_number": "BR n°",
            "contract_reference": "Contrat",
            "payment_terms": "Paiement",
            "notes": "Notes",
            "subtotal": "Sous-total",
            "shipping": "Transport",
            "discount": "Remise",
            "rate": "Taux",
            "base": "Base",
            "vat_amount": "Montant",
            "tax_total": "Total TVA",
            "total_excl": "Total HT",
            "total_incl": "Total TTC",
        },
        band=False,
        grid=False,
        shading=False,
        header_rule=True,
        totals_box=False,
        box_width=220,
        rate_right=96,
        base_right=160,
    ),
}


def select_layout(invoice: Invoice) -> LayoutName:
    """Layout of an invoice, deterministic from its supplier only.

    A catalogue supplier number ``k`` uses ``LAYOUTS[k % 3]``. Any other supplier uses the
    layout given by the SHA-256 of its normalised name.
    """
    name = invoice.supplier.normalized_name
    for index, supplier in enumerate(SUPPLIERS):
        if normalize_party_name(supplier.name) == name:
            return LAYOUTS[index % len(LAYOUTS)]
    return LAYOUTS[int(hashlib.sha256(name.encode("utf-8")).hexdigest(), 16) % len(LAYOUTS)]
