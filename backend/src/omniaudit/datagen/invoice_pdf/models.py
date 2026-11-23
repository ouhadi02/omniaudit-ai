"""Models of the invoice PDF ground truth: layout names, rendered fields, sidecar."""

from typing import Annotated, Literal, Self, get_args

from pydantic import Field, model_validator

from omniaudit.datagen.models import GroundTruthModel
from omniaudit.shared.schemas import DecimalValue

LayoutName = Literal["classique", "moderne", "compact"]
"""Name of an invoice layout."""

LAYOUTS: tuple[LayoutName, ...] = get_args(LayoutName)
"""The three layouts, in selection order."""


class RenderedField(GroundTruthModel):
    """One value drawn on the PDF: its path, page, box (PDF points, origin top-left) and text."""

    path: Annotated[str, Field(min_length=1)]
    page: Annotated[int, Field(ge=1)]
    bbox: tuple[DecimalValue, DecimalValue, DecimalValue, DecimalValue]
    text: Annotated[str, Field(min_length=1)]

    @model_validator(mode="after")
    def _check_bbox(self) -> Self:
        """The box must be non-empty: ``x0 < x1`` and ``y0 < y1``."""
        x0, y0, x1, y1 = self.bbox
        if not (x0 < x1 and y0 < y1):
            raise ValueError("bbox doit vérifier x0 < x1 et y0 < y1")
        return self


class InvoicePdfTruth(GroundTruthModel):
    """Ground truth of a rendered invoice PDF: geometry and every drawn field."""

    layout: LayoutName
    page_width: DecimalValue
    page_height: DecimalValue
    page_count: Annotated[int, Field(ge=1)]
    pdf_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    fields: list[RenderedField]

    @model_validator(mode="after")
    def _check_fields(self) -> Self:
        """Paths are unique, pages are in range and boxes lie inside the page."""
        paths = [field.path for field in self.fields]
        if len(paths) != len(set(paths)):
            raise ValueError("chemin en double dans fields")
        for field in self.fields:
            if field.page > self.page_count:
                raise ValueError(f"page {field.page} au-delà de page_count pour {field.path}")
            x0, y0, x1, y1 = field.bbox
            if x0 < 0 or y0 < 0 or x1 > self.page_width or y1 > self.page_height:
                raise ValueError(f"bbox hors de la page pour {field.path}")
        return self
