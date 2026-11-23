"""Drawing of an invoice on A4 pages and recording of the position of every drawn value."""

import hashlib
import io
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal
from functools import partial
from typing import Any, Literal

from reportlab.lib.colors import Color
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen.canvas import Canvas

from omniaudit.datagen.invoice_pdf.layouts import (
    LAYOUT_SPECS,
    PAGE_HEIGHT,
    PAGE_WIDTH,
    Column,
    Layout,
    select_layout,
)
from omniaudit.datagen.invoice_pdf.models import (
    LAYOUTS,
    InvoicePdfTruth,
    LayoutName,
    RenderedField,
)
from omniaudit.shared.schemas import ExtractedField, Invoice, LineItem, Party

_BLACK = Color(0, 0, 0)
_WHITE = Color(1, 1, 1)
_BAND = Color(0.12, 0.25, 0.45)
_SHADE = Color(0.93, 0.94, 0.96)
_HEAD_FILL = Color(0.88, 0.88, 0.88)
_MIN_SIZE = 6.0
_BOTTOM = PAGE_HEIGHT - 50
_CENT = Decimal("0.01")
Align = Literal["left", "right", "center"]


def _round2(number: float) -> Decimal:
    """Convert a reportlab number to a ``Decimal`` rounded to 0.01, half up."""
    return Decimal(str(number)).quantize(_CENT, rounding=ROUND_HALF_UP)


def _present(field: ExtractedField[Any] | None) -> Any:
    """Value of an optional field, or ``None`` when the field or its value is absent."""
    return None if field is None else field.value


class _Sheet:
    """A reportlab canvas that records every value it draws (one function for all of them)."""

    def __init__(self, layout: Layout, title: str, total_pages: int) -> None:
        """Open a document with fixed metadata; ``total_pages`` feeds the footer."""
        self.layout = layout
        self.total_pages = total_pages
        self.page = 1
        self.fields: list[RenderedField] = []
        self._buffer = io.BytesIO()
        self._canvas = Canvas(self._buffer, pagesize=(PAGE_WIDTH, PAGE_HEIGHT), invariant=1)
        self._canvas.setTitle(title)
        self._canvas.setAuthor("")
        self._canvas.setCreator("")
        self._canvas.setProducer("")
        self._canvas.setSubject("")

    def _draw(
        self,
        text: str,
        x: float,
        baseline: float,
        *,
        align: Align,
        bold: bool,
        size: float | None,
        max_width: float | None,
        color: Color,
    ) -> tuple[float, float, float, float]:
        """Draw ``text`` and return its box ``(x0, y_top, x1, y_bottom)``, origin top-left."""
        font = self.layout.bold_font if bold else self.layout.font
        size = self.layout.size if size is None else size
        width = pdfmetrics.stringWidth(text, font, size)
        while max_width is not None and width > max_width and size > _MIN_SIZE:
            size = max(_MIN_SIZE, size - 0.5)
            width = pdfmetrics.stringWidth(text, font, size)
        if max_width is not None and width > max_width:
            raise ValueError(f"Valeur trop large pour sa cellule : {text!r}")
        x0 = {"left": x, "right": x - width, "center": x - width / 2}[align]
        ascent, descent = pdfmetrics.getAscentDescent(font, size)
        self._canvas.setFont(font, size)
        self._canvas.setFillColor(color)
        self._canvas.drawString(x0, PAGE_HEIGHT - baseline, text)
        return x0, baseline - ascent, x0 + width, baseline - descent

    def put(
        self,
        path: str,
        text: str,
        x: float,
        baseline: float,
        *,
        align: Align = "left",
        bold: bool = False,
        size: float | None = None,
        max_width: float | None = None,
        color: Color = _BLACK,
    ) -> float:
        """Draw a field value, record it under ``path`` and return its right edge."""
        x0, top, x1, bottom = self._draw(
            text, x, baseline, align=align, bold=bold, size=size, max_width=max_width, color=color
        )
        self.fields.append(
            RenderedField(
                path=path,
                page=self.page,
                bbox=(_round2(x0), _round2(top), _round2(x1), _round2(bottom)),
                text=text,
            )
        )
        return x1

    def label(
        self,
        text: str,
        x: float,
        baseline: float,
        *,
        align: Align = "left",
        bold: bool = False,
        size: float | None = None,
        color: Color = _BLACK,
    ) -> float:
        """Draw a label (not recorded) and return its right edge."""
        return self._draw(
            text, x, baseline, align=align, bold=bold, size=size, max_width=None, color=color
        )[2]

    def rect(
        self, x: float, top: float, width: float, height: float, *, fill: Color | None
    ) -> None:
        """Draw a rectangle (top-left origin), filled and/or stroked."""
        if fill is not None:
            self._canvas.setFillColor(fill)
        self._canvas.setStrokeColor(_BLACK)
        self._canvas.setLineWidth(0.5)
        self._canvas.rect(
            x,
            PAGE_HEIGHT - top - height,
            width,
            height,
            stroke=int(fill is None),
            fill=int(fill is not None),
        )

    def line(self, x0: float, y0: float, x1: float, y1: float) -> None:
        """Draw a thin line (top-left origin)."""
        self._canvas.setStrokeColor(_BLACK)
        self._canvas.setLineWidth(0.5)
        self._canvas.line(x0, PAGE_HEIGHT - y0, x1, PAGE_HEIGHT - y1)

    def _footer(self) -> None:
        """Draw ``Page x / y`` at the bottom of the current page."""
        text = f"Page {self.page} / {self.total_pages}"
        self.label(text, PAGE_WIDTH / 2, PAGE_HEIGHT - 28, align="center", size=8)

    def new_page(self) -> None:
        """Close the current page and start the next one."""
        self._footer()
        self._canvas.showPage()
        self.page += 1

    def finish(self) -> bytes:
        """Close the last page and return the PDF bytes."""
        self._footer()
        self._canvas.showPage()
        self._canvas.save()
        return self._buffer.getvalue()


