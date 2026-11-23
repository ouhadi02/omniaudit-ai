"""Tests of the dataset writer and of the command line."""

import json
from decimal import Decimal
from pathlib import Path

import pytest

from omniaudit.datagen import (
    ANOMALY_TYPES,
    Scenario,
    compute_statistics,
    generate_dataset,
    generate_scenario,
    main,
    write_dataset,
)
from omniaudit.shared.schemas import ExtractedDocument


def _tree(root: Path) -> dict[str, bytes]:
    """Relative path and content of every file under ``root``."""
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_layout(tmp_path: Path) -> None:
    """AC8: manifest, scenario folders and one file per document."""
    scenarios = generate_dataset(42, 5)
    out = write_dataset(scenarios, tmp_path / "out")
    assert out == tmp_path / "out"
    manifest = (out / "manifest.json").read_text(encoding="utf-8")
    for scenario in scenarios:
        assert scenario.scenario_id in manifest
        folder = out / scenario.scenario_id
        names = {p.name for p in folder.iterdir()}
        grns = {f"grn_{i}.json" for i in range(1, len(scenario.goods_received_notes) + 1)}
        priors = {f"prior_invoice_{i}.json" for i in range(1, len(scenario.prior_invoices) + 1)}
        assert (
            names
            == {
                "scenario.json",
                "contract_terms.json",
                "purchase_order.json",
                "invoice_truth.json",
            }
            | grns
            | priors
        )
        assert Scenario.model_validate_json((folder / "scenario.json").read_bytes()) == scenario
        invoice = ExtractedDocument.model_validate_json(
            (folder / "invoice_truth.json").read_text("utf-8")
        )
        assert invoice == scenario.invoice


def test_files_use_lf_and_trailing_newline(tmp_path: Path) -> None:
    """Files are UTF-8 with ``\\n`` endings and end with a newline."""
    write_dataset(generate_dataset(42, 2), tmp_path)
    for content in _tree(tmp_path).values():
        assert b"\r" not in content
        assert content.endswith(b"\n") and not content.endswith(b"\n\n")
        content.decode("utf-8")


def test_non_empty_folder_needs_overwrite(tmp_path: Path) -> None:
    """AC8: a non-empty folder is refused and left untouched."""
    (tmp_path / "keep.txt").write_text("x", encoding="utf-8")
    before = _tree(tmp_path)
    with pytest.raises(FileExistsError, match="--overwrite"):
        write_dataset(generate_dataset(42, 2), tmp_path)
    assert _tree(tmp_path) == before


def test_overwrite_replaces_scenarios_only(tmp_path: Path) -> None:
    """AC8: ``overwrite`` replaces ``SC-*`` folders and the manifest, not other files."""
    write_dataset(generate_dataset(42, 3), tmp_path)
    (tmp_path / "keep.txt").write_text("x", encoding="utf-8")
    write_dataset(generate_dataset(43, 2), tmp_path, overwrite=True)
    assert (tmp_path / "keep.txt").exists()
    assert not (tmp_path / "SC-0003").exists()
    assert '"seed": 43' in (tmp_path / "manifest.json").read_text(encoding="utf-8")


