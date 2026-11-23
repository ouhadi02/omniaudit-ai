"""Writing, reading and statistics of converted ground-truth documents."""

import json
import os
import shutil
import statistics
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from omniaudit.datasets.groundtruth import (
    KEY_FIELD_PATHS,
    ConversionManifest,
    RealDocumentTruth,
)
from omniaudit.datasets.registry import DatasetError

MANIFEST_NAME = "manifest.json"
DOCUMENTS_DIR = "documents"
_STATUSES = ("ok", "missing", "invalid", "not_annotated")
_LINE_COLUMNS = ("description", "quantity", "unit_price", "line_total")


class OutputError(DatasetError):
    """The converted output of a dataset is absent or unreadable."""


def _dump(model: ConversionManifest | RealDocumentTruth) -> bytes:
    """Stable JSON: sorted keys, 2-space indent, UTF-8, trailing newline, decimals as strings."""
    data = json.loads(model.model_dump_json())
    return (json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def write_converted(
    out_root: Path, documents: Sequence[RealDocumentTruth], manifest: ConversionManifest
) -> Path:
    """Write ``<out_root>/<dataset>/`` from scratch and return it.

    The new tree is built in ``<dataset>.tmp`` and then swapped in, so a stale file of a previous
    run never survives and a failure leaves the previous output usable.
    """
    final = out_root / manifest.dataset
    staging = out_root / f"{manifest.dataset}.tmp"
    previous = out_root / f"{manifest.dataset}.old"
    out_root.mkdir(parents=True, exist_ok=True)
    # Recovery: a run interrupted between the two renames leaves only ``.old``; restore it first.
    if not final.exists() and previous.exists():
        os.replace(previous, final)
    shutil.rmtree(staging, ignore_errors=True)
    if final.exists():
        shutil.rmtree(previous, ignore_errors=True)
    (staging / DOCUMENTS_DIR).mkdir(parents=True)
    for document in documents:
        (staging / DOCUMENTS_DIR / f"{document.doc_id}.json").write_bytes(_dump(document))
    (staging / MANIFEST_NAME).write_bytes(_dump(manifest))
    if final.exists():
        os.replace(final, previous)
        try:
            os.replace(staging, final)
        except OSError:
            os.replace(previous, final)
            raise
        shutil.rmtree(previous, ignore_errors=True)
    else:
        os.replace(staging, final)
    return final


def read_converted(
    out_root: Path, dataset: str
) -> tuple[ConversionManifest, list[RealDocumentTruth]]:
    """Read the converted output of a dataset, or raise :class:`OutputError` (French hint)."""
    folder = out_root / dataset
    previous = out_root / f"{dataset}.old"
    # During (or after an interruption of) the swap, the complete previous tree is in ``.old``.
    if not folder.exists() and (previous / MANIFEST_NAME).is_file():
        folder = previous
    manifest_path = folder / MANIFEST_NAME
    if not manifest_path.is_file():
        raise OutputError(
            f"Aucune conversion de {dataset} dans {folder}. "
            f"Lancez d'abord : python -m omniaudit.datasets convert {dataset}"
        )
    try:
        manifest = ConversionManifest.model_validate_json(manifest_path.read_text("utf-8"))
        documents = [
            RealDocumentTruth.model_validate_json(path.read_text("utf-8"))
            for path in sorted((folder / DOCUMENTS_DIR).glob("*.json"))
        ]
    except (OSError, ValueError) as error:
        raise OutputError(f"Conversion de {dataset} illisible ({folder}) : {error}") from error
    return manifest, documents


def compute_stats(
    manifest: ConversionManifest, documents: Sequence[RealDocumentTruth]
) -> dict[str, Any]:
    """Counts per split, words per document and field statuses per split (stable keys)."""
    split_names = sorted({document.split for document in documents})
    words = sorted(len(document.words) for document in documents)
    fields: dict[str, dict[str, dict[str, int]]] = {
        path: {split: dict.fromkeys(_STATUSES, 0) for split in split_names}
        for path in KEY_FIELD_PATHS
    }
    for document in documents:
        for path, truth in document.fields.items():
            fields[path][document.split][truth.status] += 1
    line_counts = sorted(len(document.line_items) for document in documents)
    columns: dict[str, dict[str, dict[str, int]]] = {
        column: {split: dict.fromkeys(_STATUSES, 0) for split in split_names}
        for column in _LINE_COLUMNS
    }
    for document in documents:
        for line in document.line_items:
            for column in _LINE_COLUMNS:
                columns[column][document.split][getattr(line, column).status] += 1
    return {
        "dataset": manifest.dataset,
        "dataset_version": manifest.dataset_version,
        "format_version": manifest.format_version,
        "document_count": len(documents),
        "documents_per_split": {
            split: sum(1 for document in documents if document.split == split)
            for split in split_names
        },
        "incomplete_documents": list(manifest.incomplete_documents),
        "warning_count": sum(len(document.warnings) for document in documents),
        "words_per_document": {
            "min": words[0] if words else 0,
            "median": statistics.median_low(words) if words else 0,
            "max": words[-1] if words else 0,
        },
        "fields": fields,
        "line_items": {
            "per_document": {
                "min": line_counts[0] if line_counts else 0,
                "median": statistics.median_low(line_counts) if line_counts else 0,
                "max": line_counts[-1] if line_counts else 0,
            },
            "total": sum(line_counts),
            "columns": columns,
        },
    }


def format_stats(stats: dict[str, Any]) -> list[str]:
    """French text lines of :func:`compute_stats`."""
    lines = [
        f"{stats['dataset']} (version {stats['dataset_version']}) : "
        f"{stats['document_count']} document(s)"
    ]
    for split, count in stats["documents_per_split"].items():
        lines.append(f"  partition {split} : {count} document(s)")
    incomplete = stats["incomplete_documents"]
    lines.append(
        f"  documents incomplets (ignorés) : {len(incomplete)}"
        + (f" ({', '.join(incomplete)})" if incomplete else "")
    )
    lines.append(f"  avertissements : {stats['warning_count']}")
    words = stats["words_per_document"]
    lines.append(
        f"  mots par document : min {words['min']}, médiane {words['median']}, max {words['max']}"
    )
    lines.append("  champs (ok / missing / invalid / not_annotated) par partition :")
    for path, per_split in stats["fields"].items():
        cells = "  ".join(
            f"{split} {' / '.join(str(counts[status]) for status in _STATUSES)}"
            for split, counts in per_split.items()
        )
        lines.append(f"    {path:<24} {cells}")
    items = stats["line_items"]
    per_document = items["per_document"]
    lines.append(
        f"  lignes d'articles par document : min {per_document['min']}, "
        f"médiane {per_document['median']}, max {per_document['max']} (total {items['total']})"
    )
    lines.append("  colonnes des lignes (ok / missing / invalid / not_annotated) par partition :")
    for column, per_split in items["columns"].items():
        cells = "  ".join(
            f"{split} {' / '.join(str(counts[status]) for status in _STATUSES)}"
            for split, counts in per_split.items()
        )
        lines.append(f"    {column:<24} {cells}")
    return lines
