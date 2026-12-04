from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from app.documents.extraction.base import ExtractionResult
from app.documents.registry import get_doc_type_spec
from app.documents.validation.acceptance import evaluate_acceptance, expiry_date
from app.documents.validation.cross_checks import run_cross_checks
from app.documents.validation.engine import FieldResult, Level1Result
from app.documents.validation.mapping import build_prefill, form_mapping
from app.enum.document import FieldCheck, RejectionReason, ValidationReason, ValidationWarningCode


@dataclass(frozen=True)
class ValidationWarning:
    """A warning for the form: stable code, field, level-1 reason and source of the cross-check reference."""

    code: ValidationWarningCode
    field: str | None = None
    reason: ValidationReason | None = None
    source: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serializable form; only the attributes that are set."""
        data: dict[str, Any] = {"code": self.code.value}
        if self.field is not None:
            data["field"] = self.field
        if self.reason is not None:
            data["reason"] = self.reason.value
        if self.source is not None:
            data["source"] = self.source
        return data


@dataclass(frozen=True)
class AnalysisValidationResult:
    """Level-2 result of one analysis: checked fields, form prefill, warnings, expiry and acceptance."""

    fields: dict[str, FieldResult]
    prefill: dict[str, str | int]
    warnings: list[ValidationWarning]
    expiry_date: str | None
    acceptable: bool
    rejection_reason: RejectionReason | None
    rejected_fields: list[str]

    def to_dict(self) -> dict[str, Any]:
        """Serializable form persisted by the analysis endpoint."""
        return {
            "fields": {name: result.to_dict() for name, result in self.fields.items()},
            "prefill": self.prefill,
            "warnings": [warning.to_dict() for warning in self.warnings],
            "expiry_date": self.expiry_date,
            "acceptable": self.acceptable,
            "rejection_reason": self.rejection_reason.value if self.rejection_reason else None,
            "rejected_fields": self.rejected_fields,
        }


def _level1_warnings(level1: Level1Result, rejected: set[str]) -> list[ValidationWarning]:
    warnings = [
        ValidationWarning(ValidationWarningCode.FIELD_FAILED, name, result.reason)
        for name, result in level1.fields.items()
        if result.check is FieldCheck.FAIL and name not in rejected
    ]
    warnings.extend(
        ValidationWarning(ValidationWarningCode.INCONSISTENT_DOCUMENT, reason=reason)
        for reason in level1.reasons
        if reason is not ValidationReason.TYPE_MISMATCH
    )
    return warnings


def validate_level2(
    level1: Level1Result,
    extraction: ExtractionResult,
    declared_type: str,
    *,
    entity_type: str,
    siblings: Mapping[str, Level1Result] | None = None,
    entity: Mapping[str, Any] | None = None,
    insurer_catalog: Iterable[tuple[int, str]] = (),
) -> AnalysisValidationResult:
    """Cross-check, accept and map one analysis to the form of *entity_type*.

    *siblings* are the level-1 results of the other documents of the same registration, keyed by document type;
    *entity* holds the form fields of the existing entity; *insurer_catalog* is `(id, name)` of the insurers.
    A document that is not acceptable gets no prefill.
    """
    spec = get_doc_type_spec(declared_type) or {}
    validation = spec.get("validation", {})
    key_fields = validation.get("key_fields", [])
    fields, findings = run_cross_checks(validation.get("cross_checks", []), level1.fields, key_fields, siblings or {}, entity)
    rejection_reason, rejected_fields = evaluate_acceptance(level1, key_fields)
    warnings = _level1_warnings(level1, set(rejected_fields))
    warnings.extend(ValidationWarning(finding.code, finding.field, source=finding.source) for finding in findings)
    prefill: dict[str, str | int] = {}
    if rejection_reason is None:
        prefill, insurer_warnings = build_prefill(form_mapping(declared_type, entity_type), fields, insurer_catalog)
        warnings.extend(ValidationWarning(code, field) for code, field in insurer_warnings)
    return AnalysisValidationResult(
        fields=fields,
        prefill=prefill,
        warnings=warnings,
        expiry_date=expiry_date(spec, level1, extraction),
        acceptable=rejection_reason is None,
        rejection_reason=rejection_reason,
        rejected_fields=rejected_fields,
    )
