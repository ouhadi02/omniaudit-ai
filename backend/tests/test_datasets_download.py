"""Tests of the downloader: mocked HTTP, checksums, safe extraction, token (no network)."""

import hashlib
import io
import json
import os
import stat
import subprocess
import tarfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import pytest

from omniaudit.datasets import (
    ChecksumMismatchError,
    DatasetEntry,
    DownloadError,
    TokenMissingError,
    UnsafeArchiveError,
    fetch_dataset,
    verify_dataset,
)
from omniaudit.datasets.download import (
    TOKEN_MISSING_MESSAGE,
    extract_tar,
    extract_zip,
    format_size,
    local_status,
    read_token,
)

FAKE_TOKEN = "TOKEN-SECRET-0123456789"


class FakeResponse:
    """Minimal HTTP response usable as a context manager."""

    def __init__(self, data: bytes, status: int = 200) -> None:
        self._stream = io.BytesIO(data)
        self.status = status

    def read(self, size: int = -1) -> bytes:
        return self._stream.read(size)

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *_exc: object) -> None:
        return None


class FakeOpener:
    """Callable replacing ``urlopen``: serves ``content`` and records the requests."""

    def __init__(self, content: bytes = b"", error: Exception | None = None, status: int = 200):
        self.content = content
        self.error = error
        self.status = status
        self.urls: list[str] = []
        self.headers: list[dict[str, str]] = []

    def __call__(self, request: urllib.request.Request, timeout: float = 60.0) -> FakeResponse:
        self.urls.append(request.full_url)
        self.headers.append(dict(request.header_items()))
        if self.error is not None:
            raise self.error
        return FakeResponse(self.content, self.status)


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make any real HTTP call fail the test."""

    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("accès réseau réel interdit dans les tests")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)


def make_entry(
    content: bytes,
    *,
    extract: str = "none",
    filename: str = "data.bin",
    access: str = "open",
    url: str = "https://zenodo.org/records/42/files/data.bin",
    sha: str | None | bool = True,
) -> DatasetEntry:
    """A one-file dataset whose registry checksum matches ``content``."""
    checksum = hashlib.sha256(content).hexdigest() if sha is True else sha
    return DatasetEntry.model_validate(
        {
            "name": "demo",
            "title": "Démo",
            "version": "1.0",
            "homepage": "https://example.org/",
            "licence": "CC BY 4.0",
            "allowed_use": "Usage libre.",
            "citation": "Auteur, 2020.",
            "modules": ["M1"],
            "usage": "E1",
            "languages": ["en"],
            "access": access,
            "files": [
                {
                    "url": url,
                    "filename": filename,
                    "sha256": checksum,
                    "size_bytes": None if sha is None else len(content),
                    "extract": extract,
                }
            ],
        }
    )


def zip_bytes(members: dict[str, bytes]) -> bytes:
    """A zip archive with the given member names, kept verbatim."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        for name, data in members.items():
            bundle.writestr(zipfile.ZipInfo(name), data)
    return buffer.getvalue()


# --- AC2: download -------------------------------------------------------------------------


def test_download_writes_file_record_and_removes_part(tmp_path: Path) -> None:
    content = b"hello dataset" * 1000
    entry = make_entry(content)
    opener = FakeOpener(content)
    results = fetch_dataset(entry, tmp_path, registry_version="1.0.0", opener=opener)
    folder = tmp_path / "demo"
    assert (folder / "data.bin").read_bytes() == content
    assert not (folder / "data.bin.part").exists()
    assert results[0].downloaded and results[0].verified
    assert opener.headers[0]["User-agent"] == "omniaudit-datasets"
    record = json.loads((folder / ".fetch.json").read_text("utf-8"))
    assert record["registry_version"] == "1.0.0"
    assert record["dataset_version"] == "1.0"
    assert record["files"][0]["sha256"] == hashlib.sha256(content).hexdigest()
    assert record["files"][0]["size_bytes"] == len(content)
    assert "fetched" not in (folder / ".fetch.json").read_text("utf-8")
    assert local_status(entry, tmp_path) == "vérifié"
    assert [check.status for check in verify_dataset(entry, tmp_path)] == ["OK"]


