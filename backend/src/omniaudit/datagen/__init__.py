"""Synthetic audit scenarios: ground truth, catalogue, deterministic generator and writer."""

from omniaudit.datagen.cli import main
from omniaudit.datagen.generator import compute_statistics, generate_dataset, generate_scenario
from omniaudit.datagen.invoice_pdf import (
    LAYOUTS,
    InvoicePdfTruth,
    LayoutName,
    RenderedField,
    render_invoice_pdf,
    select_layout,
)
from omniaudit.datagen.models import (
    ANOMALY_TYPES,
    GENERATOR_VERSION,
    AnomalyLabel,
    AnomalyType,
    ContractPrice,
    ContractTerms,
    DatasetStatistics,
    Scenario,
)
from omniaudit.datagen.writer import write_dataset

__all__ = [
    "ANOMALY_TYPES",
    "GENERATOR_VERSION",
    "LAYOUTS",
    "AnomalyLabel",
    "AnomalyType",
    "ContractPrice",
    "ContractTerms",
    "DatasetStatistics",
    "InvoicePdfTruth",
    "LayoutName",
    "RenderedField",
    "Scenario",
    "compute_statistics",
    "generate_dataset",
    "generate_scenario",
    "main",
    "render_invoice_pdf",
    "select_layout",
    "write_dataset",
]
