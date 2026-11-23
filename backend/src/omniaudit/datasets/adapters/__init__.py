"""Dataset adapters: convert a local public dataset to the common ground-truth format."""

from omniaudit.datasets.adapters.cord import (
    CORD_FIELD_MAPPING,
    CORD_LINE_MAPPING,
    convert_cord,
    read_cord_image,
)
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

ADAPTERS = {"sroie": convert_sroie, "cord_v2": convert_cord}
"""Adapters by registry name (FUNSD, DocILE and CUAD are added by later tasks)."""

__all__ = [
    "ADAPTERS",
    "CORD_FIELD_MAPPING",
    "CORD_LINE_MAPPING",
    "SROIE_FIELD_MAPPING",
    "SROIE_SPLIT_SEED",
    "AdapterError",
    "OutputError",
    "compute_stats",
    "convert_cord",
    "convert_sroie",
    "format_stats",
    "read_cord_image",
    "read_converted",
    "write_converted",
]