def test_empty_dataset_is_refused(tmp_path: Path) -> None:
    """Nothing is written for an empty list."""
    with pytest.raises(ValueError):
        write_dataset([], tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_cli_is_deterministic(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """AC2: two runs with the same seed give byte-identical trees; another seed differs."""
    for name, seed in (("a", "42"), ("b", "42"), ("c", "43")):
        assert main(["--seed", seed, "--count", "5", "--output", str(tmp_path / name)]) == 0
    assert "5 scénarios" in capsys.readouterr().out
    assert _tree(tmp_path / "a") == _tree(tmp_path / "b")
    assert _tree(tmp_path / "a") != _tree(tmp_path / "c")


def test_cli_existing_folder(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """AC8: exit code 1 without ``--overwrite``, 0 with it."""
    out = str(tmp_path / "out")
    assert main(["--count", "2", "--output", out]) == 0
    before = _tree(tmp_path)
    assert main(["--count", "2", "--output", out]) == 1
    assert "--overwrite" in capsys.readouterr().err
    assert _tree(tmp_path) == before
    assert main(["--count", "2", "--output", out, "--overwrite"]) == 0


def test_cli_bad_arguments(tmp_path: Path) -> None:
    """AC8: a count below 1 or a non-numeric seed exits with code 2."""
    for argv in (
        ["--count", "0"],
        ["--count", "abc"],
        ["--seed", "x"],
        ["--clean-ratio", "abc"],
        ["--clean-ratio", "2"],
        ["--clean-ratio", "-0.1"],
        ["--types", "foo"],
        ["--types", "wrong_vat,foo"],
        ["--types", "wrong_vat,wrong_vat"],
    ):
        with pytest.raises(SystemExit) as info:
            main([*argv, "--output", str(tmp_path / "out")])
        assert info.value.code == 2
    assert not (tmp_path / "out").exists()


def test_cli_options_and_statistics(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Clean ratio and types are applied, printed per type and recorded in the manifest."""
    out = tmp_path / "out"
    argv = ["--count", "20", "--clean-ratio", "0.5", "--types", "wrong_vat,duplicate"]
    assert main([*argv, "--output", str(out)]) == 0
    text = capsys.readouterr().out
    assert "Sans anomalie : 10" in text and "Avec anomalie : 10" in text
    assert "wrong_vat : 5" in text and "duplicate : 5" in text
    assert "price_increase : 0" in text
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["clean_ratio"] == "0.5"
    assert manifest["anomaly_types"] == ["wrong_vat", "duplicate"]
    assert manifest["statistics"]["total"] == 20 and manifest["statistics"]["clean"] == 10
    assert list(manifest["statistics"]["by_type"]) == list(ANOMALY_TYPES)
    assert manifest["generator_version"] == "datagen-0.2.0"
    scenarios = generate_dataset(
        42, 20, clean_ratio=Decimal("0.5"), anomaly_types=["wrong_vat", "duplicate"]
    )
    assert manifest["statistics"] == compute_statistics(scenarios).model_dump(mode="json")
    assert manifest["scenarios"] == [
        {
            "scenario_id": s.scenario_id,
            "is_clean": s.is_clean,
            "anomaly_types": [label.type for label in s.anomalies],
        }
        for s in scenarios
    ]
    for scenario in scenarios:
        prior = out / scenario.scenario_id / "prior_invoice_1.json"
        assert prior.exists() == bool(scenario.prior_invoices)
        saved = Scenario.model_validate_json(
            (out / scenario.scenario_id / "scenario.json").read_bytes()
        )
        assert saved == scenario


def test_cli_default_manifest_and_determinism(tmp_path: Path) -> None:
    """Default options give a 30 % clean ratio, and two runs write identical trees."""
    for name in ("a", "b"):
        assert main(["--count", "20", "--output", str(tmp_path / name)]) == 0
    assert _tree(tmp_path / "a") == _tree(tmp_path / "b")
    manifest = json.loads((tmp_path / "a" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["clean_ratio"] == "0.30"
    assert manifest["statistics"]["clean"] == 6 and manifest["statistics"]["anomalous"] == 14
    assert main(["--count", "20", "--seed", "43", "--output", str(tmp_path / "c")]) == 0
    assert _tree(tmp_path / "a") != _tree(tmp_path / "c")


def test_prior_invoice_file_is_written(tmp_path: Path) -> None:
    """A duplicate case gets ``prior_invoice_1.json`` next to the other documents."""
    scenario = generate_scenario(42, 3, "duplicate")
    write_dataset([scenario], tmp_path / "out")
    saved = tmp_path / "out" / scenario.scenario_id / "prior_invoice_1.json"
    prior = ExtractedDocument.model_validate_json(saved.read_text("utf-8"))
    assert prior == scenario.prior_invoices[0]
