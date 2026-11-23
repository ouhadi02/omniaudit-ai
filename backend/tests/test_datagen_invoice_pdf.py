"""Tests of the invoice PDF renderer: bboxes, completeness, formatting, layouts, pagination."""

import datetime as dt
import hashlib
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import pymupdf
import pytest

import omniaudit.datagen as datagen
from omniaudit.datagen import (
    LAYOUTS,
    InvoicePdfTruth,
    generate_dataset,
    generate_scenario,
    render_invoice_pdf,
    select_layout,
)
from omniaudit.datagen.catalogue import SUPPLIERS
from omniaudit.datagen.invoice_pdf import (
    COUNTRY_NAMES,
    CURRENCY_LABELS,
    FORMATS,
    MONTH_NAMES,
    format_decimal,
)
from omniaudit.shared.schemas import ExtractedField, Invoice, normalize_party_name


@pytest.fixture(scope="module")
def invoices() -> list[Invoice]:
    """Invoices of 40 mixed scenarios (clean and anomalous)."""
    found = []
    for scenario in generate_dataset(42, 40):
        assert isinstance(scenario.invoice.data, Invoice)
        found.append(scenario.invoice.data)
    return found


def _words_in(page: pymupdf.Page, bbox: tuple[Decimal, ...]) -> str:
    """Words whose centre lies in ``bbox`` (expanded by 1 pt), left to right, joined by a space."""
    x0, y0, x1, y1 = (float(v) for v in bbox)
    words = []
    for wx0, wy0, wx1, wy1, text, *_ in page.get_text("words"):
        cx, cy = (wx0 + wx1) / 2, (wy0 + wy1) / 2
        if x0 - 1 <= cx <= x1 + 1 and y0 - 1 <= cy <= y1 + 1:
            words.append((wx0, text))
    return " ".join(text for _, text in sorted(words))


def _check_geometry(pdf: bytes, truth: InvoicePdfTruth) -> None:
    """Independent reader: words in each bbox equal the text; boxes inside the page, disjoint."""
    document = pymupdf.open(stream=pdf, filetype="pdf")
    assert document.page_count == truth.page_count
    assert hashlib.sha256(pdf).hexdigest() == truth.pdf_sha256
    for field in truth.fields:
        page = document[field.page - 1]
        assert _words_in(page, field.bbox) == field.text, field.path
    for number in range(1, truth.page_count + 1):
        boxes = [f.bbox for f in truth.fields if f.page == number]
        for i, a in enumerate(boxes):
            for b in boxes[i + 1 :]:
                separate = a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]
                assert separate, (a, b)


def _expected_paths(invoice: Invoice) -> set[str]:
    """Paths of the non-null extracted fields of an invoice, plus tax-breakdown entries."""
    paths: set[str] = set()

    def walk(node: Any, prefix: str) -> None:
        if isinstance(node, ExtractedField):
            paths.add(prefix)
        elif isinstance(node, list):
            for i, item in enumerate(node):
                walk(item, f"{prefix}[{i}]")
        elif hasattr(node, "model_fields_set") and node is not None:
            for name in type(node).model_fields:
                if name == "normalized_name":
                    continue
                walk(getattr(node, name), f"{prefix}.{name}" if prefix else name)

    walk(invoice, "")
    for i, _ in enumerate(invoice.totals.tax_breakdown or []):
        paths |= {f"totals.tax_breakdown[{i}].{k}" for k in ("rate", "base", "amount")}
    return {p for p in paths if not p.endswith(".line_number")}


def _lookup(invoice: Invoice, path: str) -> Any:
    """Value found at ``path`` (independent traversal)."""
    node: Any = invoice
    for part in path.split("."):
        match = re.fullmatch(r"(\w+)(?:\[(\d+)\])?", part)
        assert match
        node = getattr(node, match[1])
        if match[2] is not None:
            node = node[int(match[2])]
        if isinstance(node, ExtractedField):
            node = node.value
    return node


def _parse_date(text: str) -> dt.date:
    """Parse the three French date styles."""
    if match := re.fullmatch(r"(\d\d)([/.])(\d\d)\2(\d{4})", text):
        return dt.date(int(match[4]), int(match[3]), int(match[1]))
    match = re.fullmatch(r"(\d{1,2}) (\S+) (\d{4})", text)
    assert match, text
    return dt.date(int(match[3]), MONTH_NAMES.index(match[2]) + 1, int(match[1]))


