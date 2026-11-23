"""Parties (supplier, buyer) and the normalization of their names."""

import re
import unicodedata
from typing import Self

from pydantic import model_validator

from omniaudit.shared.schemas.fields import ExtractedField
from omniaudit.shared.schemas.types import SchemaModel

_LEGAL_FORMS = frozenset(
    {
        "sa",
        "sarl",
        "sarlau",
        "sas",
        "sasu",
        "eurl",
        "snc",
        "scs",
        "ltd",
        "llc",
        "inc",
        "gmbh",
        "plc",
        "co",
    }
)
_PUNCTUATION = re.compile(r"[^\w\s]|_")


def normalize_party_name(name: str) -> str:
    """Return the comparison form of a party name.

    Accents are removed, case is folded, punctuation is dropped and legal-form
    tokens (SARL, SA, Ltd, ...) are removed.
    """
    decomposed = unicodedata.normalize("NFKD", name)
    text = "".join(c for c in decomposed if not unicodedata.combining(c)).lower()
    text = _PUNCTUATION.sub(" ", text.replace(".", ""))
    return " ".join(token for token in text.split() if token not in _LEGAL_FORMS)


class Party(SchemaModel):
    """A supplier or a buyer."""

    name: ExtractedField[str]
    normalized_name: str
    tax_id: ExtractedField[str] | None = None
    address: ExtractedField[str] | None = None
    country: ExtractedField[str] | None = None
    iban: ExtractedField[str] | None = None

    @model_validator(mode="after")
    def _check_normalized_name(self) -> Self:
        """The normalized name must be derived from the extracted name."""
        expected = "" if self.name.value is None else normalize_party_name(self.name.value)
        if self.normalized_name != expected:
            raise ValueError(f"normalized_name incohérent : attendu {expected!r}")
        return self