def test_local_status_rehashes_and_detects_same_size_corruption(tmp_path: Path) -> None:
    content = b"0123456789" * 100
    entry = make_entry(content)
    fetch_dataset(entry, tmp_path, registry_version="1", opener=FakeOpener(content))
    assert local_status(entry, tmp_path) == "vérifié"
    target = tmp_path / "demo" / "data.bin"
    target.write_bytes(b"X" * len(content))
    assert target.stat().st_size == len(content)
    assert local_status(entry, tmp_path) == "présent"
    assert [check.status for check in verify_dataset(entry, tmp_path)] == ["ÉCART"]


def test_wrong_checksum_raises_and_leaves_no_file(tmp_path: Path) -> None:
    entry = make_entry(b"expected")
    with pytest.raises(ChecksumMismatchError) as error:
        fetch_dataset(entry, tmp_path, registry_version="1", opener=FakeOpener(b"expecteD"))
    assert error.value.expected == hashlib.sha256(b"expected").hexdigest()
    assert error.value.actual == hashlib.sha256(b"expecteD").hexdigest()
    assert sorted(path.name for path in (tmp_path / "demo").iterdir()) == []


def test_wrong_size_raises_and_leaves_no_file(tmp_path: Path) -> None:
    entry = make_entry(b"abc")
    with pytest.raises(ChecksumMismatchError, match="Taille"):
        fetch_dataset(entry, tmp_path, registry_version="1", opener=FakeOpener(b"abcdef"))
    assert list((tmp_path / "demo").iterdir()) == []


def test_matching_existing_file_is_not_downloaded_again(tmp_path: Path) -> None:
    content = b"already here"
    entry = make_entry(content)
    (tmp_path / "demo").mkdir()
    (tmp_path / "demo" / "data.bin").write_bytes(content)
    messages: list[str] = []
    opener = FakeOpener(b"should not be read")
    results = fetch_dataset(
        entry, tmp_path, registry_version="1", opener=opener, report=messages.append
    )
    assert opener.urls == []
    assert not results[0].downloaded
    assert any("déjà présent, empreinte vérifiée" in message for message in messages)


def test_mismatching_existing_file_needs_force(tmp_path: Path) -> None:
    content = b"good content"
    entry = make_entry(content)
    (tmp_path / "demo").mkdir()
    target = tmp_path / "demo" / "data.bin"
    target.write_bytes(b"corrupted")
    opener = FakeOpener(content)
    with pytest.raises(ChecksumMismatchError, match="--force"):
        fetch_dataset(entry, tmp_path, registry_version="1", opener=opener)
    assert opener.urls == [] and target.read_bytes() == b"corrupted"
    fetch_dataset(entry, tmp_path, registry_version="1", opener=opener, force=True)
    assert target.read_bytes() == content and len(opener.urls) == 1


def test_http_404_and_url_error_become_french_download_errors(tmp_path: Path) -> None:
    entry = make_entry(b"x")
    not_found = urllib.error.HTTPError(entry.files[0].url, 404, "Not Found", {}, None)  # type: ignore[arg-type]
    with pytest.raises(DownloadError, match=r"demo.*404.*zenodo\.org"):
        fetch_dataset(entry, tmp_path, registry_version="1", opener=FakeOpener(error=not_found))
    unreachable = urllib.error.URLError("hôte introuvable")
    with pytest.raises(DownloadError, match=r"Échec du téléchargement de demo.*hôte introuvable"):
        fetch_dataset(entry, tmp_path, registry_version="1", opener=FakeOpener(error=unreachable))
    with pytest.raises(DownloadError, match="délai"):
        fetch_dataset(
            entry, tmp_path, registry_version="1", opener=FakeOpener(error=TimeoutError("délai"))
        )
    with pytest.raises(DownloadError, match="503"):
        fetch_dataset(entry, tmp_path, registry_version="1", opener=FakeOpener(b"x", status=503))
    assert list((tmp_path / "demo").iterdir()) == []


