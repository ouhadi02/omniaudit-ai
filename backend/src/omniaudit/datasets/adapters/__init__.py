"""Dataset adapters: convert a local public dataset to the common ground-truth format."""

from omniaudit.datasets.adapters.output import (
    OutputError,
    compute_stats,
    format_stats,
    read_converted,
    write_converted,
)
from omniaudit.datasets.adapters.sroie import (
    SROIE_FIELD_MAPPING,
    SROIE_SPLIT_SEED,
    AdapterError,
    convert_sroie,
)

ADAPTERS = {"sroie": convert_sroie}
"""Adapters by registry name (CORD v2, FUNSD, DocILE and CUAD are added by later tasks)."""

__all__ = [
    "ADAPTERS",
    "SROIE_FIELD_MAPPING",
    "SROIE_SPLIT_SEED",
    "AdapterError",
    "OutputError",
    "compute_stats",
    "convert_sroie",
    "format_stats",
    "read_converted",
    "write_converted",
]
