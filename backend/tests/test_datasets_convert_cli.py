"""Tests of the ``convert`` and ``stats`` commands (``main(argv)``, no network)."""

import json
import os
import urllib.request
from pathlib import Path
from typing import Any

import pytest
from test_datasets_cord import make_cord, png, truth, write_parquet
from test_datasets_sroie import make_sroie

from omniaudit.datasets.adapters.output import read_converted, write_converted
from omniaudit.datasets.adapters.sroie import convert_sroie
from omniaudit.datasets.cli import main

Capture = pytest.CaptureFixture[str]


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any real ``urlopen`` fails the test."""

    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("accès réseau interdit")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)


@pytest.fixture
def folders(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "raw"
    make_sroie(root)
    return root, tmp_path / "out"


def run(args: list[str], root: Path, out: Path) -> int:
    return main([*args, "--root", str(root), "--out", str(out)])


def snapshot(folder: Path) -> dict[str, bytes]:
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }


def test_convert_writes_manifest_and_documents(folders: tuple[Path, Path], capsys: Capture) -> None:
    root, out = folders
    assert run(["convert", "sroie"], root, out) == 0
    text = capsys.readouterr().out
    assert "sroie : 4 document(s)" in text
    assert "partition dev" in text and "partition test" in text
    folder = out / "sroie"
    names = sorted(path.name for path in (folder / "documents").iterdir())
    assert names == ["000.json", "001.json", "002.json", "003.json"]
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["document_count"] == 4
    assert manifest["incomplete_documents"] == ["004"]
    assert manifest["split_seed"] == 20261123
    raw = (folder / "documents" / "000.json").read_bytes()
    assert raw.endswith(b"\n") and b"\r" not in raw
    assert json.loads(raw)["fields"]["totals.total_incl_tax"]["value"] == "9.00"
    assert not list(out.glob("*.tmp")) and not list(out.glob("*.old"))


def test_second_run_removes_stale_files_and_is_byte_identical(folders: tuple[Path, Path]) -> None:
    root, out = folders
    assert run(["convert", "sroie"], root, out) == 0
    first = snapshot(out / "sroie")
    (out / "sroie" / "documents" / "stale.json").write_text("{}", encoding="utf-8")
    (out / "sroie" / "leftover.txt").write_text("x", encoding="utf-8")
    assert run(["convert", "sroie"], root, out) == 0
    assert snapshot(out / "sroie") == first


def test_unknown_adapter_exits_2(folders: tuple[Path, Path], capsys: Capture) -> None:
    root, out = folders
    assert run(["convert", "funsd"], root, out) == 2
    message = "Aucun adaptateur pour funsd (prévu : T-D3, T-D4, T-D5)."
    assert message in capsys.readouterr().err
    assert not out.exists()
    assert run(["convert", "no_such_dataset"], root, out) == 2


def test_convert_without_local_data_exits_1(tmp_path: Path, capsys: Capture) -> None:
    assert run(["convert", "sroie"], tmp_path / "raw", tmp_path / "out") == 1
    assert "fetch sroie" in capsys.readouterr().err


def test_stats_text(folders: tuple[Path, Path], capsys: Capture) -> None:
    root, out = folders
    run(["convert", "sroie"], root, out)
    capsys.readouterr()
    assert run(["stats", "sroie"], root, out) == 0
    text = capsys.readouterr().out
    assert "4 document(s)" in text
    assert "documents incomplets (ignorés) : 1 (004)" in text
    assert "mots par document : min 1, médiane 1, max 5" in text
    for path in ("invoice_number", "supplier.address", "currency", "totals.total_incl_tax"):
        assert path in text


def test_stats_json(folders: tuple[Path, Path], capsys: Capture) -> None:
    root, out = folders
    run(["convert", "sroie"], root, out)
    capsys.readouterr()
    assert run(["stats", "sroie", "--json"], root, out) == 0
    stats = json.loads(capsys.readouterr().out)["sroie"]
    splits = list(stats["documents_per_split"])
    assert stats["document_count"] == 4
    assert stats["words_per_document"] == {"min": 1, "median": 1, "max": 5}
    assert sum(stats["documents_per_split"].values()) == 4

    def total(path: str, status: str) -> int:
        return sum(stats["fields"][path][split][status] for split in splits)

    assert (total("supplier.address", "ok"), total("supplier.address", "missing")) == (3, 1)
    assert total("invoice_date", "invalid") == 1
    assert total("totals.total_incl_tax", "invalid") == 1
    assert total("currency", "not_annotated") == 4
    assert stats["incomplete_documents"] == ["004"]


def test_stats_before_convert_exits_1(folders: tuple[Path, Path], capsys: Capture) -> None:
    root, out = folders
    assert run(["stats", "sroie"], root, out) == 1
    assert "convert sroie" in capsys.readouterr().err


def test_writer_restores_previous_output_when_the_swap_fails(
    folders: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, out = folders
    assert run(["convert", "sroie"], root, out) == 0
    first = snapshot(out / "sroie")
    documents, manifest = convert_sroie(
        root / "sroie", dataset_version="v-test", registry_version="r-test"
    )
    real_replace = os.replace

    def fail_on_staging(src: Any, dst: Any) -> None:
        if str(src).endswith(".tmp"):
            raise OSError("échec simulé")
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", fail_on_staging)
    with pytest.raises(OSError):
        write_converted(out, documents, manifest)
    monkeypatch.setattr(os, "replace", real_replace)
    assert snapshot(out / "sroie") == first


def test_writer_recovers_an_interrupted_swap_on_restart(folders: tuple[Path, Path]) -> None:
    root, out = folders
    assert run(["convert", "sroie"], root, out) == 0
    first = snapshot(out / "sroie")
    # Interruption between the two renames: only the ``.old`` folder remains.
    os.replace(out / "sroie", out / "sroie.old")
    documents, manifest = convert_sroie(
        root / "sroie", dataset_version="v-test", registry_version="r-test"
    )
    write_converted(out, documents, manifest)
    assert sorted(snapshot(out / "sroie")) == sorted(first)
    assert not (out / "sroie.old").exists() and not (out / "sroie.tmp").exists()


def test_reader_falls_back_to_the_previous_tree_during_a_swap(folders: tuple[Path, Path]) -> None:
    root, out = folders
    assert run(["convert", "sroie"], root, out) == 0
    expected = read_converted(out, "sroie")
    os.replace(out / "sroie", out / "sroie.old")
    assert read_converted(out, "sroie") == expected


LINE_COLUMNS = ("description", "quantity", "unit_price", "line_total")


@pytest.fixture
def cord_folders(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "raw"
    gt_parse = {
        "menu": [
            {"nm": "A", "cnt": "1", "unitprice": "5,000", "price": "5,000"},
            {"nm": "B", "cnt": "2x", "price": "(9)"},
        ],
        "total": {"total_price": "10,000"},
    }
    rows = [(png(), json.dumps(truth("train", 0, gt_parse=gt_parse)))]
    make_cord(root, {"train-00000-of-00004.parquet": rows})
    return root, tmp_path / "out"


def test_convert_cord_writes_manifest_and_documents(
    cord_folders: tuple[Path, Path], capsys: Capture
) -> None:
    root, out = cord_folders
    assert run(["convert", "cord_v2"], root, out) == 0
    text = capsys.readouterr().out
    assert "cord_v2 : 6 document(s)" in text
    assert "partition train : 4 document(s)" in text
    assert "partition validation : 1 document(s)" in text
    folder = out / "cord_v2"
    names = sorted(path.name for path in (folder / "documents").iterdir())
    assert names == [
        "test-0000.json",
        "train-0000.json",
        "train-0001.json",
        "train-0002.json",
        "train-0003.json",
        "validation-0000.json",
    ]
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["split_seed"] is None and manifest["split_ratio_test"] is None
    assert manifest["field_mapping"]["totals.total_incl_tax"] == "total.total_price"
    document = json.loads((folder / "documents" / "train-0000.json").read_bytes())
    assert document["image"] == "train-00000-of-00004.parquet#row=0"
    assert document["fields"]["totals.total_incl_tax"]["value"] == "10000"
    assert document["line_items"][0]["unit_price"]["value"] == "5000"


def test_convert_cord_is_byte_identical_across_runs(cord_folders: tuple[Path, Path]) -> None:
    root, out = cord_folders
    assert run(["convert", "cord_v2"], root, out) == 0
    first = snapshot(out / "cord_v2")
    assert run(["convert", "cord_v2"], root, out) == 0
    assert snapshot(out / "cord_v2") == first


def test_convert_cord_with_missing_files_exits_1(tmp_path: Path, capsys: Capture) -> None:
    assert run(["convert", "cord_v2"], tmp_path / "raw", tmp_path / "out") == 1
    assert "fetch cord_v2" in capsys.readouterr().err


def test_convert_cord_with_a_bad_row_exits_1(tmp_path: Path, capsys: Capture) -> None:
    root = tmp_path / "raw"
    dataset = make_cord(root)
    write_parquet(dataset / "test-00000-of-00001.parquet", [(png(), "{broken")])
    assert run(["convert", "cord_v2"], root, tmp_path / "out") == 1
    assert "test-00000-of-00001.parquet" in capsys.readouterr().err


def test_stats_cord_text(cord_folders: tuple[Path, Path], capsys: Capture) -> None:
    root, out = cord_folders
    run(["convert", "cord_v2"], root, out)
    capsys.readouterr()
    assert run(["stats", "cord_v2"], root, out) == 0
    text = capsys.readouterr().out
    assert "6 document(s)" in text
    assert "lignes d'articles par document : min 0, médiane 0, max 2 (total 2)" in text
    for column in LINE_COLUMNS:
        assert f"    {column}" in text
    assert "    quantity" in text and "train 2 / 0 / 0 / 0" in text
    assert "    line_total" in text and "train 1 / 0 / 1 / 0" in text


def test_stats_cord_json(cord_folders: tuple[Path, Path], capsys: Capture) -> None:
    root, out = cord_folders
    run(["convert", "cord_v2"], root, out)
    capsys.readouterr()
    assert run(["stats", "cord_v2", "--json"], root, out) == 0
    stats = json.loads(capsys.readouterr().out)["cord_v2"]
    assert stats["documents_per_split"] == {"test": 1, "train": 4, "validation": 1}
    items = stats["line_items"]
    assert items["per_document"] == {"min": 0, "median": 0, "max": 2}
    assert items["total"] == 2
    assert set(items["columns"]) == set(LINE_COLUMNS)
    assert items["columns"]["description"]["train"] == {
        "ok": 2,
        "missing": 0,
        "invalid": 0,
        "not_annotated": 0,
    }
    assert items["columns"]["unit_price"]["train"] == {
        "ok": 1,
        "missing": 1,
        "invalid": 0,
        "not_annotated": 0,
    }
    assert items["columns"]["unit_price"]["test"]["ok"] == 0
    assert stats["fields"]["totals.total_incl_tax"]["train"]["ok"] == 1
    assert stats["fields"]["currency"]["train"]["not_annotated"] == 4


def test_stats_sroie_has_zero_line_item_statistics(
    folders: tuple[Path, Path], capsys: Capture
) -> None:
    root, out = folders
    run(["convert", "sroie"], root, out)
    capsys.readouterr()
    assert run(["stats", "sroie", "--json"], root, out) == 0
    items = json.loads(capsys.readouterr().out)["sroie"]["line_items"]
    assert items["per_document"] == {"min": 0, "median": 0, "max": 0}
    assert items["total"] == 0
    for column in LINE_COLUMNS:
        for counts in items["columns"][column].values():
            assert counts == {"ok": 0, "missing": 0, "invalid": 0, "not_annotated": 0}
    assert run(["stats", "sroie"], root, out) == 0
    text = capsys.readouterr().out
    assert "lignes d'articles par document : min 0, médiane 0, max 0 (total 0)" in text
