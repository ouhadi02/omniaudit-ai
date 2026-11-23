"""Download, verify and safely extract the datasets of the registry (standard library only)."""

import hashlib
import http.client
import json
import os
import shutil
import stat
import tarfile
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from omniaudit.datasets.registry import DatasetEntry, DatasetError, DatasetFile

CHUNK_SIZE = 1024 * 1024
DEFAULT_TIMEOUT = 60.0
USER_AGENT = "omniaudit-datasets"
FETCH_RECORD = ".fetch.json"
EXTRACTED_DIR = "extracted"
UNVERIFIED_NOTE = "empreinte non vérifiée (absente du registre)"
TOKEN_MISSING_MESSAGE = (
    "Jeton DocILE absent : déposez-le dans data/private/docile_token.txt (voir docs/donnees.md)."
)

Opener = Callable[..., Any]
Reporter = Callable[[str], None]


class DownloadError(DatasetError):
    """A network error or an HTTP error status prevented a download."""


class ChecksumMismatchError(DatasetError):
    """A file does not have the SHA-256 or the size recorded in the registry."""

    def __init__(self, message: str, expected: str | None, actual: str) -> None:
        self.expected = expected
        self.actual = actual
        super().__init__(message)


class UnsafeArchiveError(DatasetError):
    """An archive member would be written outside the extraction folder."""


class TokenMissingError(DatasetError):
    """The access token of a token-gated dataset is absent or empty."""

    def __init__(self) -> None:
        super().__init__(TOKEN_MISSING_MESSAGE)


@dataclass(frozen=True)
class FileResult:
    """Outcome of fetching one file."""

    filename: str
    sha256: str
    size_bytes: int
    downloaded: bool
    extracted: bool
    verified: bool


@dataclass(frozen=True)
class FileCheck:
    """Outcome of verifying one local file: ``OK``, ``ÉCART``, ``ABSENT`` or ``NON VÉRIFIÉ``."""

    filename: str
    status: str
    detail: str = ""


def find_repo_root() -> Path | None:
    """Walk up from this file to the directory that contains ``backend/`` and ``docs/``."""
    for folder in Path(__file__).resolve().parents:
        if (folder / "backend").is_dir() and (folder / "docs").is_dir():
            return folder
    return None


def default_root() -> Path | None:
    """Default raw data folder ``<repo>/data/raw``, or ``None`` outside a repository."""
    repo = find_repo_root()
    return None if repo is None else repo / "data" / "raw"


def default_token_file() -> Path | None:
    """Default token file ``<repo>/data/private/docile_token.txt``, or ``None``."""
    repo = find_repo_root()
    return None if repo is None else repo / "data" / "private" / "docile_token.txt"


def read_token(token_file: Path | None) -> str:
    """Return the stripped token, or raise :class:`TokenMissingError` if absent or empty."""
    if token_file is None or not token_file.is_file():
        raise TokenMissingError
    token = token_file.read_text(encoding="utf-8").strip()
    if not token:
        raise TokenMissingError
    return token


def redact(text: str, token: str | None) -> str:
    """Replace every occurrence of the token in ``text`` by ``***``."""
    return text if not token else text.replace(token, "***")


def format_size(size: int | None) -> str:
    """Human-readable size with binary units (integer arithmetic only)."""
    if size is None:
        return "inconnue"
    units = ("o", "Kio", "Mio", "Gio", "Tio")
    index = 0
    while size >= 1024**index * 1024 and index < len(units) - 1:
        index += 1
    if index == 0:
        return f"{size} o"
    scale = 1024**index
    return f"{size // scale},{(size % scale) * 10 // scale} {units[index]}"


def sha256_of(path: Path) -> tuple[str, int]:
    """Return the SHA-256 digest and the size of a file, reading it in chunks."""
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while chunk := stream.read(CHUNK_SIZE):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def dataset_dir(root: Path, entry: DatasetEntry) -> Path:
    """Folder that holds the files of one dataset."""
    return root / entry.name


def _extended(path: Path) -> str:
    """Absolute path usable beyond the 260-character limit on Windows."""
    absolute = os.path.abspath(path)
    if os.name == "nt" and not absolute.startswith("\\\\?\\"):
        if absolute.startswith("\\\\"):
            return "\\\\?\\UNC\\" + absolute[2:]
        return "\\\\?\\" + absolute
    return absolute


