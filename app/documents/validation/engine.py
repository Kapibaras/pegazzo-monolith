from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.documents.extraction.base import ExtractionResult
from app.documents.registry import get_doc_type_spec
from app.documents.validation.consistency import run_consistency
from app.documents.validation.normalizers import upper
from app.documents.validation.rules import get_validator
from app.enum.document import FieldCheck, ValidationReason

NON_BLOCKING_REASONS = frozenset({ValidationReason.VIN_CHECK_DIGIT})

TRUSTED_CHECKS = frozenset({FieldCheck.PASS, FieldCheck.CORRECTED})
ABSENT_VALUES = frozenset({"NA", "N/A", "N.A.", "S/P", "NO APLICA", "SIN PLACAS"})


@dataclass(frozen=True)
class FieldResult:
    """Result of one field: normalized value, check, value as read when it changed, reason and cross-check reference."""

    value: str | None
    check: FieldCheck
    raw_value: str | None = None
    reason: ValidationReason | None = None
    reference_value: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serializable form; `raw_value`, `reason` and `reference_value` are present only when set."""
        data: dict[str, Any] = {"value": self.value, "check": self.check.value}
        if self.raw_value is not None:
            data["raw_value"] = self.raw_value
        if self.reason is not None:
            data["reason"] = self.reason.value
        if self.reference_value is not None:
            data["reference_value"] = self.reference_value
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FieldResult":
        """Rebuild a field result from its serialized form."""
        reason = data.get("reason")
        return cls(
            value=data.get("value"),
            check=FieldCheck(data["check"]),
            raw_value=data.get("raw_value"),
            reason=ValidationReason(reason) if reason else None,
            reference_value=data.get("reference_value"),
        )


@dataclass(frozen=True)
class Level1Result:
    """Level-1 validation of one extraction: every field of the type and the document-level reasons."""

    fields: dict[str, FieldResult]
    reasons: list[ValidationReason]

    def to_dict(self) -> dict[str, Any]:
        """Serializable form persisted by the analysis endpoint."""
        return {
            "fields": {name: result.to_dict() for name, result in self.fields.items()},
            "reasons": [reason.value for reason in self.reasons],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Level1Result":
        """Rebuild a level-1 result stored by the analysis endpoint."""
        return cls(
            fields={name: FieldResult.from_dict(field) for name, field in data.get("fields", {}).items()},
            reasons=[ValidationReason(reason) for reason in data.get("reasons", [])],
        )


def _validate_value(raw: str, rules: list[str]) -> FieldResult:
    value = upper(raw)
    check = FieldCheck.PASS if rules else FieldCheck.UNVERIFIED
    for name in rules:
        outcome = get_validator(name)(value)
        value = outcome.value
        if outcome.check is FieldCheck.CORRECTED:
            check = FieldCheck.CORRECTED
        elif outcome.check is not FieldCheck.PASS:
            return FieldResult(value, outcome.check, raw if value != raw else None, outcome.reason)
    return FieldResult(value, check, raw if value != raw else None)


def _validate_field(name: str, raw: str | None, unreadable: set[str], required: set[str], rules: list[str]) -> FieldResult:
    if name in unreadable:
        return FieldResult(None, FieldCheck.FAIL, reason=ValidationReason.UNREADABLE)
    if raw is None or not raw.strip() or " ".join(raw.upper().split()) in ABSENT_VALUES:
        if name in required:
            return FieldResult(None, FieldCheck.FAIL, reason=ValidationReason.MISSING)
        return FieldResult(None, FieldCheck.UNVERIFIED, reason=ValidationReason.NOT_PRESENT)
    return _validate_value(raw, rules)


def key_fields_of(validation: Mapping[str, Any], fields: Mapping[str, FieldResult]) -> list[str]:
    """Return the key fields of a type: its fixed ones plus those of the `key_fields_when` field's trusted value."""
    key_fields = list(validation.get("key_fields", []))
    when = validation.get("key_fields_when")
    if when:
        selector = fields.get(when["field"])
        if selector is not None and selector.check in TRUSTED_CHECKS:
            key_fields.extend(when["values"].get(selector.value, []))
    return key_fields


def validate_level1(extraction: ExtractionResult, declared_type: str) -> Level1Result:
    """Validate an extraction against the rules of *declared_type* in its doc type definition."""
    spec = get_doc_type_spec(declared_type) or {}
    validation = spec.get("validation", {})
    rules = validation.get("rules", {})
    expected = set(spec.get("expected_fields", []))
    unreadable = set(extraction.unreadable_fields)
    selectors = {}
    if when := validation.get("key_fields_when"):
        name = when["field"]
        selectors[name] = _validate_field(
            name,
            extraction.fields.get(name),
            unreadable,
            expected | set(validation.get("key_fields", [])),
            rules.get(name, []),
        )
    required = set(key_fields_of(validation, selectors)) | expected
    fields = {
        name: _validate_field(name, extraction.fields.get(name), unreadable, required, rules.get(name, []))
        for name in spec.get("fields", {})
    }
    reasons = [ValidationReason.TYPE_MISMATCH] if extraction.detected_type != declared_type else []
    trusted = {name: result.value for name, result in fields.items() if result.check in TRUSTED_CHECKS}
    reasons.extend(run_consistency(validation.get("consistency", []), trusted))
    return Level1Result(fields=fields, reasons=reasons)