def test_progress_reported_at_most_every_ten_percent(tmp_path: Path) -> None:
    content = b"z" * (3 * 1024 * 1024)
    entry = make_entry(content)
    messages: list[str] = []
    fetch_dataset(
        entry, tmp_path, registry_version="1", opener=FakeOpener(content), report=messages.append
    )
    steps = [message for message in messages if message.endswith("%")]
    assert 1 <= len(steps) <= 10


def test_verify_reports_ok_ecart_absent(tmp_path: Path) -> None:
    content = b"verify me"
    entry = make_entry(content)
    assert [check.status for check in verify_dataset(entry, tmp_path)] == ["ABSENT"]
    (tmp_path / "demo").mkdir()
    (tmp_path / "demo" / "data.bin").write_bytes(b"other")
    assert [check.status for check in verify_dataset(entry, tmp_path)] == ["ÉCART"]
    (tmp_path / "demo" / "data.bin").write_bytes(content)
    assert [check.status for check in verify_dataset(entry, tmp_path)] == ["OK"]


def test_format_size_uses_integer_arithmetic() -> None:
    assert format_size(None) == "inconnue"
    assert format_size(512) == "512 o"
    assert format_size(1536) == "1,5 Kio"
    assert format_size(3 * 1024**3) == "3,0 Gio"


# --- AC3: safe extraction ------------------------------------------------------------------


def test_zip_with_parent_traversal_is_rejected(tmp_path: Path) -> None:
    archive = tmp_path / "a.zip"
    archive.write_bytes(zip_bytes({"ok.txt": b"ok", "../evil": b"bad"}))
    target = tmp_path / "extracted"
    with pytest.raises(UnsafeArchiveError, match="evil"):
        extract_zip(archive, target)
    assert not (tmp_path / "evil").exists()
    assert not target.exists() or not any(target.rglob("*"))


@pytest.mark.parametrize("name", ["/abs.txt", "C:/abs.txt", "dir/../../evil"])
def test_zip_with_absolute_or_nested_traversal_is_rejected(tmp_path: Path, name: str) -> None:
    archive = tmp_path / "a.zip"
    archive.write_bytes(zip_bytes({name: b"bad"}))
    with pytest.raises(UnsafeArchiveError):
        extract_zip(archive, tmp_path / "extracted")
    assert not (tmp_path / "evil").exists()
    assert not (tmp_path / "extracted").exists() or not any((tmp_path / "extracted").rglob("*"))


def test_zip_with_escaping_symlink_is_rejected(tmp_path: Path) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        info = zipfile.ZipInfo("link")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        bundle.writestr(info, "../../outside")
    archive = tmp_path / "a.zip"
    archive.write_bytes(buffer.getvalue())
    with pytest.raises(UnsafeArchiveError, match="lien"):
        extract_zip(archive, tmp_path / "extracted")
    assert not (tmp_path / "extracted" / "link").exists()


def make_tar(path: Path, members: list[tuple[tarfile.TarInfo, bytes | None]]) -> None:
    with tarfile.open(path, "w") as bundle:
        for info, data in members:
            bundle.addfile(info, io.BytesIO(data) if data is not None else None)


def tar_file(name: str, data: bytes) -> tuple[tarfile.TarInfo, bytes]:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    return info, data


def tar_link(name: str, target: str, *, hard: bool = False) -> tuple[tarfile.TarInfo, None]:
    info = tarfile.TarInfo(name)
    info.type = tarfile.LNKTYPE if hard else tarfile.SYMTYPE
    info.linkname = target
    return info, None


@pytest.mark.parametrize(
    "members",
    [
        [tar_file("../evil", b"bad")],
        [tar_file("/abs.txt", b"bad")],
        [tar_file("good.txt", b"ok"), tar_link("link", "../../outside")],
        [tar_link("link", "/etc/passwd")],
        [tar_link("link", "../../outside", hard=True)],
    ],
    ids=["parent", "absolute", "symlink-outside", "symlink-absolute", "hardlink-outside"],
)
def test_unsafe_tar_is_rejected_and_writes_nothing(
    tmp_path: Path, members: list[tuple[tarfile.TarInfo, bytes | None]]
) -> None:
    archive = tmp_path / "a.tar"
    make_tar(archive, members)
    target = tmp_path / "extracted"
    with pytest.raises(UnsafeArchiveError):
        extract_tar(archive, target)
    assert not (tmp_path / "evil").exists()
    assert not target.exists() or not any(target.rglob("*"))


