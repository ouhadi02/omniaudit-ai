"""Write a generated dataset to disk as deterministic JSON files."""

import json
import shutil
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path

from omniaudit.datagen.generator import compute_statistics
from omniaudit.datagen.invoice_pdf import LayoutName, render_invoice_pdf, select_layout
from omniaudit.datagen.models import ANOMALY_TYPES, AnomalyType, Scenario
from omniaudit.shared.schemas import ExtractedDocument, Invoice


def _write_text(path: Path, text: str) -> None:
    """Write UTF-8 text with ``\\n`` line endings and a trailing newline."""
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text if text.endswith("\n") else text + "\n")


def write_dataset(
    scenarios: list[Scenario],
    output_dir: Path,
    *,
    overwrite: bool = False,
    clean_ratio: Decimal = Decimal("0.30"),
    anomaly_types: Sequence[AnomalyType] = ANOMALY_TYPES,
    render_pdf: bool = True,
) -> Path:
    """Write ``scenarios`` under ``output_dir`` and return that folder.

    ``clean_ratio`` and ``anomaly_types`` are the generation options recorded in the manifest;
    their defaults are those of ``generate_dataset``. With ``render_pdf`` (the default) every
    invoice and prior invoice also gets a native PDF and its ground-truth sidecar. Raises
    ``FileExistsError`` if the folder is not empty and ``overwrite`` is false. With
    ``overwrite``, existing ``SC-*`` folders and the manifest are replaced and other files are
    left alone.
    """
    if not scenarios:
        raise ValueError("Aucun scénario à écrire")
    seeds = {scenario.seed for scenario in scenarios}
    if len(seeds) != 1:
        raise ValueError("Tous les scénarios doivent provenir de la même graine")
    if output_dir.exists() and any(output_dir.iterdir()) and not overwrite:
        raise FileExistsError(
            f"Le dossier {output_dir} n'est pas vide : utiliser l'option --overwrite pour "
            "remplacer les scénarios existants"
        )
    output_dir.mkdir(parents=True, exist_ok=True)
    for old in output_dir.glob("SC-*"):
        if old.is_dir():
            shutil.rmtree(old)
    manifest = {
        "generator_version": scenarios[0].generator_version,
        "seed": scenarios[0].seed,
        "count": len(scenarios),
        "clean_ratio": format(clean_ratio, "f"),
        "anomaly_types": list(anomaly_types),
        "render_pdf": render_pdf,
        "statistics": compute_statistics(scenarios).model_dump(mode="json"),
        "scenarios": [
            {
                "scenario_id": s.scenario_id,
                "is_clean": s.is_clean,
                "anomaly_types": [label.type for label in s.anomalies],
                "invoice_layout": _invoice_layout(s.invoice) if render_pdf else None,
            }
            for s in scenarios
        ],
    }
    _write_text(output_dir / "manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
    for scenario in scenarios:
        folder = output_dir / scenario.scenario_id
        folder.mkdir()
        _write_text(folder / "scenario.json", scenario.model_dump_json(indent=2))
        _write_text(folder / "contract_terms.json", scenario.contract.model_dump_json(indent=2))
        _write_text(
            folder / "purchase_order.json", scenario.purchase_order.model_dump_json(indent=2)
        )
        for number, note in enumerate(scenario.goods_received_notes, start=1):
            _write_text(folder / f"grn_{number}.json", note.model_dump_json(indent=2))
        _write_text(folder / "invoice_truth.json", scenario.invoice.model_dump_json(indent=2))
        if render_pdf:
            _write_pdf(folder, "invoice", scenario.invoice)
        for number, prior in enumerate(scenario.prior_invoices, start=1):
            _write_text(folder / f"prior_invoice_{number}.json", prior.model_dump_json(indent=2))
            if render_pdf:
                _write_pdf(folder, f"prior_invoice_{number}", prior)
    return output_dir


def _invoice_layout(document: ExtractedDocument) -> LayoutName:
    """Layout of the invoice held by ``document``; refuses any other payload."""
    if not isinstance(document.data, Invoice):
        raise ValueError("Le document à représenter en PDF doit contenir une facture")
    return select_layout(document.data)


def _write_pdf(folder: Path, stem: str, document: ExtractedDocument) -> None:
    """Write ``<stem>.pdf`` and its ground-truth sidecar ``<stem>_pdf_truth.json``."""
    if not isinstance(document.data, Invoice):
        raise ValueError("Le document à représenter en PDF doit contenir une facture")
    pdf, truth = render_invoice_pdf(document.data)
    (folder / f"{stem}.pdf").write_bytes(pdf)
    _write_text(folder / f"{stem}_pdf_truth.json", truth.model_dump_json(indent=2))
