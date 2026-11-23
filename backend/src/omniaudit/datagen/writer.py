"""Write a generated dataset to disk as deterministic JSON files."""

import json
import shutil
from pathlib import Path

from omniaudit.datagen.models import Scenario


def _write_text(path: Path, text: str) -> None:
    """Write UTF-8 text with ``\\n`` line endings and a trailing newline."""
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text if text.endswith("\n") else text + "\n")


def write_dataset(scenarios: list[Scenario], output_dir: Path, *, overwrite: bool = False) -> Path:
    """Write ``scenarios`` under ``output_dir`` and return that folder.

    Raises ``FileExistsError`` if the folder is not empty and ``overwrite`` is false.
    With ``overwrite``, existing ``SC-*`` folders and the manifest are replaced and other
    files are left alone.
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
        "scenarios": [{"scenario_id": s.scenario_id, "is_clean": s.is_clean} for s in scenarios],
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
    return output_dir
