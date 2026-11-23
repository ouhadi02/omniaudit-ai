"""Ground-truth models of the synthetic scenarios: contract terms, anomaly labels, scenario."""

import datetime as dt
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal, Self, get_args
from uuid import UUID

from pydantic import ConfigDict, Field, PlainSerializer, PlainValidator, model_validator

from omniaudit.shared.schemas import DecimalValue, ExtractedDocument, SchemaModel

GENERATOR_VERSION = "datagen-0.2.0"
"""Version written in manifests and as ``pipeline_version`` of generated documents."""

AnomalyType = Literal[
    "price_increase",
    "excess_quantity",
    "partial_receipt",
    "contract_discount",
    "wrong_vat",
    "unknown_line",
    "duplicate",
    "currency_mismatch",
]
"""The eight anomaly types of the evaluation dataset."""

ANOMALY_TYPES: tuple[AnomalyType, ...] = get_args(AnomalyType)
"""The anomaly types, in specification order."""


def _parse_label_value(value: object) -> Decimal | str | None:
    """Read a label value. A text becomes a ``Decimal`` only if nothing is lost.

    ``"12.50"`` and ``"123"`` become decimals (their JSON form is unchanged), while ``"00123"``,
    ``"1E+3"`` or ``"EUR"`` stay text exactly as written. Floats and integers are refused.
    """
    if value is None or isinstance(value, Decimal):
        return value
    if isinstance(value, str):
        try:
            number = Decimal(value)
        except InvalidOperation:
            return value
        if number.is_finite() and format(number, "f") == value:
            return number
        return value
    raise ValueError("valeur attendue : texte ou nombre décimal (Decimal), pas de float")


def _serialize_label_value(value: Decimal | str | None) -> str | None:
    """Write a label value as a string: the exact text, or the decimal without exponent."""
    if isinstance(value, Decimal):
        return format(value, "f")
    return value


LabelValue = Annotated[
    Decimal | str | None,
    PlainValidator(_parse_label_value),
    PlainSerializer(_serialize_label_value, when_used="json"),
]
"""Value of a label, a string in JSON; text that is not a canonical decimal stays text."""


class GroundTruthModel(SchemaModel):
    """Base of the ground-truth models: immutable, unknown keys rejected."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class AnomalyLabel(GroundTruthModel):
    """Label of one injected anomaly: where the discrepancy is and what was expected."""

    type: AnomalyType
    document: Literal["invoice", "purchase_order", "goods_received_note"]
    line_number: Annotated[int, Field(ge=1)] | None = None
    field: str | None = None
    expected: LabelValue = None
    actual: LabelValue = None
    description: str


class ContractPrice(GroundTruthModel):
    """Agreed unit price of one article."""

    item_reference: Annotated[str, Field(min_length=1)]
    description: str
    unit: str
    unit_price: DecimalValue


class ContractTerms(GroundTruthModel):
    """Commercial terms of a supplier contract."""

    contract_reference: str
    supplier_name: str
    buyer_name: str
    start_date: dt.date
    end_date: dt.date
    currency: str
    prices: Annotated[list[ContractPrice], Field(min_length=1)]
    volume_discount_threshold: DecimalValue
    volume_discount_rate: DecimalValue
    max_price_revision_rate: DecimalValue
    shipping_free_threshold: DecimalValue
    shipping_fee: DecimalValue
    shipping_tax_rate: DecimalValue
    payment_days: Annotated[int, Field(gt=0)]
    late_penalty_rate: DecimalValue

    @model_validator(mode="after")
    def _check_terms(self) -> Self:
        """Check the validity period, the price list and the numeric ranges."""
        if self.end_date <= self.start_date:
            raise ValueError("end_date doit être postérieure à start_date")
        references = [price.item_reference for price in self.prices]
        if len(references) != len(set(references)):
            raise ValueError("référence d'article en double dans prices")
        if self.volume_discount_threshold <= 0:
            raise ValueError("volume_discount_threshold doit être > 0")
        for name in ("volume_discount_rate", "max_price_revision_rate", "late_penalty_rate"):
            if not Decimal(0) <= getattr(self, name) <= Decimal(100):
                raise ValueError(f"{name} doit être un pourcentage entre 0 et 100")
        return self


class Scenario(GroundTruthModel):
    """A complete audit case: documents, contract terms and the anomalies they contain."""

    scenario_id: Annotated[str, Field(pattern=r"^SC-\d{4,}$")]
    seed: int
    generator_version: str
    case_id: UUID
    language: Literal["fr"]
    is_clean: bool
    anomalies: list[AnomalyLabel]
    contract: ContractTerms
    purchase_order: ExtractedDocument
    goods_received_notes: Annotated[list[ExtractedDocument], Field(min_length=1, max_length=3)]
    invoice: ExtractedDocument
    prior_invoices: list[ExtractedDocument] = []

    @model_validator(mode="after")
    def _check_coherence(self) -> Self:
        """Check the clean flag, the document types, the case identifier and prior invoices."""
        if self.is_clean != (len(self.anomalies) == 0):
            raise ValueError("is_clean doit valoir True si et seulement si anomalies est vide")
        if not self.is_clean and len(self.anomalies) != 1:
            raise ValueError("un scénario non conforme porte exactement une anomalie")
        is_duplicate = bool(self.anomalies) and self.anomalies[0].type == "duplicate"
        if is_duplicate != bool(self.prior_invoices):
            raise ValueError("prior_invoices doit être non vide si et seulement si doublon")
        for prior in self.prior_invoices:
            if prior.document_type != "invoice":
                raise ValueError("une facture antérieure doit être de type invoice")
            if prior.case_id == self.case_id:
                raise ValueError("une facture antérieure appartient à un autre dossier")
            if prior.document_id == self.invoice.document_id:
                raise ValueError("une facture antérieure a son propre document_id")
        slots = [
            ("purchase_order", [self.purchase_order]),
            ("goods_received_note", self.goods_received_notes),
            ("invoice", [self.invoice]),
        ]
        for expected_type, documents in slots:
            for document in documents:
                if document.document_type != expected_type:
                    raise ValueError(f"type de document attendu : {expected_type}")
                if document.case_id != self.case_id:
                    raise ValueError("case_id d'un document différent de celui du scénario")
        return self


class DatasetStatistics(GroundTruthModel):
    """Counts of a dataset: clean and anomalous scenarios, and anomalies per type."""

    total: Annotated[int, Field(ge=0)]
    clean: Annotated[int, Field(ge=0)]
    anomalous: Annotated[int, Field(ge=0)]
    by_type: dict[AnomalyType, int]

    @model_validator(mode="after")
    def _check_counts(self) -> Self:
        """Check the totals and that every anomaly type is present, in specification order."""
        if self.clean + self.anomalous != self.total:
            raise ValueError("clean + anomalous doit être égal à total")
        if tuple(self.by_type) != ANOMALY_TYPES:
            raise ValueError(
                "by_type doit contenir les huit types, dans l'ordre de la spécification"
            )
        if sum(self.by_type.values()) != self.anomalous:
            raise ValueError("la somme de by_type doit être égale à anomalous")
        return self
