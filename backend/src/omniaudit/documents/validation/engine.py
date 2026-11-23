"""Document validation: applies rules V01-V09 and the consequences defined by the spec (V10 too)."""

from typing import Any

from pydantic import ValidationError

from omniaudit.documents.validation.issues import (
    DEFAULT_TOLERANCES,
    ValidationIssue,
    ValidationResult,
    ValidationTolerances,
    make_issue,
)
from omniaudit.documents.validation.rules import (
    check_currency,
    check_dates,
    check_grand_total,
    check_line_totals,
    check_non_negative,
    check_po_reference,
    check_required_fields,
    check_subtotal,
    check_units,
)
from omniaudit.documents.validation.units import normalize_unit
from omniaudit.shared.schemas import ExtractedDocument

_INVALIDATING_RULES = frozenset({"V02", "V03", "V07"})


def _run_rules(
    document: ExtractedDocument, tolerances: ValidationTolerances
) -> list[ValidationIssue]:
    """Run V01-V09 in rule order on the document payload."""
    data = document.data
    if data is None:
        return []
    return [
        *check_required_fields(data),
        *check_currency(data),
        *check_dates(data),
        *check_line_totals(data, tolerances),
        *check_subtotal(data, tolerances),
        *check_grand_total(data, tolerances),
        *check_non_negative(data),
        *check_units(data),
        *check_po_reference(data),
    ]


def validate_document(
    document: ExtractedDocument, tolerances: ValidationTolerances = DEFAULT_TOLERANCES
) -> ValidationResult:
    """Apply rules V01-V09 and return a new document with their consequences.

    Fields breaking V02, V03 or V07 get the status ``invalid``, line units are normalized
    (unknown ones become ``OTHER``) and the text of each issue is appended to ``warnings``.
    The input is never modified, and validating the result again changes nothing.
    """
    issues = _run_rules(document, tolerances)
    if document.data is None:
        return ValidationResult(document=document.model_copy(deep=True), issues=issues)

    raw: dict[str, Any] = document.model_dump()
    for issue in issues:
        if issue.rule in _INVALIDATING_RULES:
            node: Any = raw["data"]
            for part in issue.path:
                node = node[part]
            node["status"] = "invalid"
    for line in raw["data"]["line_items"]:
        if line["unit"]["value"] is not None:
            line["unit"]["value"] = normalize_unit(line["unit"]["value"])
    for issue in issues:
        text = issue.as_text()
        if text not in raw["warnings"]:
            raw["warnings"].append(text)
    return ValidationResult(document=ExtractedDocument.model_validate(raw), issues=issues)


def validate_document_json(
    raw: str | bytes, tolerances: ValidationTolerances = DEFAULT_TOLERANCES
) -> ValidationResult:
    """V10: parse a JSON document against the shared schema, then apply ``validate_document``.

    Never raises for bad input: each schema error becomes a ``SCHEMA_VALIDATION_ERROR`` issue
    and ``document`` is ``None``.
    """
    try:
        document = ExtractedDocument.model_validate_json(raw)
    except ValidationError as exc:
        issues = [
            make_issue(
                "V10",
                tuple(error["loc"]),
                f"Document non conforme au schéma : {error['msg']}",
            )
            for error in exc.errors()
        ]
        return ValidationResult(document=None, issues=issues)
    return validate_document(document, tolerances)