class _InvoicePrinter:
    """Lays an invoice out on a sheet according to a layout."""

    def __init__(self, invoice: Invoice, layout: Layout, total_pages: int) -> None:
        """Prepare the sheet; nothing is drawn until ``run``."""
        self.invoice = invoice
        self.layout = layout
        number = _present(invoice.invoice_number)
        title = "Facture" if number is None else f"Facture {number}"
        self.sheet = _Sheet(layout, title, total_pages)
        self.left = layout.margin
        self.right = PAGE_WIDTH - layout.margin
        self.pitch = layout.size + 4
        self.pad = 3.0 if layout.size < 9 else 4.0

    def _baseline(self, top: float, height: float) -> float:
        """Baseline that centres a line of text in a band of ``height`` starting at ``top``."""
        return top + height / 2 + self.layout.size * 0.35

    def _value(
        self,
        path: str,
        field: ExtractedField[Any] | None,
        render: Callable[[Any], str],
        x: float,
        baseline: float,
        **options: Any,
    ) -> bool:
        """Draw a field if present; return whether something was drawn."""
        value = _present(field)
        if value is None:
            return False
        self.sheet.put(path, render(value), x, baseline, **options)
        return True

    def _labelled(
        self,
        key: str,
        path: str,
        field: ExtractedField[Any] | None,
        render: Callable[[Any], str],
        x: float,
        baseline: float,
        limit: float,
    ) -> bool:
        """Draw ``label :`` then the value of ``field`` on the same line."""
        if _present(field) is None:
            return False
        end = self.sheet.label(f"{self.layout.labels[key]} :", x, baseline)
        self._value(path, field, render, end + 6, baseline, max_width=limit - end - 6)
        return True

    def _header(self) -> float:
        """Draw the title, the party blocks and the invoice references; return the next y."""
        layout, sheet, invoice = self.layout, self.sheet, self.invoice
        column = PAGE_WIDTH / 2 - layout.margin - 8
        skip_name = layout.band
        if layout.band:
            sheet.rect(0, 0, PAGE_WIDTH, 64, fill=_BAND)
            name = _present(invoice.supplier.name)
            title = layout.labels["title"]
            title_width = pdfmetrics.stringWidth(title, layout.bold_font, 16)
            if name is not None:
                sheet.put(
                    "supplier.name",
                    name,
                    self.left,
                    40,
                    bold=True,
                    size=16,
                    max_width=self.right - title_width - 12 - self.left,
                    color=_WHITE,
                )
            sheet.label(title, self.right, 40, align="right", bold=True, size=16, color=_WHITE)
            y = 86.0
        elif layout.name == "classique":
            sheet.label(
                layout.labels["title"], PAGE_WIDTH / 2, 50, align="center", bold=True, size=18
            )
            y = 80.0
        else:
            sheet.label(layout.labels["title"], self.left, 44, bold=True, size=12)
            y = 64.0
        supplier_end = self._party(invoice.supplier, "supplier", self.left, y, column, skip_name)
        buyer_x = PAGE_WIDTH / 2 + 8
        buyer_end = self._party(invoice.buyer, "buyer", buyer_x, y, column, False)
        y = max(supplier_end, buyer_end) + 8
        fmt = layout.formats
        left_y = right_y = y
        for key, path, field, render in (
            ("invoice_number", "invoice_number", invoice.invoice_number, str),
            ("invoice_date", "invoice_date", invoice.invoice_date, fmt.date_text),
            ("currency", "currency", invoice.currency, fmt.currency),
        ):
            if self._labelled(key, path, field, render, self.left, left_y, self.left + column):
                left_y += self.pitch
        for key, field in (
            ("po_number", invoice.po_number),
            ("grn_number", invoice.grn_number),
            ("contract_reference", invoice.contract_reference),
        ):
            if self._labelled(key, key, field, str, buyer_x, right_y, self.right):
                right_y += self.pitch
        return max(left_y, right_y) + 10

    def _party(
        self, party: Party, role: str, x: float, y: float, width: float, skip_name: bool
    ) -> float:
        """Draw a supplier or buyer block starting at ``y``; return the y below it."""
        layout, sheet = self.layout, self.sheet
        sheet.label(layout.labels[role], x, y, bold=True)
        y += self.pitch
        if not skip_name and self._value(
            f"{role}.name", party.name, str, x, y, bold=True, max_width=width
        ):
            y += self.pitch
        for key, field, render in (
            ("address", party.address, str),
            ("country", party.country, layout.formats.country),
        ):
            if self._value(f"{role}.{key}", field, render, x, y, max_width=width):
                y += self.pitch
        for key in ("tax_id", "iban"):
            if self._labelled(key, f"{role}.{key}", getattr(party, key), str, x, y, x + width):
                y += self.pitch
        return y

    def _table_header(self, top: float) -> float:
        """Draw the header row of the line-item table; return the y of the first line row."""
        layout, sheet = self.layout, self.sheet
        height = layout.row_height
        total = sum(column.width for column in layout.columns)
        if layout.band:
            sheet.rect(self.left, top, total, height, fill=_BAND)
        elif layout.grid:
            sheet.rect(self.left, top, total, height, fill=_HEAD_FILL)
            sheet.rect(self.left, top, total, height, fill=None)
        color = _WHITE if layout.band else _BLACK
        x = self.left
        for column in layout.columns:
            anchor, align = self._anchor(column, x)
            sheet.label(
                column.label,
                anchor,
                self._baseline(top, height),
                align=align,
                bold=True,
                color=color,
            )
            if layout.grid and x > self.left:
                sheet.line(x, top, x, top + height)
            x += column.width
        if layout.header_rule:
            sheet.line(self.left, top + height, self.left + total, top + height)
        return top + height

    def _anchor(self, column: Column, x: float) -> tuple[float, Align]:
        """Text anchor and alignment of a cell that starts at ``x``."""
        if column.align == "right":
            return x + column.width - self.pad, "right"
        return x + self.pad, "left"

    def _row(self, index: int, line: LineItem, top: float, height: float) -> None:
        """Draw one line item in the row starting at ``top``."""
        layout, sheet = self.layout, self.sheet
        fmt = layout.formats
        total = sum(column.width for column in layout.columns)
        if layout.shading and index % 2 == 1:
            sheet.rect(self.left, top, total, height, fill=_SHADE)
        elif layout.grid:
            sheet.rect(self.left, top, total, height, fill=None)
        first = self._baseline(top, layout.row_height)
        second = first + layout.size + 2
        base = f"line_items[{index}]"
        unit = _present(line.unit)
        x = self.left
        for column in layout.columns:
            anchor, align = self._anchor(column, x)
            options: dict[str, Any] = {"align": align, "max_width": column.width - 2 * self.pad}
            key = column.key
            if key == "line_number":
                sheet.put(f"{base}.line_number", str(line.line_number), anchor, first, **options)
            elif key == "discount":
                drawn = self._value(
                    f"{base}.discount_rate",
                    line.discount_rate,
                    fmt.rate_text,
                    anchor,
                    first,
                    **options,
                )
                self._value(
                    f"{base}.discount_amount",
                    line.discount_amount,
                    fmt.amount,
                    anchor,
                    second if drawn else first,
                    **options,
                )
            else:
                field = getattr(line, key)
                render: Callable[[Any], str]
                if key == "quantity":
                    render = partial(fmt.quantity, unit=unit)
                elif key in ("unit_price", "line_total"):
                    render = fmt.amount
                elif key == "tax_rate":
                    render = fmt.rate_text
                else:
                    render = str
                self._value(f"{base}.{key}", field, render, anchor, first, **options)
            if layout.grid and x > self.left:
                sheet.line(x, top, x, top + height)
            x += column.width

    def _table(self, y: float) -> float:
        """Draw the line items, with the header repeated on every page; return the y below."""
        layout, sheet = self.layout, self.sheet
        y = self._table_header(y)
        for index, line in enumerate(self.invoice.line_items):
            two_lines = _present(line.discount_rate) is not None and (
                _present(line.discount_amount) is not None
            )
            height = layout.row_height + (layout.size + 2 if two_lines else 0)
            if y + height > _BOTTOM:
                sheet.new_page()
                y = self._table_header(layout.margin + 10)
            self._row(index, line, y, height)
            y += height
        return y

    def _totals_rows(self) -> list[tuple[str, str, ExtractedField[Any] | None]]:
        """Single-value rows of the totals block, in order, split around the VAT rows."""
        totals = self.invoice.totals
        return [
            ("subtotal", "totals.subtotal", totals.subtotal),
            ("shipping", "totals.shipping_cost", totals.shipping_cost),
            ("discount", "totals.global_discount", totals.global_discount),
        ]

    def _tail(self) -> list[tuple[str, str, ExtractedField[Any] | None, Callable[[Any], str]]]:
        """Payment terms, due date and notes, drawn under the totals."""
        invoice = self.invoice
        return [
            ("payment_terms", "payment_terms", invoice.payment_terms, str),
            ("due_date", "due_date", invoice.due_date, self.layout.formats.date_text),
            ("notes", "notes", invoice.notes, str),
        ]

    def _totals(self, y: float) -> None:
        """Draw the totals block, then payment terms, due date and notes, on one page."""
        layout, sheet, totals = self.layout, self.sheet, self.invoice.totals
        fmt = layout.formats
        before = [r for r in self._totals_rows() if _present(r[2]) is not None]
        entries = totals.tax_breakdown or []
        after = [
            (key, path, field)
            for key, path, field in (
                ("tax_total", "totals.tax_total", totals.tax_total),
                ("total_excl", "totals.total_excl_tax", totals.total_excl_tax),
                ("total_incl", "totals.total_incl_tax", totals.total_incl_tax),
            )
            if _present(field) is not None
        ]
        tail = [item for item in self._tail() if _present(item[2]) is not None]
        pitch = layout.row_height
        rows = len(before) + len(after) + (len(entries) + 1 if entries else 0)
        box_height = rows * pitch + 8
        tail_height = len(tail) * self.pitch + 14 if tail else 0
        if y + box_height + tail_height > _BOTTOM:
            sheet.new_page()
            y = layout.margin + 10
        box_x = self.right - layout.box_width
        value_right = self.right - 6
        label_x = box_x + 6
        if layout.totals_box:
            sheet.rect(box_x, y, layout.box_width, box_height, fill=None)
        top = y + 4

        def single(key: str, path: str, field: ExtractedField[Any] | None, bold: bool) -> None:
            nonlocal top
            base = self._baseline(top, pitch)
            sheet.label(layout.labels[key], label_x, base, bold=bold)
            self._value(path, field, fmt.amount, value_right, base, align="right", bold=bold)
            top += pitch

        for key, path, field in before:
            single(key, path, field, False)
        if entries:
            base = self._baseline(top, pitch)
            sheet.label(
                layout.labels["rate"], box_x + layout.rate_right, base, align="right", bold=True
            )
            sheet.label(
                layout.labels["base"], box_x + layout.base_right, base, align="right", bold=True
            )
            sheet.label(layout.labels["vat_amount"], value_right, base, align="right", bold=True)
            top += pitch
        for number, entry in enumerate(entries):
            base = self._baseline(top, pitch)
            path = f"totals.tax_breakdown[{number}]"
            sheet.label(layout.labels["vat"], label_x, base)
            sheet.put(
                f"{path}.rate",
                fmt.rate_text(entry.rate),
                box_x + layout.rate_right,
                base,
                align="right",
            )
            sheet.put(
                f"{path}.base",
                fmt.amount(entry.base),
                box_x + layout.base_right,
                base,
                align="right",
            )
            sheet.put(f"{path}.amount", fmt.amount(entry.amount), value_right, base, align="right")
            top += pitch
        for key, path, field in after:
            single(key, path, field, key == "total_incl")
        y = y + box_height + 14
        for key, path, field, render in tail:
            self._labelled(key, path, field, render, self.left, y, self.right)
            y += self.pitch

    def run(self) -> tuple[bytes, list[RenderedField], int]:
        """Draw the whole invoice; return the PDF bytes, the recorded fields and the page count."""
        y = self._header()
        y = self._table(y) + 14
        self._totals(y)
        return self.sheet.finish(), self.sheet.fields, self.sheet.page


def render_invoice_pdf(
    invoice: Invoice, *, layout: LayoutName | None = None
) -> tuple[bytes, InvoicePdfTruth]:
    """Render ``invoice`` as a native PDF and return it with its ground-truth sidecar.

    The result depends only on the field values of ``invoice`` (never on ``raw_text``, evidence
    or confidence), so equal values give identical bytes. ``layout=None`` uses ``select_layout``.
    The arithmetic of the invoice is not checked: what is given is what is drawn.
    """
    if layout is None:
        layout = select_layout(invoice)
    elif layout not in LAYOUTS:
        raise ValueError(f"Mise en page inconnue : {layout!r}")
    spec = LAYOUT_SPECS[layout]
    pdf, fields, pages = _InvoicePrinter(invoice, spec, 1).run()
    if pages != 1:
        pdf, fields, pages = _InvoicePrinter(invoice, spec, pages).run()
    truth = InvoicePdfTruth(
        layout=layout,
        page_width=_round2(PAGE_WIDTH),
        page_height=_round2(PAGE_HEIGHT),
        page_count=pages,
        pdf_sha256=hashlib.sha256(pdf).hexdigest(),
        fields=fields,
    )
    return pdf, truth
