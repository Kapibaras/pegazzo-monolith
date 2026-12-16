import re
from collections.abc import Mapping
from typing import Any

from app.documents.extraction.base import ExtractionResult
from app.documents.validation.engine import NON_BLOCKING_REASONS, Level1Result
from app.enum.document import ExpirySource, FieldCheck, RejectionReason, ValidationReason

ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
YEAR = re.compile(r"\d{4}")

_ABSENT_REASONS = frozenset({ValidationReason.MISSING, ValidationReason.UNREADABLE})


def evaluate_acceptance(
    level1: Level1Result,
    key_fields: list[str],
    inconsistent: list[str] = (),
) -> tuple[RejectionReason | None, list[str]]:
    """Return why the document is not acceptable and the offending key fields, or ``(None, [])`` when it is.

    Not acceptable on `type_mismatch`, or when a key field is missing, unreadable, failed for a reason outside
    ``NON_BLOCKING_REASONS`` or is *inconsistent* (fails a consistency check). A `corrected` key field is acceptable.
    """
    if ValidationReason.TYPE_MISMATCH in level1.reasons:
        return RejectionReason.WRONG_DOCUMENT, []
    absent = [name for name in key_fields if level1.fields[name].reason in _ABSENT_REASONS]
    failed = [
        name
        for name in key_fields
        if name not in absent
        and level1.fields[name].check is FieldCheck.FAIL
        and level1.fields[name].reason not in NON_BLOCKING_REASONS
    ]
    failed.extend(name for name in inconsistent if name not in absent and name not in failed)
    if absent:
        return RejectionReason.MISSING_KEY_FIELDS, absent + failed
    if failed:
        return RejectionReason.VALIDATION_FAILED, failed
    return None, []


def expiry_date(spec: Mapping[str, Any], level1: Level1Result, extraction: ExtractionResult) -> str | None:
    """Return the ISO expiry of a `has_expiry` type from its `expiry_field` (a year means December 31), or ``None``.

    ``None`` when the model reports `expiry_source = none`, the field failed, or its value is a word such as
    `CONDICIONADA` or `PERMANENTE`.
    """
    expiry_field = spec.get("expiry_field")
    if not spec.get("has_expiry") or not expiry_field or extraction.expiry_source is ExpirySource.NONE:
        return None
    result = level1.fields.get(expiry_field)
    if result is None or result.value is None or result.check is FieldCheck.FAIL:
        return None
    if ISO_DATE.fullmatch(result.value):
        return result.value
    if YEAR.fullmatch(result.value):
        return f"{result.value}-12-31"
    return None
