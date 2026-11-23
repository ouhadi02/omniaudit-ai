"""Versioned registry of the public evaluation datasets (ADR-0005)."""

import re
from importlib import resources
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

TOKEN_PLACEHOLDER = "{token}"
_SLUG = re.compile(r"^[a-z0-9_]+$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_MOVING_REFERENCES = ("main", "master", "latest", "head")

_COMMIT = "[0-9a-f]{40}"
# Immutable source forms: a full commit hash, a published release tag or a Zenodo record.
_IMMUTABLE_FORMS = (
    re.compile(rf"^https://codeload\.github\.com/[\w.-]+/[\w.-]+/(zip|tar\.gz)/{_COMMIT}$"),
    re.compile(rf"^https://github\.com/[\w.-]+/[\w.-]+/archive/{_COMMIT}\.(zip|tar\.gz)$"),
    re.compile(rf"^https://github\.com/[\w.-]+/[\w.-]+/raw/{_COMMIT}/[^?#]+$"),
    re.compile(r"^https://github\.com/[\w.-]+/[\w.-]+/releases/download/[\w.-]+/[\w.-]+$"),
    re.compile(rf"^https://huggingface\.co/datasets/[\w.-]+/[\w.-]+/resolve/{_COMMIT}/[^?#]+$"),
    re.compile(r"^https://zenodo\.org/records?/\d+/files/[^/?#]+(\?download=1)?$"),
)
# Official static files with no version or commit in their URL. The SHA-256 and the size
# of the registry are the only pin: any change upstream is detected as a checksum mismatch.
_STATIC_OFFICIAL_URLS = frozenset({"https://guillaumejaume.github.io/FUNSD/dataset.zip"})

Access = Literal["open", "token", "manual"]
Extract = Literal["none", "zip", "tar"]


class DatasetError(Exception):
    """Base class of every error raised by the datasets package."""


class UnknownDatasetError(DatasetError):
    """The requested dataset name is not in the registry."""

    def __init__(self, name: str, known: list[str]) -> None:
        self.name = name
        self.known = known
        super().__init__(f"Jeu de données inconnu : {name!r}. Jeux connus : {', '.join(known)}.")


class DatasetFile(BaseModel):
    """One downloadable file of a dataset, pinned to an immutable URL."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    url: str
    filename: str
    sha256: str | None
    size_bytes: int | None
    extract: Extract = "none"

    @field_validator("url")
    @classmethod
    def _check_url(cls, value: str) -> str:
        """Accept only https URLs that do not point to a moving reference."""
        if not value.startswith("https://"):
            raise ValueError("l'URL doit utiliser https")
        segments = value.split("?", 1)[0].lower().split("/")[3:]
        if any(segment in _MOVING_REFERENCES for segment in segments):
            raise ValueError("l'URL doit être épinglée (ni main, ni master, ni latest)")
        if (
            TOKEN_PLACEHOLDER not in value
            and value not in _STATIC_OFFICIAL_URLS
            and not any(form.match(value) for form in _IMMUTABLE_FORMS)
        ):
            raise ValueError(
                "l'URL doit être épinglée : commit de 40 caractères, version publiée "
                "ou enregistrement Zenodo"
            )
        return value

    @field_validator("filename")
    @classmethod
    def _check_filename(cls, value: str) -> str:
        """Accept only a bare file name."""
        if not value or "/" in value or "\\" in value or ".." in value:
            raise ValueError("le nom de fichier ne doit contenir ni séparateur ni '..'")
        return value

    @field_validator("sha256")
    @classmethod
    def _check_sha256(cls, value: str | None) -> str | None:
        """Accept a lowercase hexadecimal SHA-256 digest or ``None``."""
        if value is not None and not _SHA256.match(value):
            raise ValueError("empreinte SHA-256 attendue : 64 caractères hexadécimaux minuscules")
        return value

    @field_validator("size_bytes")
    @classmethod
    def _check_size(cls, value: int | None) -> int | None:
        """Accept a strictly positive size or ``None``."""
        if value is not None and value <= 0:
            raise ValueError("la taille doit être strictement positive")
        return value

    @property
    def has_token_placeholder(self) -> bool:
        """Whether the URL contains the ``{token}`` placeholder."""
        return TOKEN_PLACEHOLDER in self.url


class DatasetEntry(BaseModel):
    """Description of one public dataset: source, version, licence, files, allowed use."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    title: str
    version: str
    homepage: str
    licence: str
    allowed_use: str
    citation: str
    modules: tuple[Literal["M1", "M2"], ...]
    usage: str
    languages: tuple[str, ...]
    access: Access
    files: tuple[DatasetFile, ...]
    notes: str | None = None

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        """Accept only lowercase slugs."""
        if not _SLUG.match(value):
            raise ValueError("le nom doit respecter ^[a-z0-9_]+$")
        return value

    @field_validator("homepage")
    @classmethod
    def _check_homepage(cls, value: str) -> str:
        """Accept only https home pages."""
        if not value.startswith("https://"):
            raise ValueError("la page d'accueil doit utiliser https")
        return value

    @field_validator("languages")
    @classmethod
    def _check_languages(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        """Accept only two-letter lowercase language codes."""
        if not value or any(not re.fullmatch(r"[a-z]{2}", code) for code in value):
            raise ValueError("codes de langue ISO 639-1 attendus (par exemple 'en')")
        return value

    @model_validator(mode="after")
    def _check_files(self) -> Self:
        """Check checksum, size and token rules against the access mode."""
        names = [item.filename for item in self.files]
        if len(set(names)) != len(names):
            raise ValueError("noms de fichiers en double")
        if not self.files and self.access != "manual":
            raise ValueError("un jeu sans fichier doit avoir un accès 'manual'")
        for item in self.files:
            if self.access == "token":
                if not item.has_token_placeholder:
                    raise ValueError("un jeu à jeton doit utiliser {token} dans ses URL")
            else:
                if item.has_token_placeholder:
                    raise ValueError("{token} n'est autorisé que pour un accès 'token'")
                if item.sha256 is None or item.size_bytes is None:
                    raise ValueError("empreinte et taille obligatoires hors accès 'token'")
        return self

    @property
    def total_size_bytes(self) -> int | None:
        """Total size of all files, or ``None`` when one size is unknown."""
        sizes = [item.size_bytes for item in self.files]
        if not sizes or any(size is None for size in sizes):
            return None
        return sum(size for size in sizes if size is not None)


class Registry(BaseModel):
    """The whole registry: a version and the list of datasets."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    registry_version: str
    datasets: tuple[DatasetEntry, ...]

    @model_validator(mode="after")
    def _check_unique_names(self) -> Self:
        """Reject duplicated dataset names."""
        names = [entry.name for entry in self.datasets]
        if len(set(names)) != len(names):
            raise ValueError("noms de jeux de données en double")
        return self

    @property
    def names(self) -> list[str]:
        """Dataset names in registry order."""
        return [entry.name for entry in self.datasets]

    def get(self, name: str) -> DatasetEntry:
        """Return the dataset called ``name`` or raise :class:`UnknownDatasetError`."""
        for entry in self.datasets:
            if entry.name == name:
                return entry
        raise UnknownDatasetError(name, self.names)


def load_registry() -> Registry:
    """Read and validate the packaged ``registry.json``."""
    text = resources.files("omniaudit.datasets").joinpath("registry.json").read_text("utf-8")
    return Registry.model_validate_json(text)


def get_dataset(name: str) -> DatasetEntry:
    """Return one dataset of the packaged registry, or raise :class:`UnknownDatasetError`."""
    return load_registry().get(name)
