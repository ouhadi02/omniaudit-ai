"""Validation issues, tolerances and result types."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import ConfigDict, Field

from omniaudit.shared.schemas import DecimalValue, ExtractedDocument, SchemaModel

RuleId = Literal["V01", "V02", "V03", "V04", "V05", "V06", "V07", "V08", "V09", "V10"]
"""Identifier of a validation rule of the field specification (section 6)."""

IssueCode = Literal[
    "MISSING_REQUIRED_FIELD",
    "INVALID_CURRENCY",
    "DUE_DATE_BEFORE_INVOICE_DATE",
    "LINE_TOTAL_MISMATCH",
    "SUBTOTAL_MISMATCH",
    "TOTAL_MISMATCH",
    "NEGATIVE_VALUE",
    "UNKNOWN_UNIT",
    "MISSING_PO_NUMBER",
    "SCHEMA_VALIDATION_ERROR",
]
"""Machine-readable code of a validation issue."""

Severity = Literal["warning", "error"]

RULE_CODES: dict[RuleId, IssueCode] = {
    "V01": "MISSING_REQUIRED_FIELD",
    "V02": "INVALID_CURRENCY",
    "V03": "DUE_DATE_BEFORE_INVOICE_DATE",
    "V04": "LINE_TOTAL_MISMATCH",
    "V05": "SUBTOTAL_MISMATCH",
    "V06": "TOTAL_MISMATCH",
    "V07": "NEGATIVE_VALUE",
    "V08": "UNKNOWN_UNIT",
    "V09": "MISSING_PO_NUMBER",
    "V10": "SCHEMA_VALIDATION_ERROR",
}
"""Issue code attached to each rule."""

RULE_SEVERITIES: dict[RuleId, Severity] = {
    "V01": "warning",
    "V02": "error",
    "V03": "error",
    "V04": "warning",
    "V05": "warning",
    "V06": "warning",
    "V07": "error",
    "V08": "warning",
    "V09": "warning",
    "V10": "error",
}
"""Severity attached to each rule."""


class ValidationIssue(SchemaModel):
    """One problem found by a validation rule."""

    model_config = ConfigDict(frozen=True)

    rule: RuleId
    code: IssueCode
    severity: Severity
    path: tuple[str | int, ...]
    message: str
    expected: DecimalValue | None = None
    actual: DecimalValue | None = None

    @property
    def json_path(self) -> str:
        """JSON path of the field: ``$.data...`` (``$...`` for V10, relative to the envelope)."""
        text = "$" if self.rule == "V10" else "$.data"
        for part in self.path:
            text += f"[{part}]" if isinstance(part, int) else f".{part}"
        return text

    def as_text(self) -> str:
        """Return the text written to the envelope ``warnings`` list."""
        return f"{self.code} {self.json_path} : {self.message}"


def make_issue(
    rule: RuleId,
    path: tuple[str | int, ...],
    message: str,
    *,
    expected: Decimal | None = None,
    actual: Decimal | None = None,
) -> ValidationIssue:
    """Build an issue with the code and severity defined for ``rule``."""
    return ValidationIssue(
        rule=rule,
        code=RULE_CODES[rule],
        severity=RULE_SEVERITIES[rule],
        path=path,
        message=message,
        expected=expected,
        actual=actual,
    )


class ValidationTolerances(SchemaModel):
    """Absolute tolerances of the arithmetic rules. A difference equal to the tolerance passes."""

    model_config = ConfigDict(frozen=True)

    line_total: Annotated[DecimalValue, Field(ge=0)] = Decimal("0.01")
    subtotal: Annotated[DecimalValue, Field(ge=0)] = Decimal("0.01")
    total: Annotated[DecimalValue, Field(ge=0)] = Decimal("0.01")


DEFAULT_TOLERANCES = ValidationTolerances()
"""Starting tolerances (0.01) of the field specification."""


class ValidationResult(SchemaModel):
    """Outcome of a validation: the resulting document (if any) and the issues found."""

    model_config = ConfigDict(frozen=True)

    document: ExtractedDocument | None
    issues: list[ValidationIssue]

    @property
    def warnings(self) -> list[ValidationIssue]:
        """Issues of severity ``warning``."""
        return [issue for issue in self.issues if issue.severity == "warning"]

    @property
    def errors(self) -> list[ValidationIssue]:
        """Issues of severity ``error``."""
        return [issue for issue in self.issues if issue.severity == "error"]

    @property
    def is_valid(self) -> bool:
        """True when no issue has severity ``error``."""
        return not self.errors
