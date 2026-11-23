"""Synthetic audit scenarios: ground truth, catalogue, deterministic generator and writer."""

from omniaudit.datagen.cli import main
from omniaudit.datagen.generator import compute_statistics, generate_dataset, generate_scenario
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
    "AnomalyLabel",
    "AnomalyType",
    "ContractPrice",
    "ContractTerms",
    "DatasetStatistics",
    "Scenario",
    "compute_statistics",
    "generate_dataset",
    "generate_scenario",
    "main",
    "write_dataset",
]