def _normalise(text: str, expected: Any) -> Any:
    """Bring a drawn text back to the type of ``expected`` (independent of the formatters)."""
    if isinstance(expected, Decimal):
        return Decimal(text.replace(" ", "").replace(",", ".").rstrip("%"))
    if isinstance(expected, dt.date):
        return _parse_date(text)
    for mapping in (COUNTRY_NAMES, CURRENCY_LABELS):
        for code, label in mapping.items():
            if text == label:
                return code
    return text


def _cases(invoices: list[Invoice]) -> list[tuple[Invoice, str]]:
    """Every invoice in every layout."""
    return [(invoice, layout) for invoice in invoices for layout in LAYOUTS]


def test_public_api() -> None:
    """AC1: names, version, dependencies and no PyMuPDF import under src."""
    assert datagen.GENERATOR_VERSION == "datagen-0.3.0"
    assert LAYOUTS == ("classique", "moderne", "compact")
    for name in ("select_layout", "render_invoice_pdf", "RenderedField", "InvoicePdfTruth"):
        assert name in datagen.__all__
    root = Path(datagen.__file__).parents[3]
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    runtime, _, dev = pyproject.partition("[project.optional-dependencies]")
    assert "reportlab" in runtime and "pymupdf" not in runtime
    assert "pymupdf" in dev.partition("[tool.")[0]
    for path in (root / "src").rglob("*.py"):
        assert not re.search(r"\b(import|from) (fitz|pymupdf)\b", path.read_text("utf-8"))


def test_bboxes_with_independent_reader(invoices: list[Invoice]) -> None:
    """AC2: words read by PyMuPDF inside each bbox equal the recorded text."""
    assert any(len(i.totals.tax_breakdown or []) >= 2 for i in invoices)
    assert any(i.totals.shipping_cost for i in invoices)
    assert any(line.discount_rate for i in invoices for line in i.line_items)
    for invoice, layout in _cases(invoices):
        pdf, truth = render_invoice_pdf(invoice, layout=layout)  # type: ignore[arg-type]
        assert truth.layout == layout
        _check_geometry(pdf, truth)


def test_completeness_and_values(invoices: list[Invoice]) -> None:
    """AC3 and AC4: all fields are listed once; texts normalise back to the stored values."""
    for invoice, layout in _cases(invoices):
        _, truth = render_invoice_pdf(invoice, layout=layout)  # type: ignore[arg-type]
        paths = [f.path for f in truth.fields]
        assert len(paths) == len(set(paths))
        assert {p for p in paths if not p.endswith(".line_number")} == _expected_paths(invoice)
        assert not any("normalized_name" in p for p in paths)
        for field in truth.fields:
            expected = _lookup(invoice, field.path)
            if field.path.endswith(".line_number"):
                continue
            assert _normalise(field.text, expected) == expected, (layout, field.path, field.text)
            assert field.text.count("\u00a0") == 0 and "\u202f" not in field.text


def test_formatters() -> None:
    """AC4: the formatting rules of the specification."""
    classic, modern, compact = FORMATS["classique"], FORMATS["moderne"], FORMATS["compact"]
    assert classic.amount(Decimal("1250.5")) == "1 250,50"
    assert compact.amount(Decimal("1250.5")) == "1250,50"
    assert classic.amount(Decimal("1125.5000")) == "1 125,5000"
    assert compact.amount(Decimal("1125.5000")) == "1125,5000"
    assert modern.rate_text(Decimal("0.00")) == "0 %"
    assert modern.rate_text(Decimal("5.50")) == "5,5 %"
    assert modern.rate_text(Decimal("20.00")) == "20 %"
    assert classic.rate_text(Decimal("20")) == "20,00 %"
    assert compact.rate_text(Decimal("20.00")) == "20,00%"
    assert classic.quantity(Decimal("12.000"), "PCE") == "12"
    assert classic.quantity(Decimal("1200.000"), "BOX") == "1 200"
    assert classic.quantity(Decimal("29.044"), "L") == "29,044"
    assert classic.quantity(Decimal("10.000"), "KG") == "10,000"
    assert classic.quantity(Decimal("1.500"), "PCE") == "1,500"
    assert modern.date_text(dt.date(2025, 8, 1)) == "1 août 2025"
    assert classic.date_text(dt.date(2025, 8, 15)) == "15/08/2025"
    assert compact.date_text(dt.date(2025, 8, 15)) == "15.08.2025"
    assert compact.currency("MAD") == "DH" and compact.currency("EUR") == "EUR"
    assert classic.currency("MAD") == "MAD"
    assert classic.country("MA") == "Maroc" and classic.country("XX") == "XX"
    assert format_decimal(Decimal("-1234.5"), min_places=2, group=True) == "-1 234,50"


