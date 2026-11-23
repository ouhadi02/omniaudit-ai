"""SROIE (ICDAR 2019) adapter: local mirror to the common ground-truth format.

Layout read: ``<dataset_dir>/extracted/<archive>/data/{img,box,key}``. The adapter is pure: it
reads files and returns documents and a manifest, it writes nothing.
"""

import json
import random
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from PIL import Image

from omniaudit.datasets.download import EXTRACTED_DIR
from omniaudit.datasets.groundtruth import (
    FORMAT_VERSION,
    KEY_FIELD_PATHS,
    NOT_ANNOTATED_LABEL,
    ConversionManifest,
    FieldTruth,
    RealDocumentTruth,
    WordBox,
)
from omniaudit.datasets.normalize import normalize_field
from omniaudit.datasets.registry import DatasetError, load_registry

ADAPTER_VERSION = "1.0.0"
DATASET_NAME = "sroie"
SROIE_SPLIT_SEED = 20261123
SROIE_TEST_RATIO = Decimal("0.20")
SROIE_FIELD_MAPPING: dict[str, str] = {
    "supplier.name": "company",
    "supplier.address": "address",
    "invoice_date": "date",
    "totals.total_incl_tax": "total",
}
"""Shared field path to SROIE key. Every other key field is not annotated by the dataset."""

_FETCH_HINT = "python -m omniaudit.datasets fetch sroie"
_SIDES = ("img", "box", "key")
_SUFFIXES = {"img": ".jpg", "box": ".csv", "key": ".json"}


class AdapterError(DatasetError):
    """The local copy of a dataset is missing, ambiguous or unreadable."""


def locate_data_dir(dataset_dir: Path) -> Path:
    """Return the single ``extracted/*/data`` folder holding ``img``, ``box`` and ``key``."""
    extracted = dataset_dir / EXTRACTED_DIR
    candidates = (
        sorted(
            folder / "data"
            for folder in extracted.iterdir()
            if all((folder / "data" / side).is_dir() for side in _SIDES)
        )
        if extracted.is_dir()
        else []
    )
    if not candidates:
        raise AdapterError(
            f"Données SROIE introuvables dans {dataset_dir} (dossiers img, box, key attendus "
            f"sous extracted/*/data). Lancez : {_FETCH_HINT}"
        )
    if len(candidates) > 1:
        raise AdapterError(
            f"Plusieurs dossiers de données SROIE dans {extracted} : supprimez les doublons "
            f"ou relancez : {_FETCH_HINT} --force"
        )
    return candidates[0]


def _stems(data_dir: Path, side: str) -> set[str]:
    """File stems of one folder (only the expected extension)."""
    suffix = _SUFFIXES[side]
    return {
        path.stem
        for path in (data_dir / side).iterdir()
        if path.is_file() and path.suffix.lower() == suffix
    }


def _read_words(path: Path, width: int, height: int) -> tuple[list[WordBox], list[str]]:
    """Parse ``box/<id>.csv``: lines ``x1,y1,...,x4,y4,text`` where the text may hold commas."""
    words: list[WordBox] = []
    warnings: list[str] = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for number, line in enumerate(stream.read().splitlines(), start=1):
            if not line.strip():
                continue
            parts = line.split(",", 8)
            if len(parts) < 9:
                warnings.append(f"ligne {number} ignorée : moins de 9 champs")
                continue
            try:
                coordinates = [int(part) for part in parts[:8]]
            except ValueError:
                warnings.append(f"ligne {number} ignorée : coordonnée non entière")
                continue
            text = parts[8].strip()
            if not text:
                warnings.append(f"ligne {number} ignorée : texte vide")
                continue
            xs, ys = coordinates[0::2], coordinates[1::2]
            x0 = min(max(min(xs), 0), width - 1)
            y0 = min(max(min(ys), 0), height - 1)
            x1 = min(max(max(xs), x0 + 1), width)
            y1 = min(max(max(ys), y0 + 1), height)
            words.append(WordBox(text=text, bbox=(x0, y0, x1, y1)))
    return words, warnings


