"""Common ground-truth format for real public documents, shared by every dataset adapter.

One :class:`RealDocumentTruth` describes one page: identity and split, image reference and size,
OCR words with pixel boxes, key fields keyed by their path in the shared ``Invoice`` schema and
line items. Amounts and dates are text (normalised form), never binary floats.
"""

import datetime as dt
import re
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import ConfigDict, Field, field_validator, model_validator

from omniaudit.documents.validation.currencies import ISO_4217_CODES
from omniaudit.shared.schemas import SchemaModel

FORMAT_VERSION = "1.0"
"""Version of this ground-truth format, written in every document and manifest."""

FieldStatus = Literal["ok", "missing", "invalid", "not_annotated"]
FieldKind = Literal["text", "date", "decimal", "currency"]
SplitName = Literal["train", "validation", "test", "dev"]

KEY_FIELD_PATHS: tuple[str, ...] = (
    "invoice_number",
    "invoice_date",
    "due_date",
    "supplier.name",
    "supplier.address",
    "supplier.tax_id",
    "buyer.name",
    "currency",
    "totals.subtotal",
    "totals.tax_total",
    "totals.total_excl_tax",
    "totals.total_incl_tax",
)
"""Key fields carried by every real-document ground truth, as paths in the shared ``Invoice``."""

FIELD_KINDS: dict[str, FieldKind] = {
    "invoice_number": "text",
    "invoice_date": "date",
    "due_date": "date",
    "supplier.name": "text",
    "supplier.address": "text",
    "supplier.tax_id": "text",
    "buyer.name": "text",
    "currency": "currency",
    "totals.subtotal": "decimal",
    "totals.tax_total": "decimal",
    "totals.total_excl_tax": "decimal",
    "totals.total_incl_tax": "decimal",
}
"""Value kind of each key field (drives normalisation and value checks)."""

NOT_ANNOTATED_LABEL = "non annoté"
"""Value of a field mapping entry for a field the dataset never annotates."""

_DECIMAL_TEXT = re.compile(r"\d+(\.\d+)?")
_CURRENCY_TEXT = re.compile(r"[A-Z]{3}")
_DOC_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\-]*")
_SLUG = re.compile(r"[a-z0-9_]+")
_LANGUAGE = re.compile(r"[a-z]{2}")


class _TruthModel(SchemaModel):
    """Frozen shared model: exact JSON numbers, unknown keys refused, no mutation."""

    model_config = ConfigDict(frozen=True)


class WordBox(_TruthModel):
    """An OCR word with its axis-aligned box ``[x0, y0, x1, y1]`` in pixels (origin top-left)."""

    text: str
    bbox: tuple[int, int, int, int]

    @field_validator("text")
    @classmethod
    def _check_text(cls, value: str) -> str:
        """The word must not be blank."""
        if not value.strip():
            raise ValueError("le texte du mot ne doit pas être vide")
        return value

    @model_validator(mode="after")
    def _check_bbox(self) -> Self:
        """The box must be inside the positive quadrant and non-degenerate."""
        x0, y0, x1, y1 = self.bbox
        if not (0 <= x0 < x1 and 0 <= y0 < y1):
            raise ValueError(f"boîte invalide {list(self.bbox)} : 0 <= x0 < x1 et 0 <= y0 < y1")
        return self


class FieldTruth(_TruthModel):
    """The ground truth of one field: normalised value, raw annotation and explicit status."""

    value: str | None = None
    raw_text: str | None = None
    status: FieldStatus
    warning: str | None = None

    @model_validator(mode="after")
    def _check_status(self) -> Self:
        """Enforce the value / raw text / warning rules of each status."""
        if self.status == "ok" and self.value is None:
            raise ValueError("un champ 'ok' doit avoir une valeur")
        if self.status in ("missing", "not_annotated") and (
            self.value is not None or self.raw_text is not None
        ):
            raise ValueError(f"un champ '{self.status}' n'a ni valeur ni texte brut")
        if self.status == "invalid" and (
            self.value is not None or self.raw_text is None or self.warning is None
        ):
            raise ValueError("un champ 'invalid' a un texte brut et un avertissement, sans valeur")
        return self


class LineItemTruth(_TruthModel):
    """One annotated line item (empty for datasets that do not annotate lines)."""

    line_number: Annotated[int, Field(ge=1)]
    description: FieldTruth
    quantity: FieldTruth
    unit_price: FieldTruth
    line_total: FieldTruth


