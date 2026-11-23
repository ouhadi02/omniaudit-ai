"""French formatting of dates, amounts, quantities, rates, currencies and countries."""

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from omniaudit.datagen.invoice_pdf.models import LayoutName

MONTH_NAMES: tuple[str, ...] = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)
"""French month names, January first."""

COUNTRY_NAMES: dict[str, str] = {"MA": "Maroc", "FR": "France"}
"""French name of the countries drawn by name; other codes are drawn as is."""

CURRENCY_LABELS: dict[str, str] = {"MAD": "DH"}
"""Short currency label used by the compact layout; other codes are drawn as is."""

INTEGER_UNITS: frozenset[str] = frozenset({"PCE", "BOX", "PAL", "H", "OTHER"})
"""Units counted in whole numbers: an integral quantity is drawn without decimals."""

DateStyle = Literal["slash", "long", "dot"]
RateStyle = Literal["fixed", "trim", "tight"]


def format_decimal(value: Decimal, *, min_places: int, group: bool) -> str:
    """Write ``value`` with a decimal comma, at least ``min_places`` decimals, never rounded.

    With ``group`` the integer part is grouped by thousands with a plain space (U+0020).
    """
    text = format(value, "f")
    sign = "-" if text.startswith("-") else ""
    whole, _, fraction = text.lstrip("-").partition(".")
    fraction = fraction.ljust(min_places, "0")
    if group:
        whole = f"{int(whole):,}".replace(",", " ")
    return f"{sign}{whole},{fraction}" if fraction else f"{sign}{whole}"


@dataclass(frozen=True)
class Formats:
    """Formatting conventions of one layout."""

    date: DateStyle
    group: bool
    rate: RateStyle
    short_currency: bool

    def date_text(self, value: dt.date) -> str:
        """Date as ``15/08/2025``, ``15 août 2025`` or ``15.08.2025`` (by style)."""
        if self.date == "long":
            return f"{value.day} {MONTH_NAMES[value.month - 1]} {value.year}"
        separator = "/" if self.date == "slash" else "."
        return f"{value.day:02d}{separator}{value.month:02d}{separator}{value.year:04d}"

    def amount(self, value: Decimal) -> str:
        """Amount or unit price: its own scale, at least two decimals."""
        return format_decimal(value, min_places=2, group=self.group)

    def quantity(self, value: Decimal, unit: str | None) -> str:
        """Quantity: whole number for integral values in integer units, else 3+ decimals."""
        if unit in INTEGER_UNITS and value == value.to_integral_value():
            return format_decimal(value, min_places=0, group=self.group).partition(",")[0]
        return format_decimal(value, min_places=3, group=self.group)

    def rate_text(self, value: Decimal) -> str:
        """Percentage: ``20,00 %``, ``20 %`` (zeros trimmed) or ``20,00%`` (by style)."""
        if self.rate == "trim":
            return f"{format_decimal(value.normalize(), min_places=0, group=False)} %"
        number = format_decimal(value, min_places=2, group=False)
        return f"{number}%" if self.rate == "tight" else f"{number} %"

    def currency(self, code: str) -> str:
        """Currency code, or its short label in the compact layout."""
        return CURRENCY_LABELS.get(code, code) if self.short_currency else code

    def country(self, code: str) -> str:
        """French country name, or the code itself when unknown."""
        return COUNTRY_NAMES.get(code, code)


FORMATS: dict[LayoutName, Formats] = {
    "classique": Formats(date="slash", group=True, rate="fixed", short_currency=False),
    "moderne": Formats(date="long", group=True, rate="trim", short_currency=False),
    "compact": Formats(date="dot", group=False, rate="tight", short_currency=True),
}
"""Formatting conventions per layout."""
