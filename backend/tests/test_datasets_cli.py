"""Tests of the datasets command line (``main(argv)``) and of docs/donnees.md (no network)."""

import hashlib
import io
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from omniaudit.datasets import Registry, load_registry
from omniaudit.datasets.cli import main
from omniaudit.datasets.download import find_repo_root

FAKE_TOKEN = "TOKEN-SECRET-0123456789"
ALPHA = b"alpha payload"
BETA = b"beta payload"


class FakeResponse:
    """Minimal HTTP response usable as a context manager."""

    def __init__(self, data: bytes) -> None:
        self._stream = io.BytesIO(data)
        self.status = 200

    def read(self, size: int = -1) -> bytes:
        return self._stream.read(size)

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *_exc: object) -> None:
        return None


class FakeOpener:
    """Serves bodies by URL and records every requested URL."""

    def __init__(self, bodies: dict[str, bytes]) -> None:
        self.bodies = bodies
        self.urls: list[str] = []

    def __call__(self, request: urllib.request.Request, timeout: float = 60.0) -> FakeResponse:
        self.urls.append(request.full_url)
        return FakeResponse(self.bodies[request.full_url])


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make any real HTTP call fail the test."""

    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("accès réseau réel interdit dans les tests")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)


def base(name: str, access: str, files: list[dict[str, Any]], notes: str | None = None) -> Any:
    return {
        "name": name,
        "title": name,
        "version": "1.0",
        "homepage": "https://example.org/",
        "licence": "CC BY 4.0",
        "allowed_use": "Usage libre.",
        "citation": "Auteur, 2020.",
        "modules": ["M1"],
        "usage": "E1",
        "languages": ["en"],
        "access": access,
        "files": files,
        "notes": notes,
    }


def make_registry() -> Registry:
    """Three tiny datasets: open, token-gated and manual."""
    return Registry.model_validate(
        {
            "registry_version": "9.9.9",
            "datasets": [
                base(
                    "alpha",
                    "open",
                    [
                        {
                            "url": "https://zenodo.org/records/42/files/alpha.bin",
                            "filename": "alpha.bin",
                            "sha256": hashlib.sha256(ALPHA).hexdigest(),
                            "size_bytes": len(ALPHA),
                            "extract": "none",
                        }
                    ],
                ),
                base(
                    "beta",
                    "token",
                    [
                        {
                            "url": "https://example.org/{token}/beta.bin",
                            "filename": "beta.bin",
                            "sha256": None,
                            "size_bytes": None,
                            "extract": "none",
                        }
                    ],
                ),
                base("gamma", "manual", [], notes="Téléchargez gamma à la main sur le site."),
            ],
        }
    )


@pytest.fixture
def opener() -> FakeOpener:
    return FakeOpener(
        {
            "https://zenodo.org/records/42/files/alpha.bin": ALPHA,
            f"https://example.org/{FAKE_TOKEN}/beta.bin": BETA,
        }
    )


def run(argv: list[str], opener: FakeOpener | None = None) -> int:
    return main(argv, opener=opener, registry=make_registry())


def test_list_shows_one_line_per_dataset(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(["list", "--root", str(tmp_path)]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 3
    assert "alpha" in lines[0] and "absent" in lines[0] and "CC BY 4.0" in lines[0]
    assert "token" in lines[1] and "inconnue" in lines[1]
    assert "manual" in lines[2]


def test_list_of_the_real_registry_shows_six_datasets(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["list", "--root", str(tmp_path)], registry=load_registry()) == 0
    assert len(capsys.readouterr().out.strip().splitlines()) == 6


def test_fetch_then_list_then_verify(
    tmp_path: Path, opener: FakeOpener, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(["fetch", "alpha", "--root", str(tmp_path)], opener) == 0
    assert (tmp_path / "alpha" / "alpha.bin").read_bytes() == ALPHA
    capsys.readouterr()
    assert run(["list", "--root", str(tmp_path)]) == 0
    assert "vérifié" in capsys.readouterr().out.splitlines()[0]
    assert run(["verify", "alpha", "--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out.startswith("OK")
    (tmp_path / "alpha" / "alpha.bin").write_bytes(b"tampered")
    assert run(["verify", "alpha", "--root", str(tmp_path)]) == 1
    assert "ÉCART" in capsys.readouterr().out
    assert run(["fetch", "alpha", "--root", str(tmp_path)], opener) == 1
    assert "--force" in capsys.readouterr().err
    assert run(["fetch", "alpha", "--root", str(tmp_path), "--force"], opener) == 0
    assert (tmp_path / "alpha" / "alpha.bin").read_bytes() == ALPHA


def test_second_fetch_makes_no_http_call(tmp_path: Path, opener: FakeOpener) -> None:
    assert run(["fetch", "alpha", "--root", str(tmp_path)], opener) == 0
    assert run(["fetch", "alpha", "--root", str(tmp_path)], opener) == 0
    assert len(opener.urls) == 1


def test_fetch_all_skips_token_and_manual_without_failing(
    tmp_path: Path, opener: FakeOpener, capsys: pytest.CaptureFixture[str]
) -> None:
    token_file = tmp_path / "missing_token.txt"
    argv = ["fetch", "--all", "--root", str(tmp_path / "raw"), "--token-file", str(token_file)]
    assert run(argv, opener) == 0
    out = capsys.readouterr().out
    assert "Jeton DocILE absent" in out
    assert "accès manuel" in out
    assert opener.urls == ["https://zenodo.org/records/42/files/alpha.bin"]


def test_fetch_all_with_token_fetches_token_dataset_and_hides_token(
    tmp_path: Path, opener: FakeOpener, capsys: pytest.CaptureFixture[str]
) -> None:
    token_file = tmp_path / "token.txt"
    token_file.write_text(FAKE_TOKEN + "\n", encoding="utf-8")
    argv = ["fetch", "--all", "--root", str(tmp_path / "raw"), "--token-file", str(token_file)]
    assert run(argv, opener) == 0
    captured = capsys.readouterr()
    assert FAKE_TOKEN not in captured.out + captured.err
    assert f"https://example.org/{FAKE_TOKEN}/beta.bin" in opener.urls
    assert (tmp_path / "raw" / "beta" / "beta.bin").read_bytes() == BETA
    record = (tmp_path / "raw" / "beta" / ".fetch.json").read_text("utf-8")
    assert FAKE_TOKEN not in record
    assert run(["verify", "--all", "--root", str(tmp_path / "raw")]) == 0
    assert "NON VÉRIFIÉ" in capsys.readouterr().out


def test_fetch_named_token_dataset_without_token_exits_3(
    tmp_path: Path, opener: FakeOpener, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["fetch", "beta", "--root", str(tmp_path), "--token-file", str(tmp_path / "none.txt")]
    assert run(argv, opener) == 3
    assert capsys.readouterr().out.strip() == (
        "Jeton DocILE absent : déposez-le dans data/private/docile_token.txt "
        "(voir docs/donnees.md)."
    )
    assert opener.urls == []


def test_fetch_named_manual_dataset_prints_instructions_and_exits_3(
    tmp_path: Path, opener: FakeOpener, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(["fetch", "gamma", "--root", str(tmp_path)], opener) == 3
    assert "Téléchargez gamma à la main" in capsys.readouterr().out
    assert opener.urls == []


def test_checksum_mismatch_from_server_exits_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    wrong = FakeOpener({"https://zenodo.org/records/42/files/alpha.bin": b"different"})
    assert run(["fetch", "alpha", "--root", str(tmp_path)], wrong) == 1
    assert "Erreur" in capsys.readouterr().err
    assert not (tmp_path / "alpha" / "alpha.bin").exists()


def test_usage_errors_exit_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = str(tmp_path)
    assert run(["fetch", "unknown", "--root", root]) == 2
    err = capsys.readouterr().err
    assert "unknown" in err and "alpha" in err
    assert run(["verify", "unknown", "--root", root]) == 2
    assert run(["fetch", "--root", root]) == 2
    assert run(["fetch", "alpha", "--all", "--root", root]) == 2
    assert run(["fetch", "--bogus"]) == 2
    assert run([]) == 2
    assert run(["--help"]) == 0


def test_verify_all_reports_absent_and_skips_non_open(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(["verify", "--all", "--root", str(tmp_path)]) == 1
    assert "ABSENT" in capsys.readouterr().out
    assert run(["verify", "beta", "--root", str(tmp_path)]) == 1


def test_documentation_has_a_card_per_dataset_and_the_token_procedure() -> None:
    repo = find_repo_root()
    assert repo is not None
    text = (repo / "docs" / "donnees.md").read_text("utf-8")
    for entry in load_registry().datasets:
        assert entry.name in text
        assert entry.licence in text
        assert entry.version in text
        assert f"### {entry.title}" in text
    assert "data/private/docile_token.txt" in text
    assert "python -m omniaudit.datasets fetch" in text
    assert "ADR-0005" in text


def test_package_source_has_no_float_calls() -> None:
    package = Path(__file__).resolve().parents[1] / "src" / "omniaudit" / "datasets"
    for source in package.glob("*.py"):
        assert "float(" not in source.read_text("utf-8"), source.name
