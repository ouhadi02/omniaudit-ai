"""Tests of the ground-truth models of the scenario generator."""

import datetime as dt
from decimal import Decimal

import pytest
from pydantic import ValidationError

import omniaudit.datagen as datagen
from omniaudit.datagen import (
    ANOMALY_TYPES,
    GENERATOR_VERSION,
    AnomalyLabel,
    ContractPrice,
    ContractTerms,
    Scenario,
    generate_scenario,
)


def test_public_names() -> None:
    """AC1: the public names are exported."""
    for name in (
        "GENERATOR_VERSION",
        "AnomalyType",
        "ANOMALY_TYPES",
        "AnomalyLabel",
        "ContractPrice",
        "ContractTerms",
        "Scenario",
        "generate_scenario",
        "generate_dataset",
        "write_dataset",
        "main",
    ):
        assert hasattr(datagen, name)
        assert name in datagen.__all__
    assert GENERATOR_VERSION == "datagen-0.3.0"
    assert "DatasetStatistics" in datagen.__all__ and "compute_statistics" in datagen.__all__


def test_anomaly_types_order() -> None:
    """AC6: eight types, in the specification order."""
    assert ANOMALY_TYPES == (
        "price_increase",
        "excess_quantity",
        "partial_receipt",
        "contract_discount",
        "wrong_vat",
        "unknown_line",
        "duplicate",
        "currency_mismatch",
    )


def test_anomaly_label_round_trip() -> None:
    """AC6: a label survives a JSON round trip."""
    label = AnomalyLabel(
        type="price_increase",
        document="invoice",
        line_number=2,
        field="line_items[1].unit_price",
        expected=Decimal("12.50"),
        actual=Decimal("13.75"),
        description="Prix unitaire supérieur au contrat",
    )
    assert AnomalyLabel.model_validate_json(label.model_dump_json()) == label
    text_label = label.model_copy(update={"expected": "EUR", "actual": "MAD"})
    assert AnomalyLabel.model_validate_json(text_label.model_dump_json()) == text_label


def test_anomaly_label_keeps_numeric_looking_text() -> None:
    """Text such as an identifier keeps its leading zeros; a Decimal stays a Decimal."""
    label = AnomalyLabel(
        type="unknown_line",
        document="invoice",
        expected="00123",
        actual=Decimal("123"),
        description="Identifiant",
    )
    assert label.expected == "00123"
    assert isinstance(label.actual, Decimal)
    payload = label.model_dump_json()
    assert '"expected":"00123"' in payload
    assert '"actual":"123"' in payload
    restored = AnomalyLabel.model_validate_json(payload)
    assert restored == label
    assert restored.expected == "00123"
    assert isinstance(restored.actual, Decimal)
    priced = label.model_copy(update={"expected": Decimal("12.50")})
    assert '"expected":"12.50"' in priced.model_dump_json()
    for text in ("1E+3", "007.5", "EUR"):
        kept = AnomalyLabel(type="duplicate", document="invoice", expected=text, description="x")
        assert kept.expected == text
        assert AnomalyLabel.model_validate_json(kept.model_dump_json()).expected == text
    with pytest.raises(ValidationError):
        AnomalyLabel(type="duplicate", document="invoice", expected=1.5, description="x")  # type: ignore[arg-type]


def test_anomaly_label_rejects_unknown_type_and_bad_line() -> None:
    """A label needs a known type and a line number of at least 1."""
    with pytest.raises(ValidationError):
        AnomalyLabel(type="other", document="invoice", description="x")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        AnomalyLabel(type="duplicate", document="invoice", line_number=0, description="x")


def test_scenario_rejects_inconsistent_clean_flag() -> None:
    """AC6: ``is_clean=True`` with anomalies is refused, and so is the opposite."""
    scenario = generate_scenario(42, 1)
    label = AnomalyLabel(type="wrong_vat", document="invoice", description="TVA")
    data = scenario.model_dump()
    data["anomalies"] = [label.model_dump()]
    with pytest.raises(ValidationError):
        Scenario.model_validate(data)
    data["is_clean"] = False
    assert Scenario.model_validate(data).anomalies == [label]
    data["anomalies"] = []
    with pytest.raises(ValidationError):
        Scenario.model_validate(data)


def test_scenario_rejects_foreign_case_id() -> None:
    """AC6: every document must belong to the case of the scenario."""
    first, second = generate_scenario(42, 1), generate_scenario(42, 2)
    data = first.model_dump()
    data["invoice"] = second.invoice.model_dump()
    with pytest.raises(ValidationError):
        Scenario.model_validate(data)


def test_scenario_rejects_wrong_document_type() -> None:
    """A document must sit in the slot of its type."""
    scenario = generate_scenario(42, 1)
    data = scenario.model_dump()
    data["invoice"] = scenario.purchase_order.model_dump()
    with pytest.raises(ValidationError):
        Scenario.model_validate(data)


def test_scenario_is_frozen() -> None:
    """Ground-truth models are immutable."""
    scenario = generate_scenario(42, 1)
    with pytest.raises(ValidationError):
        scenario.is_clean = False  # type: ignore[misc]


def _terms(**changes: object) -> dict[str, object]:
    """Valid contract terms as a dict, with overrides."""
    price = ContractPrice(
        item_reference="BUR-0001", description="Papier", unit="BOX", unit_price=Decimal("1.00")
    )
    values: dict[str, object] = {
        "contract_reference": "CTR-2026-001",
        "supplier_name": "Fournisseur SARL",
        "buyer_name": "Acheteur SA",
        "start_date": dt.date(2026, 1, 1),
        "end_date": dt.date(2027, 1, 1),
        "currency": "MAD",
        "prices": [price],
        "volume_discount_threshold": Decimal("50"),
        "volume_discount_rate": Decimal("5.00"),
        "max_price_revision_rate": Decimal("3.00"),
        "shipping_free_threshold": Decimal("1000.00"),
        "shipping_fee": Decimal("90.00"),
        "shipping_tax_rate": Decimal("20.00"),
        "payment_days": 60,
        "late_penalty_rate": Decimal("1.00"),
    }
    values.update(changes)
    return values


def test_contract_terms_validation() -> None:
    """Contract terms reject incoherent periods, prices and rates."""
    assert ContractTerms(**_terms()).payment_days == 60  # type: ignore[arg-type]
    price = ContractPrice(
        item_reference="BUR-0001", description="Papier", unit="BOX", unit_price=Decimal("1.00")
    )
    bad_values: list[dict[str, object]] = [
        {"end_date": dt.date(2026, 1, 1)},
        {"prices": []},
        {"prices": [price, price]},
        {"volume_discount_threshold": Decimal("0")},
        {"volume_discount_rate": Decimal("101")},
        {"payment_days": 0},
    ]
    for bad in bad_values:
        with pytest.raises(ValidationError):
            ContractTerms(**_terms(**bad))  # type: ignore[arg-type]
