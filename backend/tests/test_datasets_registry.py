"""Tests of the dataset registry: packaged file and model validation (no network)."""

import copy
import re
from typing import Any

import pytest
from pydantic import ValidationError

from omniaudit.datasets import (
    DatasetEntry,
    DatasetFile,
    Registry,
    UnknownDatasetError,
    get_dataset,
    load_registry,
)

EXPECTED_NAMES = {"sroie", "cord_v2", "funsd", "rvl_cdip_invoice", "cuad", "docile"}
SHA = "a" * 64


def file_data(**overrides: Any) -> dict[str, Any]:
    """A valid file description, with optional overrides."""
    data: dict[str, Any] = {
        "url": "https://zenodo.org/records/42/files/data.zip",
        "filename": "data.zip",
        "sha256": SHA,
        "size_bytes": 10,
        "extract": "none",
    }
    data.update(overrides)
    return data


def entry_data(**overrides: Any) -> dict[str, Any]:
    """A valid open dataset description, with optional overrides."""
    data: dict[str, Any] = {
        "name": "demo",
        "title": "Démo",
        "version": "1.0",
        "homepage": "https://example.org/",
        "licence": "CC BY 4.0",
        "allowed_use": "Usage libre.",
        "citation": "Auteur, Titre, 2020.",
        "modules": ["M1"],
        "usage": "E1 : essai.",
        "languages": ["en"],
        "access": "open",
        "files": [file_data()],
    }
    data.update(overrides)
    return data


def test_packaged_registry_has_the_six_datasets() -> None:
    registry = load_registry()
    assert set(registry.names) == EXPECTED_NAMES
    assert len(registry.names) == 6
    assert registry.registry_version == "1.0.0"


def test_packaged_urls_are_https_and_pinned() -> None:
    for entry in load_registry().datasets:
        for item in entry.files:
            assert item.url.startswith("https://")
            lowered = item.url.lower()
            assert "/main/" not in lowered
            assert "/master/" not in lowered
            assert "latest" not in lowered


def test_packaged_checksums_present_except_for_token_datasets() -> None:
    for entry in load_registry().datasets:
        for item in entry.files:
            if entry.access == "token":
                assert item.sha256 is None
                assert item.has_token_placeholder
            else:
                assert item.sha256 is not None and re.fullmatch(r"[0-9a-f]{64}", item.sha256)
                assert item.size_bytes is not None and item.size_bytes > 0
    assert get_dataset("docile").access == "token"


def test_packaged_registry_json_format() -> None:
    from importlib import resources

    text = resources.files("omniaudit.datasets").joinpath("registry.json").read_text("utf-8")
    assert text.endswith("}\n")
    assert '\n  "registry_version"' in text


def test_get_dataset_unknown_lists_known_names() -> None:
    with pytest.raises(UnknownDatasetError) as error:
        get_dataset("nope")
    message = str(error.value)
    assert "nope" in message
    for name in EXPECTED_NAMES:
        assert name in message


def test_valid_entry_is_accepted_and_frozen() -> None:
    entry = DatasetEntry.model_validate(entry_data())
    assert entry.total_size_bytes == 10
    with pytest.raises(ValidationError):
        entry.name = "other"  # type: ignore[misc]


def test_duplicate_names_rejected() -> None:
    data = {"registry_version": "1.0.0", "datasets": [entry_data(), entry_data()]}
    with pytest.raises(ValidationError, match="double"):
        Registry.model_validate(data)


@pytest.mark.parametrize("name", ["Demo", "de-mo", "de mo", "", "démo"])
def test_bad_slug_rejected(name: str) -> None:
    with pytest.raises(ValidationError):
        DatasetEntry.model_validate(entry_data(name=name))


@pytest.mark.parametrize("sha", ["A" * 64, "a" * 63, "g" * 64, ""])
def test_bad_sha256_rejected(sha: str) -> None:
    with pytest.raises(ValidationError):
        DatasetFile.model_validate(file_data(sha256=sha))


@pytest.mark.parametrize("filename", ["../x.zip", "a/b.zip", "a\\b.zip", "..", ""])
def test_bad_filename_rejected(filename: str) -> None:
    with pytest.raises(ValidationError):
        DatasetFile.model_validate(file_data(filename=filename))


