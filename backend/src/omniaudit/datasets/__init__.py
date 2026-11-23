"""Registry and downloader of the public evaluation datasets (ADR-0005)."""

from omniaudit.datasets.download import (
    ChecksumMismatchError,
    DownloadError,
    TokenMissingError,
    UnsafeArchiveError,
    fetch_dataset,
    verify_dataset,
)
from omniaudit.datasets.registry import (
    DatasetEntry,
    DatasetError,
    DatasetFile,
    Registry,
    UnknownDatasetError,
    get_dataset,
    load_registry,
)

__all__ = [
    "ChecksumMismatchError",
    "DatasetEntry",
    "DatasetError",
    "DatasetFile",
    "DownloadError",
    "Registry",
    "TokenMissingError",
    "UnknownDatasetError",
    "UnsafeArchiveError",
    "fetch_dataset",
    "get_dataset",
    "load_registry",
    "verify_dataset",
]