def test_tar_with_device_file_is_rejected(tmp_path: Path) -> None:
    info = tarfile.TarInfo("dev")
    info.type = tarfile.CHRTYPE
    archive = tmp_path / "a.tar"
    make_tar(archive, [(info, None)])
    with pytest.raises(UnsafeArchiveError, match="spécial"):
        extract_tar(archive, tmp_path / "extracted")


def test_normal_zip_and_tar_extract(tmp_path: Path) -> None:
    zip_archive = tmp_path / "a.zip"
    zip_archive.write_bytes(zip_bytes({"dir/one.txt": b"1", "two.txt": b"2"}))
    extract_zip(zip_archive, tmp_path / "from_zip")
    assert (tmp_path / "from_zip" / "dir" / "one.txt").read_bytes() == b"1"
    tar_archive = tmp_path / "a.tar"
    make_tar(tar_archive, [tar_file("dir/one.txt", b"1")])
    extract_tar(tar_archive, tmp_path / "from_tar")
    assert (tmp_path / "from_tar" / "dir" / "one.txt").read_bytes() == b"1"


def test_tar_with_any_link_is_rejected_even_inside_the_folder(tmp_path: Path) -> None:
    archive = tmp_path / "a.tar"
    make_tar(archive, [tar_file("dir/one.txt", b"1"), tar_link("dir/alias", "one.txt")])
    with pytest.raises(UnsafeArchiveError, match="lien"):
        extract_tar(archive, tmp_path / "extracted")
    assert not (tmp_path / "extracted" / "dir").exists()


def test_tar_link_chain_is_rejected(tmp_path: Path) -> None:
    archive = tmp_path / "a.tar"
    make_tar(
        archive,
        [
            tar_link("a", "sub"),
            tar_link("sub/b", "../../.."),
            tar_file("a/b/evil.txt", b"bad"),
        ],
    )
    with pytest.raises(UnsafeArchiveError):
        extract_tar(archive, tmp_path / "extracted")
    assert not (tmp_path / "evil.txt").exists()


