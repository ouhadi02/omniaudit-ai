"""Deterministic normalisation of raw dataset annotations into :class:`FieldTruth`.

Every function takes the annotation as found in the dataset (``None`` means absent) and returns a
``FieldTruth``: ``missing`` for an absent or blank annotation, ``invalid`` (value ``None``, raw text
kept, French warning) for an annotation that cannot be read without guessing, ``ok`` otherwise.
"""

import datetime as dt
import re

from omniaudit.datasets.groundtruth import FIELD_KINDS, FieldTruth
from omniaudit.documents.validation.currencies import ISO_4217_CODES

_MONTHS: dict[str, int] = {}
for _number, _names in enumerate(
    (
        ("jan", "january"),
        ("feb", "february"),
        ("mar", "march"),
        ("apr", "april"),
        ("may",),
        ("jun", "june"),
        ("jul", "july"),
        ("aug", "august"),
        ("sep", "sept", "september"),
        ("oct", "october"),
        ("nov", "november"),
        ("dec", "december"),
    ),
    start=1,
):
    for _name in _names:
        _MONTHS[_name] = _number

# Each pattern requires the date to be a whole token: no digit or separator glued to it.
_NOT_AFTER = r"(?<![A-Za-z\d])(?<!\d[/.\-])"
_NOT_BEFORE = r"(?![A-Za-z\d])(?![/.\-]\d)"
_NUMERIC_DMY = re.compile(
    rf"{_NOT_AFTER}(\d{{1,2}})([/.\-])(\d{{1,2}})\2(\d{{4}}|\d{{2}}){_NOT_BEFORE}"
)
_NUMERIC_YMD = re.compile(rf"{_NOT_AFTER}(\d{{4}})([/.\-])(\d{{1,2}})\2(\d{{1,2}}){_NOT_BEFORE}")
_COMPACT = re.compile(r"(?<![A-Za-z\d])(\d{4})(\d{2})(\d{2})(?![A-Za-z\d])")
_NAMED_MONTH = re.compile(
    r"(?<![A-Za-z\d])(\d{1,2})[\s.\-/]*([A-Za-z]{3,9})[\s.,\-/]*(\d{4}|\d{2})(?![A-Za-z\d])"
)

_DECIMAL = re.compile(r"\d+(\.\d+)?")
_THOUSANDS = re.compile(r"\d{1,3}(,\d{3})+")
_EDGE_NOISE_START = re.compile(r"^[A-Za-z$\s]+")
_EDGE_NOISE_END = re.compile(r"[A-Za-z$\s]+$")
_CURRENCY = re.compile(r"[A-Za-z]{3}")


def _missing() -> FieldTruth:
    """A field absent or blank in the annotation."""
    return FieldTruth(status="missing")


def _invalid(raw: str, warning: str) -> FieldTruth:
    """An annotation that cannot be normalised."""
    return FieldTruth(raw_text=raw, status="invalid", warning=warning)


def _is_blank(raw: str | None) -> bool:
    """Whether the annotation is absent or only whitespace."""
    return raw is None or not raw.strip()


def normalize_text(raw: str | None) -> FieldTruth:
    """Collapse internal whitespace to one space and strip; case is kept."""
    if raw is None or _is_blank(raw):
        return _missing()
    return FieldTruth(value=" ".join(raw.split()), raw_text=raw, status="ok")


def _year(text: str) -> int:
    """Four-digit year, or ``20yy`` for a two-digit year."""
    return int(text) if len(text) == 4 else 2000 + int(text)


