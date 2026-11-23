"""Command line of the datasets package: ``python -m omniaudit.datasets list|fetch|verify``."""

import argparse
import sys
from pathlib import Path

from omniaudit.datasets.download import (
    DEFAULT_TIMEOUT,
    Opener,
    TokenMissingError,
    default_root,
    default_token_file,
    fetch_dataset,
    format_size,
    local_status,
    read_token,
    verify_dataset,
)
from omniaudit.datasets.registry import (
    DatasetEntry,
    DatasetError,
    Registry,
    UnknownDatasetError,
    load_registry,
)

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_SKIPPED = 3


def _build_parser() -> argparse.ArgumentParser:
    """Build the argument parser (French help)."""
    parser = argparse.ArgumentParser(
        prog="python -m omniaudit.datasets",
        description="Registre des jeux de données publics : liste, téléchargement et vérification.",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="commande")

    def add_selection(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("names", nargs="*", metavar="nom", help="jeu(x) de données concerné(s)")
        sub.add_argument("--all", action="store_true", help="tous les jeux du registre")
        sub.add_argument("--root", type=Path, help="dossier des données brutes (défaut : data/raw)")

    commands.add_parser("list", help="liste les jeux, leur taille et leur état local").add_argument(
        "--root", type=Path, help="dossier des données brutes (défaut : data/raw)"
    )
    fetch = commands.add_parser("fetch", help="télécharge, vérifie et extrait des jeux")
    add_selection(fetch)
    fetch.add_argument("--force", action="store_true", help="remplace les fichiers locaux écartés")
    fetch.add_argument("--no-extract", action="store_true", help="n'extrait pas les archives")
    fetch.add_argument("--token-file", type=Path, help="fichier du jeton (jeux à accès par jeton)")
    fetch.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help=f"délai par requête en secondes (défaut : {DEFAULT_TIMEOUT:g})",
    )
    verify = commands.add_parser("verify", help="recalcule les empreintes des fichiers locaux")
    add_selection(verify)
    return parser


def _resolve_root(root: Path | None) -> Path | None:
    """The raw data folder from ``--root`` or the repository layout."""
    return root if root is not None else default_root()


def _select(registry: Registry, names: list[str], use_all: bool) -> list[DatasetEntry]:
    """Datasets named on the command line, or all of them; raise on bad arguments."""
    if use_all and names:
        raise ValueError("indiquez soit des noms de jeux, soit --all, pas les deux")
    if not use_all and not names:
        raise ValueError("indiquez au moins un nom de jeu ou --all")
    if use_all:
        return list(registry.datasets)
    return [registry.get(name) for name in dict.fromkeys(names)]


def _command_list(registry: Registry, root: Path | None) -> int:
    """Print one line per dataset."""
    for entry in registry.datasets:
        status = "absent" if root is None else local_status(entry, root)
        print(
            f"{entry.name:<18} {entry.version:<18} {entry.licence} | accès : {entry.access} | "
            f"taille : {format_size(entry.total_size_bytes)} | état : {status}"
        )
    return EXIT_OK


def _command_fetch(
    registry: Registry, args: argparse.Namespace, root: Path, opener: Opener | None
) -> int:
    """Fetch the selected datasets and return the exit code."""
    entries = _select(registry, args.names, args.all)
    token_file = args.token_file if args.token_file is not None else default_token_file()
    failed = skipped = False
    for entry in entries:
        explicit = not args.all
        if entry.access == "manual":
            print(f"{entry.name} : accès manuel, rien n'est téléchargé.")
            if entry.notes:
                print(entry.notes)
            skipped = skipped or explicit
            continue
        token = None
        if entry.access == "token":
            try:
                token = read_token(token_file)
            except TokenMissingError as error:
                print(f"{entry.name} : {error}" if args.all else str(error))
                skipped = skipped or explicit
                continue
        try:
            results = fetch_dataset(
                entry,
                root,
                registry_version=registry.registry_version,
                token=token,
                opener=opener,
                force=args.force,
                extract=not args.no_extract,
                timeout=args.timeout,
                report=print,
            )
        except DatasetError as error:
            print(f"Erreur : {error}", file=sys.stderr)
            failed = True
            continue
        total = sum(result.size_bytes for result in results)
        print(f"{entry.name} : {len(results)} fichier(s), {format_size(total)}, terminé.")
    if failed:
        return EXIT_ERROR
    return EXIT_SKIPPED if skipped else EXIT_OK


def _command_verify(registry: Registry, args: argparse.Namespace, root: Path) -> int:
    """Re-hash local files and print one line per file."""
    entries = _select(registry, args.names, args.all)
    code = EXIT_OK
    for entry in entries:
        for check in verify_dataset(entry, root):
            detail = f" {check.detail}" if check.detail else ""
            print(f"{check.status:<12} {entry.name}/{check.filename}{detail}")
            if check.status == "ÉCART":
                code = EXIT_ERROR
            elif check.status == "ABSENT" and not (args.all and entry.access != "open"):
                code = EXIT_ERROR
    return code


def main(
    argv: list[str] | None = None,
    *,
    opener: Opener | None = None,
    registry: Registry | None = None,
) -> int:
    """Run the command line and return the exit code (0, 1, 2 or 3).

    ``opener`` and ``registry`` can be injected by tests.
    """
    try:
        args = _build_parser().parse_args(argv)
    except SystemExit as exit_request:
        return EXIT_OK if exit_request.code in (0, None) else EXIT_USAGE
    registry = registry or load_registry()
    root = _resolve_root(args.root)
    try:
        if args.command == "list":
            return _command_list(registry, root)
        if root is None:
            raise ValueError("dossier des données introuvable : indiquez --root")
        if args.command == "fetch":
            return _command_fetch(registry, args, root, opener)
        return _command_verify(registry, args, root)
    except UnknownDatasetError as error:
        print(f"Erreur : {error}", file=sys.stderr)
        return EXIT_USAGE
    except ValueError as error:
        print(f"Erreur : {error}", file=sys.stderr)
        return EXIT_USAGE
