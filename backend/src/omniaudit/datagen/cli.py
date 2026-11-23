"""Command line of the generator: ``python -m omniaudit.datagen --seed 42 --count 20``."""

import argparse
import sys
from pathlib import Path

from omniaudit.datagen.generator import generate_dataset
from omniaudit.datagen.writer import write_dataset


def _positive_int(text: str) -> int:
    """Argparse type: an integer greater than or equal to 1."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"entier attendu, reçu {text!r}") from None
    if value < 1:
        raise argparse.ArgumentTypeError("le nombre de scénarios doit être supérieur ou égal à 1")
    return value


def main(argv: list[str] | None = None) -> int:
    """Generate a dataset and write it to disk; return the process exit code."""
    parser = argparse.ArgumentParser(
        prog="python -m omniaudit.datagen",
        description="Génère un jeu de scénarios d'audit synthétiques sans anomalie.",
    )
    parser.add_argument("--seed", type=int, default=42, help="graine de génération (défaut : 42)")
    parser.add_argument(
        "--count", type=_positive_int, default=10, help="nombre de scénarios (défaut : 10)"
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/synthetic/default"),
        help="dossier de sortie (défaut : data/synthetic/default)",
    )
    parser.add_argument(
        "--overwrite", action="store_true", help="remplacer les scénarios existants du dossier"
    )
    args = parser.parse_args(argv)
    scenarios = generate_dataset(args.seed, args.count)
    try:
        folder = write_dataset(scenarios, args.output, overwrite=args.overwrite)
    except FileExistsError as error:
        print(f"Erreur : {error}", file=sys.stderr)
        return 1
    print(f"{len(scenarios)} scénarios générés (graine {args.seed}) dans {folder}")
    return 0