def _read_keys(path: Path, doc_id: str) -> dict[str, object]:
    """Load ``key/<id>.json`` as an object, or raise :class:`AdapterError`."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise AdapterError(f"Annotation illisible pour {doc_id} ({path.name}) : {error}") from error
    if not isinstance(data, dict):
        raise AdapterError(f"Annotation de {doc_id} : un objet JSON est attendu ({path.name})")
    return data


def _field_truths(keys: dict[str, object]) -> tuple[dict[str, FieldTruth], list[str]]:
    """Build the twelve key fields of a receipt, and warnings for unknown keys."""
    fields: dict[str, FieldTruth] = {}
    for path in KEY_FIELD_PATHS:
        key = SROIE_FIELD_MAPPING.get(path)
        if key is None:
            fields[path] = FieldTruth(status="not_annotated")
            continue
        raw = keys.get(key)
        if raw is not None and not isinstance(raw, str):
            fields[path] = FieldTruth(
                raw_text=str(raw),
                status="invalid",
                warning=f"la clé {key!r} n'est pas du texte",
            )
        else:
            fields[path] = normalize_field(path, raw)
    mapped = set(SROIE_FIELD_MAPPING.values())
    warnings = [f"clé inconnue ignorée : {key}" for key in sorted(keys) if key not in mapped]
    return fields, warnings


def _split_ids(doc_ids: list[str], seed: int, test_ratio: Decimal) -> tuple[list[str], list[str]]:
    """Seeded split: returns ``(dev_ids, test_ids)``, both sorted."""
    ordered = sorted(doc_ids)
    random.Random(seed).shuffle(ordered)
    test_size = int((Decimal(len(ordered)) * test_ratio).to_integral_value(ROUND_HALF_UP))
    return sorted(ordered[test_size:]), sorted(ordered[:test_size])


def convert_sroie(
    dataset_dir: Path,
    *,
    dataset_version: str,
    seed: int = SROIE_SPLIT_SEED,
    test_ratio: Decimal = SROIE_TEST_RATIO,
    registry_version: str | None = None,
) -> tuple[list[RealDocumentTruth], ConversionManifest]:
    """Convert the local SROIE copy to ground-truth documents, sorted by ``doc_id``.

    ``registry_version`` defaults to the version of the packaged registry. Raises
    :class:`AdapterError` when the data is absent, ambiguous or an annotation is unreadable.
    """
    data_dir = locate_data_dir(dataset_dir)
    by_side = {side: _stems(data_dir, side) for side in _SIDES}
    complete = sorted(set.intersection(*by_side.values()))
    incomplete = sorted(set.union(*by_side.values()) - set(complete))
    dev_ids, test_ids = _split_ids(complete, seed, test_ratio)
    test_set = set(test_ids)

    documents: list[RealDocumentTruth] = []
    for doc_id in complete:
        image_path = data_dir / "img" / f"{doc_id}{_SUFFIXES['img']}"
        try:
            with Image.open(image_path) as image:
                width, height = image.size
        except (OSError, ValueError) as error:
            raise AdapterError(f"Image illisible pour {doc_id} : {error}") from error
        words, warnings = _read_words(data_dir / "box" / f"{doc_id}.csv", width, height)
        fields, key_warnings = _field_truths(
            _read_keys(data_dir / "key" / f"{doc_id}.json", doc_id)
        )
        documents.append(
            RealDocumentTruth(
                dataset=DATASET_NAME,
                dataset_version=dataset_version,
                doc_id=doc_id,
                split="test" if doc_id in test_set else "dev",
                split_origin="seeded",
                language="en",
                image=image_path.relative_to(dataset_dir).as_posix(),
                image_width=width,
                image_height=height,
                words=words,
                fields=fields,
                line_items=[],
                warnings=warnings + key_warnings,
            )
        )

    manifest = ConversionManifest(
        format_version=FORMAT_VERSION,
        dataset=DATASET_NAME,
        dataset_version=dataset_version,
        registry_version=registry_version or load_registry().registry_version,
        adapter_version=ADAPTER_VERSION,
        split_seed=seed,
        split_ratio_test=str(test_ratio),
        splits={"dev": dev_ids, "test": test_ids},
        field_mapping={
            path: SROIE_FIELD_MAPPING.get(path, NOT_ANNOTATED_LABEL) for path in KEY_FIELD_PATHS
        },
        incomplete_documents=incomplete,
        document_count=len(documents),
        warning_count=sum(len(document.warnings) for document in documents),
    )
    return documents, manifest
