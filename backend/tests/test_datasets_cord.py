"""Tests of the CORD v2 adapter on tiny parquet files generated here (invented receipts)."""

import json
from io import BytesIO
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from PIL import Image

from omniaudit.datasets.adapters.cord import (
    CORD_FIELD_MAPPING,
    CORD_FILES,
    CORD_LINE_MAPPING,
    AdapterError,
    convert_cord,
    read_cord_image,
)
from omniaudit.datasets.groundtruth import KEY_FIELD_PATHS

SIZE = (100, 200)
_SCHEMA = pa.schema(
    [
        ("image", pa.struct([("bytes", pa.binary()), ("path", pa.string())])),
        ("ground_truth", pa.string()),
    ]
)


def quad(x0: int, y0: int, x1: int, y1: int) -> dict[str, int]:
    """A rectangular CORD quad."""
    return {"x1": x0, "y1": y0, "x2": x1, "y2": y0, "x3": x1, "y3": y1, "x4": x0, "y4": y1}


def word(text: str, box: tuple[int, int, int, int] = (10, 10, 40, 20)) -> dict[str, Any]:
    """A CORD word."""
    return {"quad": quad(*box), "text": text, "is_key": 0, "row_id": 1}


def truth(
    split: str,
    image_id: int,
    gt_parse: dict[str, Any] | None = None,
    words: list[dict[str, Any]] | None = None,
    size: tuple[int, int] = SIZE,
    lines: list[list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """An invented ``ground_truth`` object."""
    groups = lines if lines is not None else [words if words is not None else [word("HELLO")]]
    return {
        "gt_parse": gt_parse if gt_parse is not None else {},
        "meta": {
            "split": split,
            "image_id": image_id,
            "image_size": {"width": size[0], "height": size[1]},
        },
        "valid_line": [{"category": "menu.nm", "group_id": 1, "words": group} for group in groups],
    }


def png(size: tuple[int, int] = SIZE) -> bytes:
    """A tiny PNG of the given size."""
    buffer = BytesIO()
    Image.new("RGB", size, "white").save(buffer, format="PNG")
    return buffer.getvalue()


def write_parquet(path: Path, rows: list[tuple[bytes | None, str]]) -> None:
    """Write one parquet file of ``(image bytes, ground_truth text)`` rows."""
    table = pa.table(
        {
            "image": [{"bytes": content, "path": None} for content, _ in rows],
            "ground_truth": [text for _, text in rows],
        },
        schema=_SCHEMA,
    )
    pq.write_table(table, path, row_group_size=2)


def make_cord(
    root: Path,
    overrides: dict[str, list[tuple[bytes | None, str]]] | None = None,
) -> Path:
    """Build ``<root>/cord_v2`` with the six official file names; return the dataset folder."""
    dataset = root / "cord_v2"
    dataset.mkdir(parents=True)
    names = {
        "train-00000-of-00004.parquet": ("train", 0),
        "train-00001-of-00004.parquet": ("train", 1),
        "train-00002-of-00004.parquet": ("train", 2),
        "train-00003-of-00004.parquet": ("train", 3),
        "validation-00000-of-00001.parquet": ("valid", 0),
        "test-00000-of-00001.parquet": ("test", 0),
    }
    for name in CORD_FILES:
        split, image_id = names[name]
        rows = [(png(), json.dumps(truth(split, image_id)))]
        write_parquet(dataset / name, (overrides or {}).get(name, rows))
    return dataset


def convert(dataset: Path):
    return convert_cord(dataset, dataset_version="v-test", registry_version="r-test")


def one(tmp_path: Path, document: dict[str, Any], size: tuple[int, int] = SIZE) -> Any:
    """Convert a dataset whose first train file holds ``document``; return its document."""
    first = "train-00000-of-00004.parquet"
    dataset = make_cord(tmp_path, {first: [(png(size), json.dumps(document))]})
    documents, _ = convert(dataset)
    return next(d for d in documents if d.doc_id == "train-0000")


def test_official_splits_doc_ids_and_manifest(tmp_path: Path) -> None:
    documents, manifest = convert(make_cord(tmp_path))
    assert [d.doc_id for d in documents] == [
        "test-0000",
        "train-0000",
        "train-0001",
        "train-0002",
        "train-0003",
        "validation-0000",
    ]
    by_id = {d.doc_id: d for d in documents}
    assert by_id["validation-0000"].split == "validation"
    assert {d.split_origin for d in documents} == {"official"}
    assert {d.language for d in documents} == {"id"}
    assert {d.dataset for d in documents} == {"cord_v2"}
    assert manifest.split_seed is None and manifest.split_ratio_test is None
    assert manifest.splits == {
        "test": ["test-0000"],
        "train": ["train-0000", "train-0001", "train-0002", "train-0003"],
        "validation": ["validation-0000"],
    }
    assert manifest.document_count == 6
    assert manifest.adapter_version == "1.0.0"
    assert (manifest.dataset_version, manifest.registry_version) == ("v-test", "r-test")
    assert manifest.incomplete_documents == []


def test_field_mapping_in_manifest(tmp_path: Path) -> None:
    _, manifest = convert(make_cord(tmp_path))
    assert set(manifest.field_mapping) == set(KEY_FIELD_PATHS) and len(manifest.field_mapping) == 12
    for path in KEY_FIELD_PATHS:
        assert manifest.field_mapping[path] == CORD_FIELD_MAPPING.get(path, "non annoté")
    assert manifest.field_mapping["totals.subtotal"] == "sub_total.subtotal_price"
    assert manifest.field_mapping["totals.tax_total"] == "sub_total.tax_price"
    assert manifest.field_mapping["totals.total_incl_tax"] == "total.total_price"
    assert CORD_LINE_MAPPING == {
        "description": "nm",
        "quantity": "cnt",
        "unit_price": "unitprice",
        "line_total": "price",
    }


def test_conversion_is_deterministic(tmp_path: Path) -> None:
    dataset = make_cord(tmp_path)
    docs_a, manifest_a = convert(dataset)
    docs_b, manifest_b = convert(dataset)
    assert manifest_a.model_dump_json() == manifest_b.model_dump_json()
    assert [d.model_dump_json() for d in docs_a] == [d.model_dump_json() for d in docs_b]


def test_image_reference_and_round_trip(tmp_path: Path) -> None:
    first = "train-00002-of-00004.parquet"
    other = Image.new("RGB", (30, 40), "black")
    buffer = BytesIO()
    other.save(buffer, format="PNG")
    rows = [
        (png(), json.dumps(truth("train", 20))),
        (png(), json.dumps(truth("train", 21))),
        (buffer.getvalue(), json.dumps(truth("train", 22, size=(30, 40)))),
    ]
    dataset = make_cord(tmp_path, {first: rows})
    documents, _ = convert(dataset)
    by_id = {d.doc_id: d for d in documents}
    assert by_id["train-0022"].image == f"{first}#row=2"
    assert (by_id["train-0022"].image_width, by_id["train-0022"].image_height) == (30, 40)
    content = read_cord_image(dataset, by_id["train-0022"].image)
    assert content == buffer.getvalue()
    with Image.open(BytesIO(content)) as image:
        assert image.size == (30, 40)
    assert read_cord_image(dataset, f"{first}#row=0") == png()


@pytest.mark.parametrize(
    "reference",
    [
        "",
        "train-00000-of-00004.parquet",
        "train-00000-of-00004.parquet#row=-1",
        "train-00000-of-00004.parquet#row=01",
        "train-00000-of-00004.parquet#row=x",
        "../train-00000-of-00004.parquet#row=0",
        "other.parquet#row=0",
        "train-00000-of-00004.parquet#row=5",
    ],
)
def test_bad_image_reference_raises(tmp_path: Path, reference: str) -> None:
    dataset = make_cord(tmp_path)
    with pytest.raises(AdapterError):
        read_cord_image(dataset, reference)


def test_image_reference_to_a_missing_file_raises(tmp_path: Path) -> None:
    dataset = make_cord(tmp_path)
    (dataset / "test-00000-of-00001.parquet").unlink()
    with pytest.raises(AdapterError, match="fetch cord_v2"):
        read_cord_image(dataset, "test-00000-of-00001.parquet#row=0")


def test_image_size_comes_from_the_header_and_mismatch_is_reported(tmp_path: Path) -> None:
    document = truth("train", 0, size=(50, 60))
    result = one(tmp_path, document, size=(100, 200))
    assert (result.image_width, result.image_height) == (100, 200)
    assert len(result.warnings) == 1
    assert "taille d'image annotée" in result.warnings[0] and "100x200" in result.warnings[0]
    clean = one(tmp_path / "again", truth("train", 0), size=SIZE)
    assert clean.warnings == []


def test_words_envelope_clamping_widening_and_skipped(tmp_path: Path) -> None:
    skew = {
        "quad": {"x1": 12, "y1": 10, "x2": 52, "y2": 14, "x3": 50, "y3": 30, "x4": 10, "y4": 28},
        "text": " SKEW ",
    }
    words = [
        skew,
        word("OUT", (-5, 150, 130, 260)),
        word("THIN", (20, 30, 20, 30)),
        word("EDGE", (100, 200, 100, 200)),
        word("   "),
        {"quad": {**quad(1, 1, 5, 5), "x2": "abc"}, "text": "BAD"},
        {"text": "NOQUAD"},
        word("LAST"),
    ]
    result = one(tmp_path, truth("train", 0, words=words))
    assert [(w.text, w.bbox) for w in result.words] == [
        ("SKEW", (10, 10, 52, 30)),
        ("OUT", (0, 150, 100, 200)),
        ("THIN", (20, 30, 21, 31)),
        ("EDGE", (99, 199, 100, 200)),
        ("LAST", (10, 10, 40, 20)),
    ]
    assert result.warnings[0] == "mot ignoré (ligne 1) : texte vide"
    assert result.warnings[1].startswith("mot ignoré (ligne 1) : coordonnée non entière")
    assert result.warnings[2].startswith("mot ignoré (ligne 1) : coordonnée non entière")
    assert len(result.warnings) == 3


def test_words_follow_file_order_across_lines(tmp_path: Path) -> None:
    lines = [[word("A"), word("B")], [word("C")]]
    result = one(tmp_path, truth("train", 0, lines=lines))
    assert [w.text for w in result.words] == ["A", "B", "C"]


def test_key_fields_mapping_and_statuses(tmp_path: Path) -> None:
    gt = {
        "sub_total": {"subtotal_price": "9.999,50", "tax_price": "Rp 1.000"},
        "total": {"total_price": "11,000", "cashprice": "20,000"},
    }
    result = one(tmp_path, truth("train", 0, gt_parse=gt))
    fields = result.fields
    assert set(fields) == set(KEY_FIELD_PATHS)
    assert (fields["totals.subtotal"].status, fields["totals.subtotal"].value) == ("ok", "9999.50")
    assert fields["totals.subtotal"].raw_text == "9.999,50"
    assert fields["totals.tax_total"].value == "1000"
    assert fields["totals.total_incl_tax"].value == "11000"
    for path in KEY_FIELD_PATHS:
        if path not in CORD_FIELD_MAPPING:
            assert fields[path].status == "not_annotated" and fields[path].value is None
    assert fields["currency"].status == "not_annotated"
    assert fields["invoice_date"].status == "not_annotated"
    assert fields["supplier.name"].status == "not_annotated"
    assert fields["totals.total_excl_tax"].status == "not_annotated"
    assert result.warnings == []


def test_absent_section_key_or_empty_string_is_missing(tmp_path: Path) -> None:
    gt = {"total": {"total_price": "  ", "cashprice": "1"}}
    fields = one(tmp_path, truth("train", 0, gt_parse=gt)).fields
    assert fields["totals.subtotal"].status == "missing"
    assert fields["totals.tax_total"].status == "missing"
    assert fields["totals.total_incl_tax"].status == "missing"


def test_invalid_amount_keeps_raw_text(tmp_path: Path) -> None:
    gt = {"sub_total": {"tax_price": "-"}, "total": {"total_price": "1,00,000"}}
    fields = one(tmp_path, truth("train", 0, gt_parse=gt)).fields
    assert fields["totals.tax_total"].status == "invalid"
    assert fields["totals.tax_total"].raw_text == "-" and fields["totals.tax_total"].warning
    assert fields["totals.total_incl_tax"].status == "invalid"


def test_list_value_equal_is_ok_with_warning(tmp_path: Path) -> None:
    gt = {"total": {"total_price": ["11,000", "Rp 11.000"]}}
    result = one(tmp_path, truth("train", 0, gt_parse=gt))
    field = result.fields["totals.total_incl_tax"]
    assert (field.status, field.value) == ("ok", "11000")
    assert field.raw_text == "11,000 | Rp 11.000"
    assert result.warnings == [
        "totals.total_incl_tax : plusieurs valeurs annotées, identiques après normalisation"
    ]


def test_list_value_different_is_invalid(tmp_path: Path) -> None:
    gt = {"total": {"total_price": ["11,000", "12,000"]}}
    field = one(tmp_path, truth("train", 0, gt_parse=gt)).fields["totals.total_incl_tax"]
    assert field.status == "invalid" and field.value is None
    assert field.raw_text == "11,000 | 12,000"
    assert field.warning == "plusieurs valeurs annotées"


def test_sub_total_as_list_of_dicts(tmp_path: Path) -> None:
    gt = {"sub_total": [{"subtotal_price": "5,000"}, {"subtotal_price": "5.000", "tax_price": "1"}]}
    result = one(tmp_path, truth("train", 0, gt_parse=gt))
    assert result.fields["totals.subtotal"].value == "5000"
    assert result.fields["totals.subtotal"].raw_text == "5,000 | 5.000"
    assert result.fields["totals.tax_total"].value == "1"
    assert len(result.warnings) == 2


def test_sub_total_singleton_list_keeps_list_semantics(tmp_path: Path) -> None:
    gt = {"sub_total": [{"subtotal_price": "5,000"}]}
    result = one(tmp_path, truth("train", 0, gt_parse=gt))
    field = result.fields["totals.subtotal"]
    assert (field.status, field.value) == ("ok", "5000")
    assert len(result.warnings) == 1


def test_list_equal_numbers_with_different_precision_are_ok(tmp_path: Path) -> None:
    gt = {"menu": [{"nm": "A", "cnt": ["1", "1.00"], "price": ["5,000", "5,000.00"]}]}
    line = one(tmp_path, truth("train", 0, gt_parse=gt)).line_items[0]
    assert (line.quantity.status, line.quantity.value) == ("ok", "1")
    assert line.quantity.raw_text == "1 | 1.00"
    assert (line.line_total.status, line.line_total.value) == ("ok", "5000")


def test_list_different_numbers_are_invalid(tmp_path: Path) -> None:
    gt = {"menu": [{"nm": "A", "cnt": ["1", "1.50"], "price": "1"}]}
    line = one(tmp_path, truth("train", 0, gt_parse=gt)).line_items[0]
    assert line.quantity.status == "invalid"


def test_list_descriptions_compare_as_text(tmp_path: Path) -> None:
    gt = {"menu": [{"nm": ["001", "1"], "price": "1"}, {"nm": ["Tea", "Tea"], "price": "1"}]}
    first, second = one(tmp_path, truth("train", 0, gt_parse=gt)).line_items
    assert first.description.status == "invalid" and first.description.value is None
    assert first.description.raw_text == "001 | 1"
    assert (second.description.status, second.description.value) == ("ok", "Tea")


@pytest.mark.parametrize("bad_split", [[], {}, 3, None])
def test_malformed_split_type_is_adapter_error(tmp_path: Path, bad_split: object) -> None:
    record = truth("train", 0)
    record["meta"]["split"] = bad_split
    with pytest.raises(AdapterError, match="Partition inconnue"):
        one(tmp_path, record)


def test_other_types_are_invalid(tmp_path: Path) -> None:
    gt = {"sub_total": {"subtotal_price": 5000, "tax_price": {"a": "1"}}, "total": "9"}
    fields = one(tmp_path, truth("train", 0, gt_parse=gt)).fields
    assert fields["totals.subtotal"].status == "invalid"
    assert fields["totals.subtotal"].raw_text == "5000"
    assert fields["totals.tax_total"].status == "invalid"
    assert fields["totals.total_incl_tax"].status == "invalid"
    assert all(fields[p].warning for p in CORD_FIELD_MAPPING)


MENU = [
    {"nm": "ITEM  A", "cnt": "2x", "unitprice": "@5,000", "price": "10,000"},
    {"nm": "ITEM B", "cnt": "1", "price": "Rp 7.500"},
    {"nm": "ITEM C", "cnt": "abc", "unitprice": "-", "price": "(9)"},
]


def test_line_items_from_a_list(tmp_path: Path) -> None:
    result = one(tmp_path, truth("train", 0, gt_parse={"menu": MENU}))
    first, second, third = result.line_items
    assert [line.line_number for line in result.line_items] == [1, 2, 3]
    assert first.description.value == "ITEM A" and first.description.raw_text == "ITEM  A"
    assert first.quantity.value == "2"
    assert first.unit_price.value == "5000"
    assert first.line_total.value == "10000"
    assert second.unit_price.status == "missing"
    assert second.line_total.value == "7500"
    assert third.quantity.status == "invalid"
    assert third.unit_price.status == "invalid"
    assert third.line_total.status == "invalid"
    assert result.warnings == []


def test_line_items_from_a_single_dict(tmp_path: Path) -> None:
    result = one(tmp_path, truth("train", 0, gt_parse={"menu": MENU[0]}))
    assert len(result.line_items) == 1
    assert result.line_items[0].line_number == 1
    assert result.line_items[0].line_total.value == "10000"


def test_no_menu_gives_no_line_items(tmp_path: Path) -> None:
    assert one(tmp_path, truth("train", 0, gt_parse={})).line_items == []


def test_line_value_list_and_other_types(tmp_path: Path) -> None:
    menu = [{"nm": ["A", "A"], "cnt": ["1", "2"], "price": 5}]
    result = one(tmp_path, truth("train", 0, gt_parse={"menu": menu}))
    line = result.line_items[0]
    assert (line.description.status, line.description.value) == ("ok", "A")
    assert line.quantity.status == "invalid"
    assert line.line_total.status == "invalid"
    assert result.warnings == [
        "line_items[1].description : plusieurs valeurs annotées, identiques après normalisation"
    ]


def test_sub_items_discounts_and_void_menu_are_counted_once(tmp_path: Path) -> None:
    menu = [
        {"nm": "A", "price": "1", "sub": {"nm": "x"}, "discountprice": "-1"},
        {"nm": "B", "price": "2", "sub": [{"nm": "y"}, {"nm": "z"}], "discountprice": "-2"},
        {"nm": "C", "price": "3", "sub": [], "num": "9", "etc": "k", "vatyn": "Y"},
    ]
    gt = {"menu": menu, "void_menu": [{"nm": "V1"}, {"nm": "V2"}]}
    result = one(tmp_path, truth("train", 0, gt_parse=gt))
    assert result.warnings == [
        "3 sous-article(s) menu.sub non convertis",
        "2 remise(s) menu.discountprice non convertie(s)",
        "2 élément(s) void_menu non convertis",
    ]
    assert len(result.line_items) == 3


def test_missing_file_raises(tmp_path: Path) -> None:
    dataset = make_cord(tmp_path)
    (dataset / "test-00000-of-00001.parquet").unlink()
    with pytest.raises(AdapterError) as error:
        convert(dataset)
    assert "test-00000-of-00001.parquet" in str(error.value)
    assert "fetch cord_v2" in str(error.value)
    with pytest.raises(AdapterError, match="fetch cord_v2"):
        convert(tmp_path / "absent")


def test_bad_json_row_names_file_and_row(tmp_path: Path) -> None:
    name = "train-00001-of-00004.parquet"
    rows = [(png(), json.dumps(truth("train", 10))), (png(), "{not json")]
    with pytest.raises(AdapterError) as error:
        convert(make_cord(tmp_path, {name: rows}))
    assert name in str(error.value) and "ligne 1" in str(error.value)


def test_unexpected_structure_raises(tmp_path: Path) -> None:
    name = "train-00000-of-00004.parquet"
    for number, bad in enumerate(
        ('["x"]', '{"meta": {}, "gt_parse": {}}', json.dumps({"meta": 1, "gt_parse": {}}))
    ):
        with pytest.raises(AdapterError, match=name):
            convert(make_cord(tmp_path / str(number), {name: [(png(), bad)]}))


def test_split_must_match_the_file(tmp_path: Path) -> None:
    name = "train-00000-of-00004.parquet"
    rows = [(png(), json.dumps(truth("test", 0)))]
    with pytest.raises(AdapterError, match="ne correspond pas au fichier"):
        convert(make_cord(tmp_path, {name: rows}))


def test_unknown_split_and_bad_image_id_raise(tmp_path: Path) -> None:
    name = "train-00000-of-00004.parquet"
    with pytest.raises(AdapterError, match="Partition inconnue"):
        convert(make_cord(tmp_path / "a", {name: [(png(), json.dumps(truth("dev", 0)))]}))
    bad = truth("train", 0)
    bad["meta"]["image_id"] = "x"
    with pytest.raises(AdapterError, match="image_id"):
        convert(make_cord(tmp_path / "b", {name: [(png(), json.dumps(bad))]}))


def test_duplicate_id_raises(tmp_path: Path) -> None:
    name = "train-00000-of-00004.parquet"
    rows = [(png(), json.dumps(truth("train", 5))), (png(), json.dumps(truth("train", 5)))]
    with pytest.raises(AdapterError, match="en double"):
        convert(make_cord(tmp_path, {name: rows}))


def test_duplicate_id_across_files_raises(tmp_path: Path) -> None:
    rows = [(png(), json.dumps(truth("train", 0)))]
    with pytest.raises(AdapterError, match="en double"):
        convert(make_cord(tmp_path, {"train-00001-of-00004.parquet": rows}))


def test_missing_image_or_unreadable_image_raises(tmp_path: Path) -> None:
    name = "train-00000-of-00004.parquet"
    text = json.dumps(truth("train", 0))
    with pytest.raises(AdapterError, match="Image absente"):
        convert(make_cord(tmp_path / "a", {name: [(None, text)]}))
    with pytest.raises(AdapterError, match="Image illisible"):
        convert(make_cord(tmp_path / "b", {name: [(b"not an image", text)]}))


def test_unexpected_schema_and_corrupt_file_raise(tmp_path: Path) -> None:
    dataset = make_cord(tmp_path)
    pq.write_table(pa.table({"other": [1]}), dataset / "test-00000-of-00001.parquet")
    with pytest.raises(AdapterError, match="Schéma parquet inattendu"):
        convert(dataset)
    (dataset / "test-00000-of-00001.parquet").write_bytes(b"not parquet")
    with pytest.raises(AdapterError, match="illisible"):
        convert(dataset)
