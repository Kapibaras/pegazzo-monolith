from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.documents.extraction.base import ExtractionResult
from app.documents.registry import get_doc_type_spec
from app.documents.validation.acceptance import ISO_DATE, evaluate_acceptance, expiry_date
from app.documents.validation.consistency import distrusted_fields, inconsistent_key_fields
from app.documents.validation.cross_checks import run_cross_checks
from app.documents.validation.engine import TRUSTED_CHECKS, FieldResult, Level1Result, key_fields_of
from app.documents.validation.initials import name_initials_mismatches
from app.documents.validation.mapping import build_prefill, form_mapping, mapping_sources
from app.enum.document import FieldCheck, RejectionReason, ValidationReason, ValidationWarningCode


@dataclass(frozen=True)
class ValidationWarning:
    """A warning for the form: stable code, extracted field, form fields it fills and level-1 reason."""

    code: ValidationWarningCode
    field: str | None = None
    reason: ValidationReason | None = None
    form_fields: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Serializable form; `form_fields` is always present, the other attributes only when set."""
        data: dict[str, Any] = {"code": self.code.value}
        if self.field is not None:
            data["field"] = self.field
        data["form_fields"] = list(self.form_fields)
        if self.reason is not None:
            data["reason"] = self.reason.value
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


def _failed_form_fields(fields: Mapping[str, FieldResult], mapping: Mapping[str, Any]) -> list[ValidationWarning]:
    sources = {name for source in mapping.values() for name in mapping_sources(source)[0]}
    return [
        ValidationWarning(ValidationWarningCode.FIELD_FAILED, name, result.reason)
        for name, result in fields.items()
        if result.check is FieldCheck.FAIL and name in sources
    ]


def _unverified_prefilled(
    fields: Mapping[str, FieldResult],
    mapping: Mapping[str, Any],
    prefill: Mapping[str, str | int],
) -> list[ValidationWarning]:
    names = dict.fromkeys(name for form_field in prefill for name in mapping_sources(mapping[form_field])[0])
    return [
        ValidationWarning(ValidationWarningCode.FIELD_UNVERIFIED, name)
        for name in names
        if (result := fields.get(name)) is not None and result.value is not None and result.check is FieldCheck.UNVERIFIED
    ]


def _with_form_fields(warnings: list[ValidationWarning], mapping: Mapping[str, Any]) -> list[ValidationWarning]:
    filled_by: dict[str, list[str]] = {}
    for form_field, source in mapping.items():
        for name in mapping_sources(source)[0]:
            filled_by.setdefault(name, []).append(form_field)
    return [replace(warning, form_fields=tuple(filled_by.get(warning.field or "", []))) for warning in warnings]


def _too_old(max_age: Mapping[str, Any] | None, fields: Mapping[str, FieldResult]) -> list[ValidationWarning]:
    if not max_age:
        return []
    result = fields.get(max_age["field"])
    if result is None or result.check not in TRUSTED_CHECKS or not ISO_DATE.fullmatch(str(result.value)):
        return []
    oldest = datetime.now(UTC).date() - timedelta(days=max_age["days"])
    if date.fromisoformat(result.value) >= oldest:
        return []
    return [ValidationWarning(ValidationWarningCode.DOCUMENT_TOO_OLD, max_age["field"])]


def _distrust_inconsistent(level1: Level1Result, consistency: list[dict]) -> dict[str, FieldResult]:
    trusted = {name: result.value for name, result in level1.fields.items() if result.check in TRUSTED_CHECKS}
    fields = dict(level1.fields)
    for name, reason in distrusted_fields(consistency, trusted).items():
        fields[name] = replace(fields[name], check=FieldCheck.FAIL, reason=reason)
    return fields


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
    A failing consistency check rejects the document when one of its fields is a key field; otherwise its
    `distrust` field, if any, is not prefilled nor cross-checked. A cross-check conflict rejects the document
    (`cross_check_conflict`). Only failures and unverified values of fields that fill the form are warned, plus
    a code (CURP) that does not start with the initials of the read names (`name_initials_mismatch`, a warning
    only) and a date older than the `max_age` of the type (`document_too_old`, a warning only). A document that
    is not acceptable gets no prefill and no warnings.
    """
    spec = get_doc_type_spec(declared_type) or {}
    validation = spec.get("validation", {})
    key_fields = [name for name in key_fields_of(validation, level1.fields) if name in level1.fields]
    fields = _distrust_inconsistent(level1, validation.get("consistency", []))
    fields, conflicts = run_cross_checks(validation.get("cross_checks", []), fields, key_fields, siblings or {}, entity)
    trusted = {name: result.value for name, result in level1.fields.items() if result.check in TRUSTED_CHECKS}
    inconsistent = inconsistent_key_fields(validation.get("consistency", []), trusted, key_fields)
    rejection_reason, rejected_fields = evaluate_acceptance(level1, key_fields, inconsistent)
    if rejection_reason is None and conflicts:
        rejection_reason, rejected_fields = RejectionReason.CROSS_CHECK_CONFLICT, conflicts
    prefill: dict[str, str | int] = {}
    warnings: list[ValidationWarning] = []
    if rejection_reason is None:
        mapping = form_mapping(declared_type, entity_type, fields)
        warnings = _failed_form_fields(fields, mapping)
        prefill, insurer_warnings = build_prefill(mapping, fields, insurer_catalog)
        warnings.extend(_unverified_prefilled(fields, mapping, prefill))
        warnings.extend(ValidationWarning(code, field) for code, field in insurer_warnings)
        warnings.extend(
            ValidationWarning(ValidationWarningCode.NAME_INITIALS_MISMATCH, field)
            for field in name_initials_mismatches(validation.get("name_initials", []), fields)
        )
        warnings.extend(_too_old(validation.get("max_age"), fields))
        warnings = _with_form_fields(warnings, mapping)
    return AnalysisValidationResult(
        fields=fields,
        prefill=prefill,
        warnings=warnings,
        expiry_date=expiry_date(spec, level1, extraction),
        acceptable=rejection_reason is None,
        rejection_reason=rejection_reason,
        rejected_fields=rejected_fields,
    )