def test_layouts_differ(invoices: list[Invoice]) -> None:
    """AC5: three different PDFs and different positions of the invoice number."""
    results = [render_invoice_pdf(invoices[0], layout=layout) for layout in LAYOUTS]
    assert len({pdf for pdf, _ in results}) == 3
    boxes = {
        next(f.bbox for f in truth.fields if f.path == "invoice_number") for _, truth in results
    }
    assert len(boxes) == 3
    assert {select_layout(i) for i in invoices} == set(LAYOUTS)
    assert {select_layout(s.invoice.data) for s in generate_dataset(42, 60)} == set(LAYOUTS)  # type: ignore[arg-type]


def test_select_layout(invoices: list[Invoice]) -> None:
    """AC5: catalogue order modulo 3, stable per supplier, hash fallback otherwise."""
    for invoice in invoices:
        name = invoice.supplier.normalized_name
        index = next(k for k, s in enumerate(SUPPLIERS) if normalize_party_name(s.name) == name)
        assert select_layout(invoice) == LAYOUTS[index % 3]
    unknown = invoices[0].model_copy(
        update={"supplier": invoices[0].supplier.model_copy(update={"normalized_name": "inconnu"})}
    )
    expected = LAYOUTS[int(hashlib.sha256(b"inconnu").hexdigest(), 16) % 3]
    assert select_layout(unknown) == expected
    assert render_invoice_pdf(unknown)[1].layout == expected
    with pytest.raises(ValueError):
        render_invoice_pdf(unknown, layout="autre")  # type: ignore[arg-type]


def test_determinism_and_metadata(invoices: list[Invoice]) -> None:
    """AC6 and AC10: identical bytes and truth; metadata names no tool."""
    for layout in LAYOUTS:
        first = render_invoice_pdf(invoices[1], layout=layout)
        assert first == render_invoice_pdf(invoices[1], layout=layout)
        metadata = pymupdf.open(stream=first[0], filetype="pdf").metadata
        assert metadata["title"] == f"Facture {_lookup(invoices[1], 'invoice_number')}"
        text = json.dumps(metadata).lower()
        for banned in ("reportlab", "pymupdf"):
            assert banned not in text
        assert not metadata["author"] and not metadata["creator"] and not metadata["producer"]


def test_duplicate_prior_invoice() -> None:
    """AC6: an exact resubmission renders byte-identically, a re-dated one differs."""
    seen = set()
    for index in range(1, 25):
        scenario = generate_scenario(42, index, "duplicate")
        assert isinstance(scenario.invoice.data, Invoice)
        prior = scenario.prior_invoices[0]
        assert isinstance(prior.data, Invoice)
        exact = prior.file_sha256 == scenario.invoice.file_sha256
        same = render_invoice_pdf(scenario.invoice.data) == render_invoice_pdf(prior.data)
        assert same == exact
        seen.add(exact)
    assert seen == {True, False}


def test_pagination(invoices: list[Invoice]) -> None:
    """AC7: many lines flow over pages, header repeated, totals on the last page."""
    base = invoices[0]
    lines = [
        base.line_items[i % len(base.line_items)].model_copy(update={"line_number": i + 1})
        for i in range(60)
    ]
    big = base.model_copy(update={"line_items": lines})
    for layout in LAYOUTS:
        pdf, truth = render_invoice_pdf(big, layout=layout)
        assert truth.page_count >= 2
        _check_geometry(pdf, truth)
        assert {f.path for f in truth.fields if not f.path.endswith(".line_number")} == (
            _expected_paths(big)
        )
        document = pymupdf.open(stream=pdf, filetype="pdf")
        for page in document:
            assert "Désignation" in page.get_text()
            assert f"Page {page.number + 1} / {truth.page_count}" in page.get_text()
        totals = [f.page for f in truth.fields if f.path.startswith("totals.")]
        assert set(totals) == {truth.page_count}
    for scenario in generate_dataset(42, 200):
        assert isinstance(scenario.invoice.data, Invoice)
        assert render_invoice_pdf(scenario.invoice.data)[1].page_count == 1