def _candidate_dates(text: str, day_first: bool) -> tuple[set[dt.date], bool]:
    """Every whole-token date found in the text, and whether a token was not a real date."""
    found: set[dt.date] = set()
    rejected = False

    def add(year: int, month: int, day: int) -> None:
        nonlocal rejected
        try:
            found.add(dt.date(year, month, day))
        except ValueError:
            rejected = True

    for match in _NUMERIC_DMY.finditer(text):
        first, second = int(match.group(1)), int(match.group(3))
        day, month = (first, second) if day_first else (second, first)
        add(_year(match.group(4)), month, day)
    for match in _NUMERIC_YMD.finditer(text):
        add(int(match.group(1)), int(match.group(3)), int(match.group(4)))
    for match in _COMPACT.finditer(text):
        add(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    for match in _NAMED_MONTH.finditer(text):
        month = _MONTHS.get(match.group(2).lower())
        if month is not None:
            add(_year(match.group(3)), month, int(match.group(1)))
    return found, rejected


def normalize_date(raw: str | None, *, day_first: bool = True) -> FieldTruth:
    """Read a date as ``YYYY-MM-DD``; two-digit years mean ``20yy``.

    Numeric ``a/b/c`` dates are read day first unless ``day_first`` is false: this is the only
    rule used to choose between two readings. A value with no recognised date, a date that does
    not exist, or several different dates is ``invalid``.
    """
    if raw is None or _is_blank(raw):
        return _missing()
    found, rejected = _candidate_dates(raw, day_first)
    if rejected and found:
        return _invalid(raw, "date inexistante et autre date dans l'annotation")
    if len(found) == 1:
        return FieldTruth(value=next(iter(found)).isoformat(), raw_text=raw, status="ok")
    if len(found) > 1:
        return _invalid(raw, "plusieurs dates différentes dans l'annotation")
    if rejected:
        return _invalid(raw, "date inexistante dans le calendrier")
    return _invalid(raw, "format de date non reconnu")


def normalize_amount(raw: str | None) -> FieldTruth:
    """Read a non-negative amount as a decimal string, digits kept as written.

    Currency markers and letters around the number are dropped (``RM 9.00``), thousands commas
    are removed (``1,234.50``) and a single comma followed by one or two digits is a decimal comma
    (``9,50``). Anything else (negative, no digits, mixed separators) is ``invalid``.
    """
    if raw is None or _is_blank(raw):
        return _missing()
    text = _EDGE_NOISE_END.sub("", _EDGE_NOISE_START.sub("", raw.strip()))
    text = "".join(text.split())
    if not text or not re.fullmatch(r"[\d.,]+", text):
        return _invalid(raw, "montant illisible")
    if "." in text:
        head, _, tail = text.partition(".")
        if "," in text and not (_THOUSANDS.fullmatch(head) and "," not in tail):
            return _invalid(raw, "séparateurs du montant ambigus")
        text = text.replace(",", "")
    elif "," in text:
        if text.count(",") == 1 and re.fullmatch(r"\d+,\d{1,2}", text):
            text = text.replace(",", ".")
        elif _THOUSANDS.fullmatch(text):
            text = text.replace(",", "")
        else:
            return _invalid(raw, "séparateurs du montant ambigus")
    if not _DECIMAL.fullmatch(text):
        return _invalid(raw, "montant illisible")
    return FieldTruth(value=text, raw_text=raw, status="ok")


def normalize_currency(raw: str | None) -> FieldTruth:
    """Read a three-letter ISO 4217 code, upper-cased."""
    if raw is None or _is_blank(raw):
        return _missing()
    code = raw.strip()
    if not _CURRENCY.fullmatch(code) or code.upper() not in ISO_4217_CODES:
        return _invalid(raw, "code de devise non reconnu (ISO 4217 attendu)")
    return FieldTruth(value=code.upper(), raw_text=raw, status="ok")


def normalize_field(path: str, raw: str | None) -> FieldTruth:
    """Normalise an annotation according to the kind of the shared field ``path``."""
    kind = FIELD_KINDS[path]
    if kind == "date":
        return normalize_date(raw)
    if kind == "decimal":
        return normalize_amount(raw)
    if kind == "currency":
        return normalize_currency(raw)
    return normalize_text(raw)


_IDR_BODY = re.compile(r"\d+(?:[., ]\d+)*")
_IDR_PREFIX = re.compile(r"(?:rp\.?|idr)\s*", re.IGNORECASE)
_QUANTITY = re.compile(r"(?:[xX]\s*)?(\d+(?:[.,]\d+)?)\s*(?:[A-Za-z]+)?")


def _idr_body(raw: str) -> str:
    """The number of an IDR amount without bracket, ``@`` and currency prefix, spaces stripped."""
    text = raw.strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1].strip()
    if text.startswith("@"):
        text = text[1:].strip()
    return _IDR_PREFIX.sub("", text, count=1).strip() if _IDR_PREFIX.match(text) else text


def _idr_value(body: str) -> str | None:
    """Plain decimal text of an IDR number written with ``.``, ``,`` or space separators."""
    if not _IDR_BODY.fullmatch(body):
        return None
    groups = re.split(r"[., ]", body)
    separators = re.findall(r"[., ]", body)
    if not separators:
        return body
    decimal = ""
    if len(groups[-1]) in (1, 2):
        if separators[-1] == " ":
            return None
        decimal = groups[-1]
        integer_groups, thousands = groups[:-1], separators[:-1]
        if thousands and separators[-1] in thousands:
            return None
    elif len(groups[-1]) == 3:
        integer_groups, thousands = groups, separators
    else:
        return None
    if len(set(thousands)) > 1:
        return None
    if thousands and not (
        1 <= len(integer_groups[0]) <= 3 and all(len(group) == 3 for group in integer_groups[1:])
    ):
        return None
    integer = "".join(integer_groups)
    return f"{integer}.{decimal}" if decimal else integer


def normalize_idr_amount(raw: str | None) -> FieldTruth:
    """Read an Indonesian rupiah amount as a decimal string, digits kept as written.

    Accepts a leading ``Rp`` / ``Rp.`` / ``IDR``, a leading ``@``, one pair of ``[...]`` and
    ``.``, ``,`` or a space as thousands separator (a group of exactly three digits). A last
    separator followed by one or two digits is the decimal separator (``9.999,99`` gives
    ``9999.99``). Negative values, parentheses, trailing signs, letters and broken digit groups
    (``1,00,000``) are ``invalid``: nothing is guessed.
    """
    if raw is None or _is_blank(raw):
        return _missing()
    value = _idr_value(_idr_body(raw))
    if value is None:
        return _invalid(raw, "montant en roupies illisible")
    return FieldTruth(value=value, raw_text=raw, status="ok")


def normalize_quantity(raw: str | None) -> FieldTruth:
    """Read a quantity as a decimal string, digits kept as written.

    A leading or trailing ``x`` / ``X`` multiplier marker and a trailing alphabetic unit
    (``2Prs``) are dropped; the rest is digits with at most one ``.`` or ``,`` decimal
    separator. Zero is allowed; anything else is ``invalid``.
    """
    if raw is None or _is_blank(raw):
        return _missing()
    text = raw.strip()
    match = _QUANTITY.fullmatch(text)
    if match is None:
        return _invalid(raw, "quantité illisible")
    return FieldTruth(value=match.group(1).replace(",", "."), raw_text=raw, status="ok")