_LINE_KINDS: dict[str, FieldKind] = {
    "description": "text",
    "quantity": "decimal",
    "unit_price": "decimal",
    "line_total": "decimal",
}


def _check_value_kind(path: str, kind: FieldKind, value: str) -> None:
    """Raise ``ValueError`` if a normalised value does not follow the format of its kind."""
    if kind == "date":
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError(f"{path} : date ISO AAAA-MM-JJ attendue, reçu {value!r}")
        try:
            dt.date.fromisoformat(value)
        except ValueError as error:
            raise ValueError(f"{path} : date inexistante {value!r}") from error
    elif kind == "decimal":
        if not _DECIMAL_TEXT.fullmatch(value):
            raise ValueError(f"{path} : chaîne décimale attendue, reçu {value!r}")
        Decimal(value)
    elif kind == "currency" and (
        not _CURRENCY_TEXT.fullmatch(value) or value not in ISO_4217_CODES
    ):
        raise ValueError(f"{path} : code ISO 4217 en majuscules attendu, reçu {value!r}")


class RealDocumentTruth(_TruthModel):
    """Ground truth of one page of a real public document."""

    format_version: Literal["1.0"] = "1.0"
    dataset: str
    dataset_version: str
    doc_id: str
    split: SplitName
    split_origin: Literal["official", "seeded"]
    language: str
    image: str
    image_width: Annotated[int, Field(gt=0)]
    image_height: Annotated[int, Field(gt=0)]
    words: list[WordBox]
    fields: dict[str, FieldTruth]
    line_items: list[LineItemTruth]
    warnings: list[str]

    @field_validator("dataset")
    @classmethod
    def _check_dataset(cls, value: str) -> str:
        """The dataset name is a registry slug."""
        if not _SLUG.fullmatch(value):
            raise ValueError("le nom du jeu doit respecter [a-z0-9_]+")
        return value

    @field_validator("doc_id")
    @classmethod
    def _check_doc_id(cls, value: str) -> str:
        """The identifier is used as a file name: no separator, no leading dot."""
        if not _DOC_ID.fullmatch(value):
            raise ValueError("doc_id invalide : lettres, chiffres, '_', '.' et '-' uniquement")
        return value

    @field_validator("language")
    @classmethod
    def _check_language(cls, value: str) -> str:
        """Two-letter lowercase ISO 639-1 code."""
        if not _LANGUAGE.fullmatch(value):
            raise ValueError("code de langue ISO 639-1 attendu (par exemple 'en')")
        return value

    @field_validator("image")
    @classmethod
    def _check_image(cls, value: str) -> str:
        """Relative POSIX path, without ``..``, backslash or drive."""
        parts = value.split("/")
        if (
            not value
            or "\\" in value
            or value.startswith("/")
            or ":" in value
            or any(part in ("", ".", "..") for part in parts)
        ):
            raise ValueError("chemin d'image relatif attendu, séparateurs '/', sans '..'")
        return value

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        """Field keys, value formats, word boxes inside the image, unique line numbers."""
        if set(self.fields) != set(KEY_FIELD_PATHS):
            raise ValueError("les clés de 'fields' doivent être exactement KEY_FIELD_PATHS")
        for path, truth in self.fields.items():
            if truth.value is not None:
                _check_value_kind(path, FIELD_KINDS[path], truth.value)
        for word in self.words:
            if word.bbox[2] > self.image_width or word.bbox[3] > self.image_height:
                raise ValueError(
                    f"mot {word.text!r} hors de l'image {self.image_width}x{self.image_height}"
                )
        for line in self.line_items:
            for name, kind in _LINE_KINDS.items():
                truth = getattr(line, name)
                if truth.value is not None:
                    _check_value_kind(f"line_items[{line.line_number}].{name}", kind, truth.value)
        numbers = [line.line_number for line in self.line_items]
        if len(numbers) != len(set(numbers)):
            raise ValueError("line_number en double dans line_items")
        return self


class ConversionManifest(_TruthModel):
    """What one conversion run produced: versions, split recipe, field mapping, counts."""

    format_version: Literal["1.0"] = "1.0"
    dataset: str
    dataset_version: str
    registry_version: str
    adapter_version: str
    split_seed: int | None
    split_ratio_test: str | None
    splits: dict[str, list[str]]
    field_mapping: dict[str, str]
    incomplete_documents: list[str] = Field(default_factory=list)
    document_count: Annotated[int, Field(ge=0)]
    warning_count: Annotated[int, Field(ge=0)]
