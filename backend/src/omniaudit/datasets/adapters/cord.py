"""CORD v2 adapter: local parquet copy to the common ground-truth format.

Layout read: ``<dataset_dir>/<file>.parquet`` (six official files). Each row holds the receipt
image (bytes) and its annotation (``ground_truth``, a JSON text). The adapter is pure: it reads
the files in small batches and returns documents and a manifest, it writes nothing. Images are
never extracted: a document points at its row with ``<file>#row=<index>``.
"""

import json
import re
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from PIL import Image

from omniaudit.datasets.adapters.sroie import AdapterError
from omniaudit.datasets.groundtruth import (
    FORMAT_VERSION,
    KEY_FIELD_PATHS,
    NOT_ANNOTATED_LABEL,
    ConversionManifest,
    FieldTruth,
    LineItemTruth,
    RealDocumentTruth,
    WordBox,
)
from omniaudit.datasets.normalize import normalize_idr_amount, normalize_quantity, normalize_text
from omniaudit.datasets.registry import load_registry

ADAPTER_VERSION = "1.0.0"
DATASET_NAME = "cord_v2"
LANGUAGE = "id"
BATCH_SIZE = 16
CORD_FILES: tuple[str, ...] = (
    "train-00000-of-00004.parquet",
    "train-00001-of-00004.parquet",
    "train-00002-of-00004.parquet",
    "train-00003-of-00004.parquet",
    "validation-00000-of-00001.parquet",
    "test-00000-of-00001.parquet",
)
"""The six official files, in reading order."""

CORD_FIELD_MAPPING: dict[str, str] = {
    "totals.subtotal": "sub_total.subtotal_price",
    "totals.tax_total": "sub_total.tax_price",
    "totals.total_incl_tax": "total.total_price",
}
"""Shared field path to CORD key. Every other key field is not annotated by the dataset."""

CORD_LINE_MAPPING: dict[str, str] = {
    "description": "nm",
    "quantity": "cnt",
    "unit_price": "unitprice",
    "line_total": "price",
}
"""Line item column to CORD ``menu`` key."""

_FETCH_HINT = "python -m omniaudit.datasets fetch cord_v2"
_FILE_SPLITS = {"train": "train", "validation": "validation", "test": "test"}
_META_SPLITS = {"train": "train", "valid": "validation", "test": "test"}
_IMAGE_REF = re.compile(r"(?P<file>[A-Za-z0-9_.\-]+\.parquet)#row=(?P<row>0|[1-9]\d*)")
_VALUE_SEPARATOR = " | "

Normaliser = Callable[[str | None], FieldTruth]
_FIELD_NORMALISERS: dict[str, Normaliser] = {
    path: normalize_idr_amount for path in CORD_FIELD_MAPPING
}
_LINE_NORMALISERS: dict[str, Normaliser] = {
    "description": normalize_text,
    "quantity": normalize_quantity,
    "unit_price": normalize_idr_amount,
    "line_total": normalize_idr_amount,
}


def _check_files(dataset_dir: Path) -> None:
    """Raise :class:`AdapterError` naming the expected files that are absent."""
    absent = [name for name in CORD_FILES if not (dataset_dir / name).is_file()]
    if absent:
        raise AdapterError(
            f"Fichiers CORD v2 introuvables dans {dataset_dir} : {', '.join(absent)}. "
            f"Lancez : {_FETCH_HINT}"
        )


def read_cord_image(dataset_dir: Path, image_ref: str) -> bytes:
    """Return the image bytes of ``<file>.parquet#row=<index>`` (one row is read, not the file)."""
    match = _IMAGE_REF.fullmatch(image_ref)
    if match is None or match["file"] not in CORD_FILES:
        raise AdapterError(
            f"Référence d'image CORD invalide : {image_ref!r} "
            "(forme attendue : <fichier>.parquet#row=<numéro>)"
        )
    path = dataset_dir / match["file"]
    row = int(match["row"])
    if not path.is_file():
        raise AdapterError(f"Fichier CORD introuvable : {path}. Lancez : {_FETCH_HINT}")
    try:
        with pq.ParquetFile(path) as parquet:
            start = 0
            for group in range(parquet.metadata.num_row_groups):
                size = parquet.metadata.row_group(group).num_rows
                if row < start + size:
                    return _image_bytes(parquet, group, row - start, image_ref)
                start += size
    except (OSError, ValueError) as error:
        raise AdapterError(f"Fichier parquet illisible ({path.name}) : {error}") from error
    raise AdapterError(f"Ligne introuvable pour la référence d'image {image_ref!r}")