def test_accents_and_untrusted_text(invoices: list[Invoice]) -> None:
    """AC8: accents survive; a long value shrinks instead of being cut; null fields are absent."""
    base = invoices[0]
    name = base.supplier.name.model_copy(update={"value": "Cafés du Souss SARL"})
    description = base.line_items[0].description.model_copy(
        update={"value": "Crème brûlée à l'œuf " + "x" * 12}
    )
    line = base.line_items[0].model_copy(update={"description": description})
    invoice = base.model_copy(
        update={
            "supplier": base.supplier.model_copy(update={"name": name}),
            "line_items": [line, *base.line_items[1:]],
            "notes": base.notes,
        }
    )
    for layout in LAYOUTS:
        pdf, truth = render_invoice_pdf(invoice, layout=layout)
        text = pymupdf.open(stream=pdf, filetype="pdf")[0].get_text()
        assert "Cafés du Souss SARL" in text and "Crème brûlée à l'œuf" in text
        _check_geometry(pdf, truth)
    assert not any(f.path == "notes" for f in truth.fields)
    assert "N/A" not in text
    too_long = description.model_copy(update={"value": "W" * 200})
    broken = base.model_copy(
        update={"line_items": [line.model_copy(update={"description": too_long})]}
    )
    with pytest.raises(ValueError, match="trop large"):
        render_invoice_pdf(broken, layout="classique")


def test_compact_line_numbers_are_recorded(invoices: list[Invoice]) -> None:
    """A displayed line number is listed with its path; layouts without the column list none."""
    invoice = invoices[0]
    for layout in LAYOUTS:
        pdf, truth = render_invoice_pdf(invoice, layout=layout)
        numbers = {f.path: f.text for f in truth.fields if f.path.endswith(".line_number")}
        if layout == "compact":
            expected = {
                f"line_items[{i}].line_number": str(line.line_number)
                for i, line in enumerate(invoice.line_items)
            }
            assert numbers == expected
        else:
            assert numbers == {}
        _check_geometry(pdf, truth)


def test_modern_long_supplier_name_does_not_hit_title(invoices: list[Invoice]) -> None:
    """The supplier name shrinks to the band width and never overlaps the title."""
    base = invoices[0]
    name = base.supplier.name.model_copy(update={"value": "W" * 35})
    invoice = base.model_copy(update={"supplier": base.supplier.model_copy(update={"name": name})})
    pdf, truth = render_invoice_pdf(invoice, layout="moderne")
    _check_geometry(pdf, truth)
    box = next(f.bbox for f in truth.fields if f.path == "supplier.name")
    page = pymupdf.open(stream=pdf, filetype="pdf")[0]
    title = next(w for w in page.get_text("words") if w[4] == "FACTURE")
    assert float(box[2]) < title[0]


def test_optional_fields_are_drawn(invoices: list[Invoice]) -> None:
    """Notes, global discount and line discount amounts are drawn and listed when present."""
    base = invoices[0]
    template = base.totals.subtotal
    notes = base.invoice_number.model_copy(update={"value": "Livraison partielle"})
    line = base.line_items[0].model_copy(
        update={
            "discount_rate": template.model_copy(update={"value": Decimal("5.00")}),
            "discount_amount": template.model_copy(update={"value": Decimal("7.25")}),
        }
    )
    invoice = base.model_copy(
        update={
            "notes": notes,
            "totals": base.totals.model_copy(
                update={"global_discount": template.model_copy(update={"value": Decimal("3.10")})}
            ),
            "line_items": [line, *base.line_items[1:]],
        }
    )
    for layout in LAYOUTS:
        pdf, truth = render_invoice_pdf(invoice, layout=layout)
        paths = {f.path for f in truth.fields}
        assert {"notes", "totals.global_discount", "line_items[0].discount_amount"} <= paths
        _check_geometry(pdf, truth)


def test_source_rules() -> None:
    """AC10: no float(, global random, uuid4 or wall clock in the sub-package."""
    package = Path(datagen.__file__).parent / "invoice_pdf"
    files = list(package.glob("*.py"))
    assert len(files) >= 4
    for path in files:
        source = path.read_text(encoding="utf-8")
        assert not re.search(r"\bfloat\(", source), path.name
        assert "uuid4" not in source and "datetime.now" not in source, path.name
        assert not re.search(r"\brandom\.(?!Random\b)\w+", source), path.name
