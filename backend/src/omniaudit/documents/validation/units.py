"""Normalized units of measure (rule V08)."""

import unicodedata

UNIT_CODES = frozenset({"PCE", "KG", "L", "M", "BOX", "PAL", "H", "OTHER"})
"""Normalized unit codes of the field specification."""

_ALIASES: dict[str, tuple[str, ...]] = {
    "PCE": ("pce", "pc", "pcs", "piece", "pieces", "u", "unite", "unites"),
    "KG": ("kg", "kgs", "kilo", "kilogramme", "kilogrammes"),
    "L": ("l", "litre", "litres", "lt"),
    "M": ("m", "metre", "metres"),
    "BOX": ("box", "boite", "boites", "carton", "cartons"),
    "PAL": ("pal", "palette", "palettes"),
    "H": ("h", "heure", "heures", "hr"),
    "OTHER": ("other",),
}
_LOOKUP = {alias: code for code, aliases in _ALIASES.items() for alias in aliases}


def _fold(text: str) -> str:
    """Strip, lowercase and remove accents."""
    decomposed = unicodedata.normalize("NFKD", text.strip())
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def normalize_unit(text: str) -> str:
    """Return the normalized unit code for a code or a known alias, ``"OTHER"`` otherwise.

    Matching ignores case, accents and surrounding spaces. Ambiguous tokens
    (``ml``, ``t``, ``m2``, ``m3``) are not mapped.
    """
    return _LOOKUP.get(_fold(text), "OTHER")