def make_directory_link(link: Path, target: Path) -> None:
    """Create a directory symlink (or a junction on Windows), or skip the test."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        done = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            check=False,
        )
        if done.returncode == 0:
            return
    pytest.skip("création de lien impossible sur cette machine")


@pytest.mark.parametrize("kind", ["zip", "tar"])
def test_existing_link_in_destination_cannot_redirect_writes(tmp_path: Path, kind: str) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    target = tmp_path / "extracted"
    target.mkdir()
    make_directory_link(target / "subdir", outside)
    archive = tmp_path / f"a.{kind}"
    if kind == "zip":
        archive.write_bytes(zip_bytes({"subdir/file.txt": b"bad"}))
        extractor = extract_zip
    else:
        make_tar(archive, [tar_file("subdir/file.txt", b"bad")])
        extractor = extract_tar
    with pytest.raises(UnsafeArchiveError, match="sort du dossier"):
        extractor(archive, target)
    assert list(outside.iterdir()) == []


def test_fetch_extracts_once_then_skips(tmp_path: Path) -> None:
    content = zip_bytes({"dir/one.txt": b"1"})
    entry = make_entry(content, extract="zip", filename="data.zip")
    opener = FakeOpener(content)
    first = fetch_dataset(entry, tmp_path, registry_version="1", opener=opener)
    assert first[0].extracted
    extracted = tmp_path / "demo" / "extracted" / "dir" / "one.txt"
    assert extracted.read_bytes() == b"1"
    extracted.write_bytes(b"edited")
    second = fetch_dataset(entry, tmp_path, registry_version="1", opener=opener)
    assert not second[0].downloaded and not second[0].extracted
    assert extracted.read_bytes() == b"edited"
    assert len(opener.urls) == 1


def test_fetch_no_extract_and_unsafe_archive_from_fetch(tmp_path: Path) -> None:
    content = zip_bytes({"../evil": b"bad"})
    entry = make_entry(content, extract="zip", filename="data.zip")
    first = fetch_dataset(
        entry, tmp_path, registry_version="1", opener=FakeOpener(content), extract=False
    )
    assert not first[0].extracted and not (tmp_path / "demo" / "extracted").exists()
    with pytest.raises(UnsafeArchiveError):
        fetch_dataset(entry, tmp_path, registry_version="1", opener=FakeOpener(content))
    assert not (tmp_path / "evil").exists()
    assert not (tmp_path / "demo" / "evil").exists()


# --- AC4: token ----------------------------------------------------------------------------


def token_entry() -> DatasetEntry:
    return make_entry(
        b"",
        access="token",
        url="https://example.org/{token}/data.bin",
        sha=None,
    )


def test_absent_or_empty_token_file_raises_exact_message(tmp_path: Path) -> None:
    expected = (
        "Jeton DocILE absent : déposez-le dans data/private/docile_token.txt "
        "(voir docs/donnees.md)."
    )
    assert TOKEN_MISSING_MESSAGE == expected
    with pytest.raises(TokenMissingError) as absent:
        read_token(tmp_path / "missing.txt")
    assert str(absent.value) == expected
    empty = tmp_path / "token.txt"
    empty.write_text("  \n", encoding="utf-8")
    with pytest.raises(TokenMissingError) as blank:
        read_token(empty)
    assert str(blank.value) == expected
    with pytest.raises(TokenMissingError):
        read_token(None)
    with pytest.raises(TokenMissingError):
        fetch_dataset(token_entry(), tmp_path, registry_version="1", opener=FakeOpener(b"x"))


def test_token_is_used_for_the_request_but_never_stored(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    token_file = tmp_path / "token.txt"
    token_file.write_text(f"  {FAKE_TOKEN}\n", encoding="utf-8")
    token = read_token(token_file)
    assert token == FAKE_TOKEN
    opener = FakeOpener(b"payload")
    messages: list[str] = []
    entry = token_entry()
    results = fetch_dataset(
        entry,
        tmp_path / "raw",
        registry_version="1",
        token=token,
        opener=opener,
        report=messages.append,
    )
    assert opener.urls == [f"https://example.org/{FAKE_TOKEN}/data.bin"]
    assert results[0].sha256 == hashlib.sha256(b"payload").hexdigest() and not results[0].verified
    record_text = (tmp_path / "raw" / "demo" / ".fetch.json").read_text("utf-8")
    assert FAKE_TOKEN not in record_text
    assert "{token}" in record_text
    assert "empreinte non vérifiée (absente du registre)" in record_text
    assert not any(FAKE_TOKEN in message for message in messages)
    assert any("empreinte non vérifiée" in message for message in messages)
    captured = capsys.readouterr()
    assert FAKE_TOKEN not in captured.out + captured.err
    again = fetch_dataset(entry, tmp_path / "raw", registry_version="1", token=token, opener=opener)
    assert not again[0].downloaded and len(opener.urls) == 1


def test_token_never_leaks_in_download_errors(tmp_path: Path) -> None:
    leaking = urllib.error.URLError(f"échec sur https://example.org/{FAKE_TOKEN}/data.bin")
    with pytest.raises(DownloadError) as error:
        fetch_dataset(
            token_entry(),
            tmp_path,
            registry_version="1",
            token=FAKE_TOKEN,
            opener=FakeOpener(error=leaking),
        )
    assert FAKE_TOKEN not in str(error.value)
    not_found = urllib.error.HTTPError(
        f"https://example.org/{FAKE_TOKEN}/data.bin",
        403,
        "Forbidden",
        {},
        None,  # type: ignore[arg-type]
    )
    with pytest.raises(DownloadError) as forbidden:
        fetch_dataset(
            token_entry(),
            tmp_path,
            registry_version="1",
            token=FAKE_TOKEN,
            opener=FakeOpener(error=not_found),
        )
    assert FAKE_TOKEN not in str(forbidden.value) and "403" in str(forbidden.value)
    assert "{token}" in str(forbidden.value)
