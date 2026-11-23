"""Tests of the SROIE adapter on invented receipts (images generated, nothing real)."""

import shutil
from decimal import Decimal
from pathlib import Path

import pytest
from PIL import Image

from omniaudit.datasets.adapters.sroie import (
    SROIE_FIELD_MAPPING,
    SROIE_SPLIT_SEED,
    AdapterError,
    convert_sroie,
)
from omniaudit.datasets.groundtruth import KEY_FIELD_PATHS

FIXTURES = Path(__file__).parent / "fixtures" / "datasets" / "sroie" / "data"
IMAGE_SIZE = (100, 200)


def make_sroie(root: Path, images: tuple[str, ...] = ("000", "001", "002", "003")) -> Path:
    """Build ``<root>/sroie`` in the SROIE layout from the fixtures; return the dataset folder."""
    dataset = root / "sroie"
    data = dataset / "extracted" / "ARCHIVE" / "data"
    shutil.copytree(FIXTURES, data)
    (data / "img").mkdir()
    for stem in images:
        Image.new("RGB", IMAGE_SIZE, "white").save(data / "img" / f"{stem}.jpg")
    first = data / "box" / "000.csv"
    first.write_bytes(b"\xef\xbb\xbf" + first.read_bytes())
    return dataset


@pytest.fixture
def dataset(tmp_path: Path) -> Path:
    return make_sroie(tmp_path)


def convert(dataset: Path, **kwargs):
    return convert_sroie(dataset, dataset_version="v-test", registry_version="r-test", **kwargs)


def test_documents_are_sorted_and_incomplete_stem_is_reported(dataset: Path) -> None:
    documents, manifest = convert(dataset)
    assert [document.doc_id for document in documents] == ["000", "001", "002", "003"]
    assert manifest.incomplete_documents == ["004"]
    assert manifest.document_count == 4
    assert "004" not in {doc_id for ids in manifest.splits.values() for doc_id in ids}
    first = documents[0]
    assert (first.dataset, first.dataset_version, first.language) == ("sroie", "v-test", "en")
    assert first.split_origin == "seeded"
    assert first.image == "extracted/ARCHIVE/data/img/000.jpg"
    assert (first.image_width, first.image_height) == IMAGE_SIZE
    assert first.line_items == []


def test_words_bom_commas_and_envelope(dataset: Path) -> None:
    first = convert(dataset)[0][0]
    assert [(w.text, w.bbox) for w in first.words] == [
        ("TEST SHOP SDN BHD", (10, 20, 60, 30)),
        ("ITEM A, LARGE,2.00", (10, 40, 90, 52)),
    ]
    assert first.warnings == []


def test_malformed_lines_clamping_and_widening(dataset: Path) -> None:
    second = convert(dataset)[0][1]
    assert [(w.text, w.bbox) for w in second.words] == [
        ("HELLO", (5, 5, 50, 15)),
        ("LEFT EDGE", (0, 10, 30, 20)),
        ("RIGHT EDGE", (90, 100, 100, 120)),
        ("THIN", (20, 30, 21, 40)),
        ("BOTTOM", (10, 199, 40, 200)),
    ]
    assert second.warnings == [
        "ligne 2 ignorée : moins de 9 champs",
        "ligne 3 ignorée : coordonnée non entière",
        "ligne 4 ignorée : texte vide",
        "clé inconnue ignorée : tax",
    ]


def test_fields_mapping_and_statuses(dataset: Path) -> None:
    documents, manifest = convert(dataset)
    first, second, third, fourth = documents
    assert set(first.fields) == set(KEY_FIELD_PATHS)
    assert first.fields["supplier.name"].value == "TEST SHOP SDN BHD"
    assert first.fields["supplier.address"].value == "1 JALAN CONTOH, 00000 KOTA"
    assert first.fields["invoice_date"].value == "2018-12-25"
    assert first.fields["totals.total_incl_tax"].value == "9.00"
    for path in KEY_FIELD_PATHS:
        if path not in SROIE_FIELD_MAPPING:
            assert first.fields[path].status == "not_annotated"
            assert first.fields[path].value is None
    assert first.fields["currency"].status == "not_annotated"
    assert second.fields["supplier.name"].value == "Shop Two"
    assert second.fields["supplier.address"].status == "missing"
    assert second.fields["invoice_date"].value == "2018-03-03"
    assert second.fields["totals.total_incl_tax"].value == "1234.50"
    assert third.fields["invoice_date"].status == "invalid"
    assert third.fields["invoice_date"].raw_text == "31/02/2018"
    assert third.fields["totals.total_incl_tax"].status == "invalid"
    assert fourth.fields["invoice_date"].value == "2018-03-01"
    assert fourth.fields["totals.total_incl_tax"].value == "9.50"
    assert manifest.field_mapping["supplier.name"] == "company"
    assert manifest.field_mapping["totals.total_incl_tax"] == "total"
    assert manifest.field_mapping["currency"] == "non annoté"
    assert set(manifest.field_mapping) == set(KEY_FIELD_PATHS)
    assert manifest.warning_count == 4
    assert manifest.registry_version == "r-test"