@pytest.mark.parametrize(
    "url",
    [
        "http://example.org/v1/data.zip",
        "https://example.org/main/data.zip",
        "https://example.org/master/data.zip",
        "https://example.org/latest/data.zip",
    ],
)
def test_unpinned_or_insecure_url_rejected(url: str) -> None:
    with pytest.raises(ValidationError):
        DatasetFile.model_validate(file_data(url=url))


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org/unpinned.zip",
        "https://example.org/releases/v1/data.zip",
        "https://github.com/owner/repo/archive/v1.zip",
        "https://codeload.github.com/owner/repo/zip/abc123",
        "https://huggingface.co/datasets/owner/name/resolve/refs%2Fpr%2F1/data.parquet",
        "https://huggingface.co/datasets/owner/name/resolve/abc123/data.parquet",
        "https://zenodo.org/records/abc/files/data.zip",
        "https://guillaumejaume.github.io/FUNSD/other.zip",
    ],
)
def test_url_without_immutable_revision_rejected(url: str) -> None:
    with pytest.raises(ValidationError, match="épinglée"):
        DatasetFile.model_validate(file_data(url=url))


@pytest.mark.parametrize(
    "url",
    [
        "https://codeload.github.com/owner/repo/zip/" + "a" * 40,
        "https://github.com/owner/repo/archive/" + "b" * 40 + ".zip",
        "https://github.com/owner/repo/releases/download/v1.2/data.zip",
        "https://huggingface.co/datasets/owner/name/resolve/" + "c" * 40 + "/data/x.parquet",
        "https://zenodo.org/records/4595826/files/CUAD_v1.zip?download=1",
        "https://guillaumejaume.github.io/FUNSD/dataset.zip",
    ],
)
def test_immutable_url_forms_accepted(url: str) -> None:
    assert DatasetFile.model_validate(file_data(url=url)).url == url


def test_non_positive_size_rejected() -> None:
    with pytest.raises(ValidationError):
        DatasetFile.model_validate(file_data(size_bytes=0))


@pytest.mark.parametrize("field", ["sha256", "size_bytes"])
def test_null_checksum_or_size_rejected_on_open_entry(field: str) -> None:
    data = entry_data(files=[file_data(**{field: None})])
    with pytest.raises(ValidationError, match="obligatoires"):
        DatasetEntry.model_validate(data)


def test_token_placeholder_rejected_on_non_token_entry() -> None:
    files = [file_data(url="https://example.org/{token}/data.zip")]
    with pytest.raises(ValidationError, match="token"):
        DatasetEntry.model_validate(entry_data(files=files))


def test_token_entry_allows_null_checksum_and_requires_placeholder() -> None:
    files = [file_data(url="https://example.org/{token}/data.zip", sha256=None, size_bytes=None)]
    entry = DatasetEntry.model_validate(entry_data(access="token", files=files))
    assert entry.total_size_bytes is None
    with pytest.raises(ValidationError, match="token"):
        DatasetEntry.model_validate(entry_data(access="token"))


def test_duplicate_filenames_and_empty_open_entry_rejected() -> None:
    with pytest.raises(ValidationError, match="double"):
        DatasetEntry.model_validate(entry_data(files=[file_data(), file_data()]))
    with pytest.raises(ValidationError, match="manual"):
        DatasetEntry.model_validate(entry_data(files=[]))
    assert DatasetEntry.model_validate(entry_data(access="manual", files=[])).files == ()


def test_extra_fields_and_bad_enums_rejected() -> None:
    with pytest.raises(ValidationError):
        DatasetEntry.model_validate(entry_data(unknown="x"))
    with pytest.raises(ValidationError):
        DatasetEntry.model_validate(entry_data(access="ftp"))
    with pytest.raises(ValidationError):
        DatasetEntry.model_validate(entry_data(modules=["M3"]))
    with pytest.raises(ValidationError):
        DatasetEntry.model_validate(entry_data(languages=["english"]))
    bad = copy.deepcopy(file_data())
    bad["extract"] = "rar"
    with pytest.raises(ValidationError):
        DatasetFile.model_validate(bad)
