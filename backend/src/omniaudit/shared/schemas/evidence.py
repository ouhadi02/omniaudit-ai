"""Evidence: where in a source document a value comes from."""

from typing import Annotated, Literal, Self

from pydantic import UUID4, Field, model_validator

from omniaudit.shared.schemas.types import SchemaModel

_Coordinate = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class Evidence(SchemaModel):
    """Anchor of an extracted value in its source document."""

    document_id: UUID4
    page: Annotated[int, Field(ge=1)] | None = None
    bbox: tuple[_Coordinate, _Coordinate, _Coordinate, _Coordinate] | None = None
    source: Literal["native_text", "ocr", "structured_import"]
    locator: str | None = None

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        """Apply the rules tied to the evidence source and to the bbox geometry."""
        if self.bbox is not None:
            x0, y0, x1, y1 = self.bbox
            if x0 > x1 or y0 > y1:
                raise ValueError("bbox invalide : il faut x0 <= x1 et y0 <= y1")
        if self.source == "structured_import":
            if self.page is not None or self.bbox is not None:
                raise ValueError("un import structuré n'a ni page ni bbox")
            if not self.locator:
                raise ValueError("un import structuré exige un locator non vide")
        elif self.page is None:
            raise ValueError("la page est obligatoire pour native_text et ocr")
        return self
