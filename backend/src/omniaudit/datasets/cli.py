"""Command line of the datasets package.

``python -m omniaudit.datasets list|fetch|verify|convert|stats``.
"""

import argparse
import json
import sys
from pathlib import Path

from omniaudit.datasets.adapters import (
    ADAPTERS,
    compute_stats,
    format_stats,
    read_converted,
    write_converted,
)
from omniaudit.datasets.download import (
    DEFAULT_TIMEOUT,
    Opener,
    TokenMissingError,
    default_root,
    default_token_file,
    fetch_dataset,
    find_repo_root,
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

    def add_conversion(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("names", nargs="+", metavar="nom", help="jeu(x) de données concerné(s)")
        sub.add_argument("--root", type=Path, help="dossier des données brutes (défaut : data/raw)")
        sub.add_argument(
            "--out", type=Path, help="dossier des données converties (défaut : data/processed)"
        )

    convert = commands.add_parser("convert", help="convertit des jeux au format de vérité terrain")
    add_conversion(convert)
    stats = commands.add_parser("stats", help="statistiques des jeux convertis")
    add_conversion(stats)
    stats.add_argument("--json", action="store_true", help="affiche les statistiques en JSON")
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


def _default_out() -> Path | None:
    """Default converted data folder ``<repo>/data/processed``, or ``None`` outside a repository."""
    repo = find_repo_root()
    return None if repo is None else repo / "data" / "processed"


def _command_convert(registry: Registry, args: argparse.Namespace, root: Path, out: Path) -> int:
    """Convert the named datasets with their adapter and write the output."""
    entries = [registry.get(name) for name in dict.fromkeys(args.names)]
    for entry in entries:
        if entry.name not in ADAPTERS:
            print(
                f"Aucun adaptateur pour {entry.name} (prévu : T-D2b, T-D3, T-D4, T-D5).",
                file=sys.stderr,
            )
            return EXIT_USAGE
    for entry in entries:
        try:
            documents, manifest = ADAPTERS[entry.name](
                root / entry.name,
                dataset_version=entry.version,
                registry_version=registry.registry_version,
            )
            folder = write_converted(out, documents, manifest)
        except DatasetError as error:
            print(f"Erreur : {error}", file=sys.stderr)
            return EXIT_ERROR
        print(f"{entry.name} : {manifest.document_count} document(s) écrits dans {folder}")
        for split, ids in manifest.splits.items():
            print(f"  partition {split} : {len(ids)} document(s)")
        if manifest.incomplete_documents:
            print(f"  documents incomplets ignorés : {len(manifest.incomplete_documents)}")
        print(f"  avertissements : {manifest.warning_count}")
    return EXIT_OK


def _command_stats(registry: Registry, args: argparse.Namespace, out: Path) -> int:
    """Print the statistics of converted datasets (text, or one JSON object with ``--json``)."""
    entries = [registry.get(name) for name in dict.fromkeys(args.names)]
    results: dict[str, dict] = {}
    for entry in entries:
        try:
            manifest, documents = read_converted(out, entry.name)
        except DatasetError as error:
            print(f"Erreur : {error}", file=sys.stderr)
            return EXIT_ERROR
        results[entry.name] = compute_stats(manifest, documents)
    if args.json:
        print(json.dumps(results, indent=2, sort_keys=True, ensure_ascii=False))
    else:
        for stats in results.values():
            print("\n".join(format_stats(stats)))
    return EXIT_OK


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
        if args.command in ("convert", "stats"):
            out = args.out if args.out is not None else _default_out()
            if out is None:
                raise ValueError("dossier des données converties introuvable : indiquez --out")
            if args.command == "convert":
                return _command_convert(registry, args, root, out)
            return _command_stats(registry, args, out)
        if args.command == "fetch":
            return _command_fetch(registry, args, root, opener)
        return _command_verify(registry, args, root)
    except UnknownDatasetError as error:
        print(f"Erreur : {error}", file=sys.stderr)
        return EXIT_USAGE
    except ValueError as error:
        print(f"Erreur : {error}", file=sys.stderr)
        return EXIT_USAGE
