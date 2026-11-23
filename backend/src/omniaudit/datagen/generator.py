"""Deterministic generation of audit scenarios, clean or with one labelled anomaly."""

import random
from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal

from omniaudit.datagen.anomalies import apply_anomaly
from omniaudit.datagen.builder import build_scenario
from omniaudit.datagen.models import ANOMALY_TYPES, AnomalyType, DatasetStatistics, Scenario
from omniaudit.datagen.plan import draw_plan


def generate_scenario(seed: int, index: int, anomaly: AnomalyType | None = None) -> Scenario:
    """Generate the scenario number ``index`` (1-based) of the dataset ``seed``.

    Without ``anomaly`` the case is clean. With one, the clean case is transformed by that
    anomaly (drawn from a separate random stream) and carries exactly one label. The result
    depends only on the arguments.
    """
    if index < 1:
        raise ValueError("L'indice du scénario doit être supérieur ou égal à 1")
    if anomaly is not None and anomaly not in ANOMALY_TYPES:
        raise ValueError(f"Type d'anomalie inconnu : {anomaly!r}")
    plan = draw_plan(seed, index)
    if anomaly is not None:
        plan = apply_anomaly(plan, anomaly)
    return build_scenario(plan)


def _check_dataset_arguments(
    count: int, clean_ratio: Decimal, anomaly_types: Sequence[AnomalyType]
) -> None:
    """Refuse invalid dataset arguments with a French message."""
    if count < 1:
        raise ValueError("Le nombre de scénarios doit être supérieur ou égal à 1")
    if not isinstance(clean_ratio, Decimal):
        raise ValueError("La proportion de cas sans anomalie doit être un Decimal")
    if not clean_ratio.is_finite() or not Decimal(0) <= clean_ratio <= Decimal(1):
        raise ValueError("La proportion de cas sans anomalie doit être comprise entre 0 et 1")
    unknown = [t for t in anomaly_types if t not in ANOMALY_TYPES]
    if unknown:
        raise ValueError(f"Types d'anomalie inconnus : {', '.join(map(str, unknown))}")
    if len(set(anomaly_types)) != len(anomaly_types):
        raise ValueError("Types d'anomalie en double")
    if not anomaly_types and clean_ratio != 1:
        raise ValueError(
            "Au moins un type d'anomalie est requis si la proportion est inférieure à 1"
        )


def _allocate(
    seed: int, count: int, clean_ratio: Decimal, anomaly_types: Sequence[AnomalyType]
) -> dict[int, AnomalyType]:
    """Anomaly type of every anomalous index; the other indexes are clean.

    The clean indexes are the first of a seeded shuffle, the types are spread evenly
    (per-type counts differ by at most one) in a seeded order.
    """
    clean_count = int((count * clean_ratio).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    rng = random.Random(f"{seed}:allocation")
    indexes = list(range(1, count + 1))
    rng.shuffle(indexes)
    anomalous = indexes[clean_count:]
    if not anomalous:
        return {}
    order = list(anomaly_types)
    rng.shuffle(order)
    types = [order[i % len(order)] for i in range(len(anomalous))]
    rng.shuffle(types)
    return dict(zip(anomalous, types, strict=True))


def generate_dataset(
    seed: int,
    count: int,
    *,
    clean_ratio: Decimal = Decimal("0.30"),
    anomaly_types: Sequence[AnomalyType] = ANOMALY_TYPES,
) -> list[Scenario]:
    """Generate ``count`` scenarios (indexes ``1..count``) mixing clean and anomalous cases.

    ``clean_ratio`` (a ``Decimal`` in [0, 1]) gives the share of clean cases, rounded half up.
    The other cases receive the requested ``anomaly_types`` in balanced numbers.
    """
    _check_dataset_arguments(count, clean_ratio, anomaly_types)
    allocation = _allocate(seed, count, clean_ratio, anomaly_types)
    return [generate_scenario(seed, i, allocation.get(i)) for i in range(1, count + 1)]


def compute_statistics(scenarios: Sequence[Scenario]) -> DatasetStatistics:
    """Count clean and anomalous scenarios and the anomalies per type (all types, in order)."""
    by_type: dict[AnomalyType, int] = dict.fromkeys(ANOMALY_TYPES, 0)
    for scenario in scenarios:
        for label in scenario.anomalies:
            by_type[label.type] += 1
    clean = sum(1 for s in scenarios if s.is_clean)
    return DatasetStatistics(
        total=len(scenarios), clean=clean, anomalous=len(scenarios) - clean, by_type=by_type
    )