def _image_bytes(parquet: pq.ParquetFile, group: int, offset: int, image_ref: str) -> bytes:
    """Bytes of the image at ``offset`` inside one row group."""
    seen = 0
    for batch in parquet.iter_batches(batch_size=BATCH_SIZE, row_groups=[group], columns=["image"]):
        if offset < seen + batch.num_rows:
            image = batch.column("image")[offset - seen].as_py()
            content = image.get("bytes") if isinstance(image, dict) else None
            if not isinstance(content, bytes):
                raise AdapterError(f"Pas d'image à la référence {image_ref!r}")
            return content
        seen += batch.num_rows
    raise AdapterError(f"Ligne introuvable pour la référence d'image {image_ref!r}")


def _integer(value: object) -> int:
    """An integer coordinate (int, integral float or digit string), or ``ValueError``."""
    if isinstance(value, bool):
        raise ValueError(f"valeur {value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and re.fullmatch(r"\d+", value.strip()):
        return int(value)
    raise ValueError(f"valeur {value!r}")


def _read_words(valid_lines: list[Any], width: int, height: int) -> tuple[list[WordBox], list[str]]:
    """Words of every ``valid_line`` entry, in file order, with pixel boxes inside the image."""
    words: list[WordBox] = []
    warnings: list[str] = []
    for number, entry in enumerate(valid_lines, start=1):
        entry_words = entry.get("words") if isinstance(entry, dict) else None
        if not isinstance(entry_words, list):
            warnings.append(f"ligne {number} ignorée : pas de liste de mots")
            continue
        for word in entry_words:
            text = word.get("text") if isinstance(word, dict) else None
            if not isinstance(text, str) or not text.strip():
                warnings.append(f"mot ignoré (ligne {number}) : texte vide")
                continue
            try:
                quad = word["quad"]
                xs = [_integer(quad[f"x{index}"]) for index in range(1, 5)]
                ys = [_integer(quad[f"y{index}"]) for index in range(1, 5)]
            except (KeyError, TypeError, ValueError) as error:
                warnings.append(f"mot ignoré (ligne {number}) : coordonnée non entière ({error})")
                continue
            x0 = min(max(min(xs), 0), width - 1)
            y0 = min(max(min(ys), 0), height - 1)
            x1 = min(max(max(xs), x0 + 1), width)
            y1 = min(max(max(ys), y0 + 1), height)
            words.append(WordBox(text=text.strip(), bbox=(x0, y0, x1, y1)))
    return words, warnings


def _describe(raw: object) -> str:
    """Stable text of a non-text annotation value."""
    return json.dumps(raw, ensure_ascii=False, sort_keys=True)


def _same_values(truths: list[FieldTruth], *, numeric: bool) -> bool:
    """True when all normalised values are equal (``Decimal`` comparison only if ``numeric``)."""
    if not numeric:
        return len({truth.value for truth in truths}) == 1
    try:
        return len({Decimal(str(truth.value)) for truth in truths}) == 1
    except InvalidOperation:
        return len({truth.value for truth in truths}) == 1


def _truth(
    label: str, raw: object, normaliser: Normaliser, *, numeric: bool = True
) -> tuple[FieldTruth, list[str]]:
    """Normalise an annotation value that may be absent, a text, a list of texts or other.

    Returns the field and the document warnings it raises.
    """
    if raw is None:
        return FieldTruth(status="missing"), []
    if isinstance(raw, str):
        return normaliser(raw), []
    if isinstance(raw, list) and all(isinstance(item, str) for item in raw):
        if not raw:
            return FieldTruth(status="missing"), []
        joined = _VALUE_SEPARATOR.join(raw)
        truths = [normaliser(item) for item in raw]
        if all(truth.status == "ok" for truth in truths) and _same_values(truths, numeric=numeric):
            message = "plusieurs valeurs annotées, identiques après normalisation"
            return (
                FieldTruth(value=truths[0].value, raw_text=joined, status="ok", warning=message),
                [f"{label} : {message}"],
            )
        return (
            FieldTruth(raw_text=joined, status="invalid", warning="plusieurs valeurs annotées"),
            [],
        )
    return (
        FieldTruth(
            raw_text=_describe(raw),
            status="invalid",
            warning=f"type d'annotation inattendu ({type(raw).__name__})",
        ),
        [],
    )


def _section_value(section: object, key: str) -> object:
    """Value of ``key`` in a ``gt_parse`` section (a dict, or a list of dicts: list of values)."""
    if section is None:
        return None
    if isinstance(section, dict):
        return section.get(key)
    if isinstance(section, list) and all(isinstance(item, dict) for item in section):
        values = [item[key] for item in section if key in item]
        if not values:
            return None
        flat: list[object] = []
        for value in values:
            if isinstance(value, list):
                flat.extend(value)
            else:
                flat.append(value)
        return flat
    return section


def _key_fields(gt_parse: dict[str, Any]) -> tuple[dict[str, FieldTruth], list[str]]:
    """Build the twelve key fields of a receipt and the warnings they raise."""
    fields: dict[str, FieldTruth] = {}
    warnings: list[str] = []
    for path in KEY_FIELD_PATHS:
        source = CORD_FIELD_MAPPING.get(path)
        if source is None:
            fields[path] = FieldTruth(status="not_annotated")
            continue
        section_name, key = source.split(".")
        section = gt_parse.get(section_name)
        if section is not None and not isinstance(section, dict | list):
            fields[path] = FieldTruth(
                raw_text=_describe(section),
                status="invalid",
                warning=f"section « {section_name} » de type inattendu ({type(section).__name__})",
            )
            continue
        fields[path], extra = _truth(path, _section_value(section, key), _FIELD_NORMALISERS[path])
        warnings.extend(extra)
    return fields, warnings


def _menu_items(gt_parse: dict[str, Any]) -> list[dict[str, Any]]:
    """The top-level ``menu`` items (a single dict counts as one item)."""
    menu = gt_parse.get("menu")
    if menu is None:
        return []
    items = [menu] if isinstance(menu, dict) else menu
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise AdapterError("« menu » doit être un objet ou une liste d'objets")
    return items


def _count(value: object) -> int:
    """Number of elements of an annotation (a list counts its items, a non-empty value is one)."""
    if isinstance(value, list):
        return len(value)
    return 0 if value in (None, "", {}) else 1


def _line_items(gt_parse: dict[str, Any]) -> tuple[list[LineItemTruth], list[str]]:
    """Line items of the receipt and warnings (list values, content that is not converted)."""
    lines: list[LineItemTruth] = []
    warnings: list[str] = []
    items = _menu_items(gt_parse)
    for number, item in enumerate(items, start=1):
        columns: dict[str, FieldTruth] = {}
        for column, key in CORD_LINE_MAPPING.items():
            columns[column], extra = _truth(
                f"line_items[{number}].{column}",
                item.get(key),
                _LINE_NORMALISERS[column],
                numeric=column != "description",
            )
            warnings.extend(extra)
        lines.append(LineItemTruth(line_number=number, **columns))
    sub_items = sum(_count(item.get("sub")) for item in items)
    discounts = sum(_count(item.get("discountprice")) for item in items)
    voided = _count(gt_parse.get("void_menu"))
    if sub_items:
        warnings.append(f"{sub_items} sous-article(s) menu.sub non convertis")
    if discounts:
        warnings.append(f"{discounts} remise(s) menu.discountprice non convertie(s)")
    if voided:
        warnings.append(f"{voided} élément(s) void_menu non convertis")
    return lines, warnings


def _image_size(content: bytes, where: str) -> tuple[int, int]:
    """Image size read from the header (no pixel decoding)."""
    try:
        with Image.open(BytesIO(content)) as image:
            return image.size
    except (OSError, ValueError) as error:
        raise AdapterError(f"Image illisible ({where}) : {error}") from error


def _document(
    file_name: str, row: int, record: dict[str, Any], dataset_version: str
) -> RealDocumentTruth:
    """Convert one parquet row (``image`` struct and ``ground_truth`` text)."""
    where = f"{file_name}, ligne {row}"
    try:
        truth = json.loads(record["ground_truth"])
    except (KeyError, TypeError, ValueError) as error:
        raise AdapterError(f"Annotation JSON illisible ({where}) : {error}") from error
    meta = truth.get("meta") if isinstance(truth, dict) else None
    gt_parse = truth.get("gt_parse") if isinstance(truth, dict) else None
    if not isinstance(meta, dict) or not isinstance(gt_parse, dict):
        raise AdapterError(f"Annotation inattendue ({where}) : « meta » et « gt_parse » attendus")
    declared_split = meta.get("split")
    split = _META_SPLITS.get(declared_split) if isinstance(declared_split, str) else None
    if split is None:
        raise AdapterError(f"Partition inconnue {meta.get('split')!r} ({where})")
    if split != _FILE_SPLITS[file_name.split("-")[0]]:
        raise AdapterError(
            f"La partition {meta.get('split')!r} ne correspond pas au fichier ({where})"
        )
    image_id = meta.get("image_id")
    if isinstance(image_id, bool) or not isinstance(image_id, int) or image_id < 0:
        raise AdapterError(f"image_id invalide ({where}) : {image_id!r}")
    image = record.get("image")
    content = image.get("bytes") if isinstance(image, dict) else None
    if not isinstance(content, bytes):
        raise AdapterError(f"Image absente ({where})")
    width, height = _image_size(content, where)
    warnings: list[str] = []
    declared = meta.get("image_size")
    if not isinstance(declared, dict) or (declared.get("width"), declared.get("height")) != (
        width,
        height,
    ):
        warnings.append(
            f"taille d'image annotée {_describe(declared)} différente de la taille réelle "
            f"{width}x{height} : taille réelle utilisée"
        )
    valid_lines = truth.get("valid_line")
    if not isinstance(valid_lines, list):
        raise AdapterError(f"« valid_line » absent ou invalide ({where})")
    try:
        words, word_warnings = _read_words(valid_lines, width, height)
        fields, field_warnings = _key_fields(gt_parse)
        lines, line_warnings = _line_items(gt_parse)
    except AdapterError as error:
        raise AdapterError(f"{error} ({where})") from error
    try:
        return RealDocumentTruth(
            dataset=DATASET_NAME,
            dataset_version=dataset_version,
            doc_id=f"{split}-{image_id:04d}",
            split=split,
            split_origin="official",
            language=LANGUAGE,
            image=f"{file_name}#row={row}",
            image_width=width,
            image_height=height,
            words=words,
            fields=fields,
            line_items=lines,
            warnings=warnings + word_warnings + field_warnings + line_warnings,
        )
    except ValueError as error:
        raise AdapterError(f"Document invalide après conversion ({where}) : {error}") from error


def _read_file(
    dataset_dir: Path, file_name: str, dataset_version: str, seen: set[str]
) -> list[RealDocumentTruth]:
    """Convert every row of one parquet file, reading small batches only."""
    documents: list[RealDocumentTruth] = []
    try:
        with pq.ParquetFile(dataset_dir / file_name) as parquet:
            schema = parquet.schema_arrow
            if "image" not in schema.names or "ground_truth" not in schema.names:
                raise AdapterError(
                    f"Schéma parquet inattendu ({file_name}) : colonnes « image » et "
                    "« ground_truth » attendues"
                )
            row = 0
            for batch in parquet.iter_batches(
                batch_size=BATCH_SIZE, columns=["image", "ground_truth"]
            ):
                for record in batch.to_pylist():
                    document = _document(file_name, row, record, dataset_version)
                    if document.doc_id in seen:
                        raise AdapterError(
                            f"Identifiant en double {document.doc_id} ({file_name}, ligne {row})"
                        )
                    seen.add(document.doc_id)
                    documents.append(document)
                    row += 1
    except (OSError, ValueError) as error:
        raise AdapterError(f"Fichier parquet illisible ({file_name}) : {error}") from error
    return documents


def convert_cord(
    dataset_dir: Path,
    *,
    dataset_version: str,
    registry_version: str | None = None,
) -> tuple[list[RealDocumentTruth], ConversionManifest]:
    """Convert the local CORD v2 copy to ground-truth documents, sorted by ``doc_id``.

    The official train / validation / test splits are kept. ``registry_version`` defaults to the
    version of the packaged registry. Raises :class:`AdapterError` when a file is absent or
    unreadable, or a row is inconsistent.
    """
    _check_files(dataset_dir)
    seen: set[str] = set()
    documents: list[RealDocumentTruth] = []
    for file_name in CORD_FILES:
        documents.extend(_read_file(dataset_dir, file_name, dataset_version, seen))
    documents.sort(key=lambda document: document.doc_id)
    splits: dict[str, list[str]] = {}
    for document in documents:
        splits.setdefault(document.split, []).append(document.doc_id)
    manifest = ConversionManifest(
        format_version=FORMAT_VERSION,
        dataset=DATASET_NAME,
        dataset_version=dataset_version,
        registry_version=registry_version or load_registry().registry_version,
        adapter_version=ADAPTER_VERSION,
        split_seed=None,
        split_ratio_test=None,
        splits=dict(sorted(splits.items())),
        field_mapping={
            path: CORD_FIELD_MAPPING.get(path, NOT_ANNOTATED_LABEL) for path in KEY_FIELD_PATHS
        },
        incomplete_documents=[],
        document_count=len(documents),
        warning_count=sum(len(document.warnings) for document in documents),
    )
    return documents, manifest
