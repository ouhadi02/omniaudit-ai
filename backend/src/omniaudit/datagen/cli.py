"""Command line of the generator: ``python -m omniaudit.datagen --seed 42 --count 20``."""

import argparse
import sys
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path

from omniaudit.datagen.generator import compute_statistics, generate_dataset
from omniaudit.datagen.invoice_pdf import LAYOUTS, select_layout
from omniaudit.datagen.models import ANOMALY_TYPES, AnomalyType
from omniaudit.datagen.writer import write_dataset
from omniaudit.shared.schemas import Invoice


def _positive_int(text: str) -> int:
    """Argparse type: an integer greater than or equal to 1."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"entier attendu, reçu {text!r}") from None
    if value < 1:
        raise argparse.ArgumentTypeError("le nombre de scénarios doit être supérieur ou égal à 1")
    return value


def _ratio(text: str) -> Decimal:
    """Argparse type: a decimal number between 0 and 1."""
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise argparse.ArgumentTypeError(f"nombre décimal attendu, reçu {text!r}") from None
    if not value.is_finite() or not Decimal(0) <= value <= Decimal(1):
        raise argparse.ArgumentTypeError("la proportion doit être comprise entre 0 et 1")
    return value


def _types(text: str) -> list[AnomalyType]:
    """Argparse type: a comma-separated list of distinct anomaly types."""
    names = [name.strip() for name in text.split(",")]
    unknown = [name for name in names if name not in ANOMALY_TYPES]
    if unknown:
        raise argparse.ArgumentTypeError(
            f"type d'anomalie inconnu : {', '.join(unknown)} (types possibles : "
            f"{', '.join(ANOMALY_TYPES)})"
        )
    if len(set(names)) != len(names):
        raise argparse.ArgumentTypeError("type d'anomalie en double")
    return [name for name in ANOMALY_TYPES if name in names]


def main(argv: list[str] | None = None) -> int:
    """Generate a dataset and write it to disk; return the process exit code."""
    parser = argparse.ArgumentParser(
        prog="python -m omniaudit.datagen",
        description="Génère un jeu de scénarios d'audit synthétiques, avec ou sans anomalie.",
    )
    parser.add_argument("--seed", type=int, default=42, help="graine de génération (défaut : 42)")
    parser.add_argument(
        "--count", type=_positive_int, default=10, help="nombre de scénarios (défaut : 10)"
    )
    parser.add_argument(
        "--clean-ratio",
        type=_ratio,
        default=Decimal("0.30"),
        help="proportion de scénarios sans anomalie, de 0 à 1 (défaut : 0.30)",
    )
    parser.add_argument(
        "--types",
        type=_types,
        default=list(ANOMALY_TYPES),
        help="types d'anomalie à injecter, séparés par des virgules (défaut : les huit types)",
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
    parser.add_argument("--no-pdf", action="store_true", help="ne pas générer les PDF des factures")
    args = parser.parse_args(argv)
    scenarios = generate_dataset(
        args.seed, args.count, clean_ratio=args.clean_ratio, anomaly_types=args.types
    )
    try:
        folder = write_dataset(
            scenarios,
            args.output,
            overwrite=args.overwrite,
            clean_ratio=args.clean_ratio,
            anomaly_types=args.types,
            render_pdf=not args.no_pdf,
        )
    except FileExistsError as error:
        print(f"Erreur : {error}", file=sys.stderr)
        return 1
    stats = compute_statistics(scenarios)
    print(f"{len(scenarios)} scénarios générés (graine {args.seed}) dans {folder}")
    print(f"Sans anomalie : {stats.clean}")
    print(f"Avec anomalie : {stats.anomalous}")
    for name, number in stats.by_type.items():
        print(f"  {name} : {number}")
    if not args.no_pdf:
        counts = Counter(
            select_layout(s.invoice.data) for s in scenarios if isinstance(s.invoice.data, Invoice)
        )
        print("Mises en page des factures :")
        for layout in LAYOUTS:
            print(f"  {layout} : {counts[layout]}")
    return 0