def test_missing_folder_raises_adapter_error(tmp_path: Path) -> None:
    with pytest.raises(AdapterError, match="fetch sroie"):
        convert(tmp_path / "sroie")
    (tmp_path / "sroie" / "extracted" / "A" / "data" / "img").mkdir(parents=True)
    with pytest.raises(AdapterError, match="fetch sroie"):
        convert(tmp_path / "sroie")


def test_two_data_folders_are_ambiguous(dataset: Path) -> None:
    shutil.copytree(dataset / "extracted" / "ARCHIVE", dataset / "extracted" / "OTHER")
    with pytest.raises(AdapterError, match="Plusieurs"):
        convert(dataset)


def test_unreadable_annotation_raises(dataset: Path) -> None:
    key = next((dataset / "extracted").rglob("key")) / "000.json"
    key.write_text("{not json", encoding="utf-8")
    with pytest.raises(AdapterError, match="000"):
        convert(dataset)


def test_non_text_annotation_is_invalid(dataset: Path) -> None:
    key = next((dataset / "extracted").rglob("key")) / "000.json"
    key.write_text('{"company": 12, "total": "1.00"}', encoding="utf-8")
    document = convert(dataset)[0][0]
    assert document.fields["supplier.name"].status == "invalid"
    assert document.fields["supplier.address"].status == "missing"


def make_many(root: Path, count: int) -> Path:
    """A dataset with ``count`` tiny complete receipts."""
    dataset = root / "sroie"
    data = dataset / "extracted" / "A" / "data"
    for side in ("img", "box", "key"):
        (data / side).mkdir(parents=True)
    for number in range(count):
        stem = f"{number:03d}"
        Image.new("RGB", (10, 10)).save(data / "img" / f"{stem}.jpg")
        (data / "box" / f"{stem}.csv").write_text("1,1,5,1,5,5,1,5,W\n", encoding="utf-8")
        (data / "key" / f"{stem}.json").write_text("{}", encoding="utf-8")
    return dataset


def test_split_is_deterministic_disjoint_and_complete(tmp_path: Path) -> None:
    dataset = make_many(tmp_path, 20)
    docs_a, manifest_a = convert(dataset)
    docs_b, manifest_b = convert(dataset)
    assert manifest_a == manifest_b
    assert manifest_a.model_dump_json() == manifest_b.model_dump_json()
    dev, test = set(manifest_a.splits["dev"]), set(manifest_a.splits["test"])
    assert dev.isdisjoint(test)
    assert dev | test == {document.doc_id for document in docs_a}
    assert len(test) == 4
    assert manifest_a.splits["test"] == sorted(manifest_a.splits["test"])
    assert {d.doc_id: d.split for d in docs_a} == {d.doc_id: d.split for d in docs_b}
    assert {d.doc_id for d in docs_a if d.split == "test"} == test
    assert (manifest_a.split_seed, manifest_a.split_ratio_test) == (SROIE_SPLIT_SEED, "0.20")


def test_split_changes_with_the_seed(tmp_path: Path) -> None:
    dataset = make_many(tmp_path, 20)
    seeds = [convert(dataset, seed=seed)[1].splits["test"] for seed in (1, 2, 3)]
    assert len({tuple(ids) for ids in seeds}) > 1
    assert convert(dataset, seed=7)[1].split_seed == 7


def test_test_size_rounds_half_up(tmp_path: Path) -> None:
    dataset = make_many(tmp_path, 10)
    assert len(convert(dataset, test_ratio=Decimal("0.25"))[1].splits["test"]) == 3
    assert len(convert(dataset, test_ratio=Decimal("0.24"))[1].splits["test"]) == 2
    assert len(convert(dataset, test_ratio=Decimal("0"))[1].splits["test"]) == 0