# ---------------------------------------------------------------------------
# Fetch record (.fetch.json)
# ---------------------------------------------------------------------------


def _record_path(root: Path, entry: DatasetEntry) -> Path:
    return dataset_dir(root, entry) / FETCH_RECORD


def read_record(root: Path, entry: DatasetEntry) -> dict[str, dict[str, Any]]:
    """Return the per-file records of ``.fetch.json`` by file name (empty if unreadable)."""
    path = _record_path(root, entry)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {item["filename"]: item for item in data["files"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _write_record(
    root: Path, entry: DatasetEntry, registry_version: str, records: dict[str, dict[str, Any]]
) -> None:
    """Write ``.fetch.json`` (deterministic: no timestamp, files in registry order)."""
    ordered = [records[item.filename] for item in entry.files if item.filename in records]
    payload = {
        "registry_version": registry_version,
        "dataset_version": entry.version,
        "files": ordered,
    }
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    _record_path(root, entry).write_text(text, encoding="utf-8")


# ---------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------


def _resolve_url(item: DatasetFile, token: str | None) -> str:
    """URL used for the request; the token replaces the placeholder."""
    if item.has_token_placeholder:
        if token is None:
            raise TokenMissingError
        return item.url.replace("{token}", token)
    return item.url


def _progress_steps(
    report: Reporter | None, label: str, total: int | None
) -> Callable[[int], None]:
    """Return a callback that reports the progress at most once per 10 %."""
    state = {"last": 0}

    def update(done: int) -> None:
        if report is None or not total:
            return
        step = min(done * 10 // total, 10)
        if step > state["last"]:
            state["last"] = step
            report(f"  {label} : {step * 10} %")

    return update


def download_file(
    entry: DatasetEntry,
    item: DatasetFile,
    root: Path,
    *,
    token: str | None = None,
    opener: Opener | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    report: Reporter | None = None,
) -> tuple[str, int]:
    """Download one file to ``<root>/<name>/<filename>``; return its SHA-256 and size.

    The data is streamed to ``<filename>.part`` while hashing. On a checksum or size
    mismatch the partial file is deleted and :class:`ChecksumMismatchError` is raised.
    """
    open_url = opener or urllib.request.urlopen
    url = _resolve_url(item, token)
    shown = redact(item.url, token)
    target = dataset_dir(root, entry) / item.filename
    part = target.with_name(item.filename + ".part")
    part.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    digest = hashlib.sha256()
    written = 0
    progress = _progress_steps(report, item.filename, item.size_bytes)
    try:
        try:
            with open_url(request, timeout=timeout) as response:
                status = getattr(response, "status", 200)
                if isinstance(status, int) and status >= 400:
                    raise DownloadError(
                        f"Échec du téléchargement de {entry.name} : statut HTTP {status} "
                        f"pour {shown}."
                    )
                with part.open("wb") as out:
                    while chunk := response.read(CHUNK_SIZE):
                        out.write(chunk)
                        digest.update(chunk)
                        written += len(chunk)
                        progress(written)
                        if item.size_bytes is not None and written > item.size_bytes:
                            break
        except urllib.error.HTTPError as error:
            raise DownloadError(
                f"Échec du téléchargement de {entry.name} : statut HTTP {error.code} pour {shown}."
            ) from None
        except (
            urllib.error.URLError,
            TimeoutError,
            ConnectionError,
            http.client.HTTPException,
        ) as error:
            reason = redact(str(getattr(error, "reason", error)), token)
            raise DownloadError(
                f"Échec du téléchargement de {entry.name} : {reason} ({shown})."
            ) from None
        actual = digest.hexdigest()
        if item.size_bytes is not None and written != item.size_bytes:
            raise ChecksumMismatchError(
                f"Taille inattendue pour {item.filename} ({entry.name}) : "
                f"attendu {item.size_bytes} o, reçu {written} o.",
                item.sha256,
                actual,
            )
        if item.sha256 is not None and actual != item.sha256:
            raise ChecksumMismatchError(
                f"Empreinte SHA-256 inattendue pour {item.filename} ({entry.name}) : "
                f"attendue {item.sha256}, obtenue {actual}.",
                item.sha256,
                actual,
            )
        os.replace(part, target)
        return actual, written
    finally:
        part.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Safe extraction
# ---------------------------------------------------------------------------


def _check_member_name(name: str, archive: str) -> PurePosixPath:
    """Reject absolute paths, drive letters and ``..`` components."""
    normalised = name.replace("\\", "/")
    path = PurePosixPath(normalised)
    unsafe = (
        normalised.startswith("/")
        or path.is_absolute()
        or (len(normalised) > 1 and normalised[1] == ":")
        or ".." in path.parts
        or "\x00" in normalised
    )
    if unsafe:
        raise UnsafeArchiveError(f"Archive {archive} refusée : chemin dangereux {name!r}.")
    return path


def _real(path: Path | str) -> str:
    """Normalised real path: existing symlinks and junctions are resolved."""
    return os.path.normcase(os.path.realpath(path))


def _inside(base: Path, candidate: Path) -> bool:
    """Whether ``candidate``, once existing links are resolved, is ``base`` or below it."""
    root = _real(base)
    resolved = _real(candidate)
    try:
        return os.path.commonpath([root, resolved]) == root
    except ValueError:  # different drives
        return False


def extract_zip(archive: Path, target: Path) -> None:
    """Extract a zip archive into ``target`` after checking every member.

    Links and special files are refused. Every destination is resolved on disk, so a
    link or junction already present in ``target`` cannot redirect a write outside it.
    """
    base = Path(os.path.abspath(target))
    with zipfile.ZipFile(archive) as bundle:
        members = bundle.infolist()
        for info in members:
            path = _check_member_name(info.filename, archive.name)
            file_type = stat.S_IFMT(info.external_attr >> 16)
            if file_type not in (0, stat.S_IFREG, stat.S_IFDIR):
                raise UnsafeArchiveError(
                    f"Archive {archive.name} refusée : lien ou fichier spécial {info.filename!r}."
                )
            if not _inside(base, base.joinpath(*path.parts)):
                raise UnsafeArchiveError(
                    f"Archive {archive.name} refusée : {info.filename!r} sort du dossier."
                )
        for info in members:
            path = _check_member_name(info.filename, archive.name)
            destination = base.joinpath(*path.parts)
            if info.is_dir():
                os.makedirs(_extended(destination), exist_ok=True)
                continue
            os.makedirs(_extended(destination.parent), exist_ok=True)
            if not _inside(base, destination.parent) or os.path.islink(destination):
                raise UnsafeArchiveError(
                    f"Archive {archive.name} refusée : {info.filename!r} sort du dossier."
                )
            with bundle.open(info) as source, open(_extended(destination), "wb") as out:
                shutil.copyfileobj(source, out, CHUNK_SIZE)


def extract_tar(archive: Path, target: Path) -> None:
    """Extract a tar archive into ``target`` after checking every member.

    Symbolic links, hard links and special files are refused, so no member can create a
    link chain. Destinations are resolved on disk to catch links already present in
    ``target``. The ``data`` extraction filter is mandatory.
    """
    if not hasattr(tarfile, "data_filter"):
        raise UnsafeArchiveError(
            "Extraction tar impossible : cette version de Python n'a pas le filtre 'data'."
        )
    base = Path(os.path.abspath(target))
    with tarfile.open(archive) as bundle:
        members = bundle.getmembers()
        for member in members:
            path = _check_member_name(member.name, archive.name)
            destination = base.joinpath(*path.parts)
            if member.isdev() or member.isfifo():
                raise UnsafeArchiveError(
                    f"Archive {archive.name} refusée : fichier spécial {member.name!r}."
                )
            if member.issym() or member.islnk():
                raise UnsafeArchiveError(
                    f"Archive {archive.name} refusée : lien {member.name!r} non autorisé."
                )
            if not _inside(base, destination) or os.path.islink(destination):
                raise UnsafeArchiveError(
                    f"Archive {archive.name} refusée : {member.name!r} sort du dossier."
                )
        os.makedirs(_extended(base), exist_ok=True)
        bundle.extractall(_extended(base), members=members, filter="data")


def extract_archive(item: DatasetFile, archive: Path, target: Path) -> None:
    """Extract ``archive`` into ``target`` according to ``item.extract``."""
    target.mkdir(parents=True, exist_ok=True)
    if item.extract == "zip":
        extract_zip(archive, target)
    elif item.extract == "tar":
        extract_tar(archive, target)


# ---------------------------------------------------------------------------
# Fetch and verify
# ---------------------------------------------------------------------------


def fetch_dataset(
    entry: DatasetEntry,
    root: Path,
    *,
    registry_version: str,
    token: str | None = None,
    opener: Opener | None = None,
    force: bool = False,
    extract: bool = True,
    timeout: float = DEFAULT_TIMEOUT,
    report: Reporter | None = None,
) -> list[FileResult]:
    """Download (if needed), verify and extract every file of an ``open`` or ``token`` dataset."""
    say: Reporter = report or (lambda _message: None)
    folder = dataset_dir(root, entry)
    folder.mkdir(parents=True, exist_ok=True)
    records = read_record(root, entry)
    results: list[FileResult] = []
    for item in entry.files:
        target = folder / item.filename
        downloaded = False
        verified = item.sha256 is not None
        sha: str
        size: int
        if target.is_file():
            sha, size = sha256_of(target)
            matches = item.sha256 is None or (sha == item.sha256 and size == item.size_bytes)
            if matches and not force:
                suffix = "empreinte vérifiée" if verified else UNVERIFIED_NOTE
                say(f"{entry.name}/{item.filename} : déjà présent, {suffix}.")
            elif not matches and not force:
                raise ChecksumMismatchError(
                    f"Le fichier local {item.filename} ({entry.name}) ne correspond pas au "
                    f"registre (attendu {item.sha256}, obtenu {sha}). "
                    "Relancez avec --force pour le remplacer.",
                    item.sha256,
                    sha,
                )
            else:
                downloaded = True
        else:
            downloaded = True
        if downloaded:
            say(f"{entry.name}/{item.filename} : téléchargement ({format_size(item.size_bytes)}).")
            sha, size = download_file(
                entry, item, root, token=token, opener=opener, timeout=timeout, report=report
            )
            say(f"{entry.name}/{item.filename} : téléchargé, empreinte {sha}.")
            if not verified:
                say(f"{entry.name}/{item.filename} : {UNVERIFIED_NOTE}, taille {size} o.")
        previous = records.get(item.filename, {})
        was_extracted = previous.get("extracted") is True and previous.get("sha256") == sha
        extracted = False
        if extract and item.extract != "none":
            if was_extracted and (folder / EXTRACTED_DIR).is_dir() and not downloaded:
                say(f"{entry.name}/{item.filename} : déjà extrait.")
            else:
                say(f"{entry.name}/{item.filename} : extraction.")
                extract_archive(item, target, folder / EXTRACTED_DIR)
                extracted = True
        record: dict[str, Any] = {
            "filename": item.filename,
            "sha256": sha,
            "size_bytes": size,
            "url": item.url,
            "extracted": extracted or (was_extracted and not downloaded),
        }
        if not verified:
            record["note"] = UNVERIFIED_NOTE
        records[item.filename] = record
        _write_record(root, entry, registry_version, records)
        results.append(FileResult(item.filename, sha, size, downloaded, extracted, verified))
    return results


def verify_dataset(entry: DatasetEntry, root: Path) -> list[FileCheck]:
    """Re-hash the local files of a dataset against the registry."""
    checks: list[FileCheck] = []
    for item in entry.files:
        target = dataset_dir(root, entry) / item.filename
        if not target.is_file():
            checks.append(FileCheck(item.filename, "ABSENT"))
            continue
        sha, size = sha256_of(target)
        if item.sha256 is None:
            checks.append(FileCheck(item.filename, "NON VÉRIFIÉ", UNVERIFIED_NOTE))
        elif sha != item.sha256 or size != item.size_bytes:
            checks.append(FileCheck(item.filename, "ÉCART", f"attendu {item.sha256}, obtenu {sha}"))
        else:
            checks.append(FileCheck(item.filename, "OK", sha))
    return checks


def local_status(entry: DatasetEntry, root: Path) -> str:
    """Local status: ``absent``, ``incomplet``, ``présent`` or ``vérifié``.

    ``vérifié`` means every file exists and its current content has the checksum and
    size of the registry (files are re-hashed). A file that differs, or an entry without
    registry checksum, gives ``présent``.
    """
    if not entry.files:
        return "absent"
    folder = dataset_dir(root, entry)
    present = [(folder / item.filename).is_file() for item in entry.files]
    if not any(present):
        return "absent"
    if not all(present):
        return "incomplet"
    for item in entry.files:
        if item.sha256 is None:
            return "présent"
        sha, size = sha256_of(folder / item.filename)
        if sha != item.sha256 or size != item.size_bytes:
            return "présent"
    return "vérifié"
