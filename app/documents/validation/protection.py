from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from app.documents.validation.engine import TRUSTED_CHECKS, FieldResult
from app.documents.validation.mapping import (
    ai_sourced_form_fields,
    build_prefill,
    form_mapping,
    mapped_form_fields,
    mapping_sources,
)
from app.documents.validation.normalizers import words
from app.enum.auth import Role
from app.enum.document import FieldCheck


class FieldLock(StrEnum):
    """What a non-owner may send for a document-sourced form field when registering an entity."""

    LOCKED = "locked"
    EDITABLE = "editable"
    BLOCKED = "blocked"


def _is_empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not words(value))


def _as_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.astimezone(UTC).date() if value.tzinfo else value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        pass
    try:
        return _as_date(datetime.fromisoformat(str(value)))
    except ValueError:
        return None


def _as_number(value: Any) -> Decimal | None:
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return None if number.is_nan() else number


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float | Decimal) and not isinstance(value, bool)


def same_value(first: Any, second: Any) -> bool:
    """Compare two field values ignoring case, accents, spaces, punctuation and number or date formatting."""
    if _is_empty(first) or _is_empty(second):
        return _is_empty(first) and _is_empty(second)
    if isinstance(first, date) or isinstance(second, date):
        first_date = _as_date(first)
        return first_date is not None and first_date == _as_date(second)
    if _is_number(first) or _is_number(second):
        first_number = _as_number(first)
        return first_number is not None and first_number == _as_number(second)
    return "".join(words(str(first))) == "".join(words(str(second)))


def _field_lock(
    form_field: str,
    source: Any,
    fields: Mapping[str, FieldResult],
    insurer_catalog: Iterable[tuple[int, str]],
) -> tuple[FieldLock, Any]:
    prefill, warnings = build_prefill({form_field: source}, fields, insurer_catalog)
    results = [fields.get(name) for name in mapping_sources(source)[0]]
    if form_field in prefill:
        read = [result for result in results if result is not None and result.value is not None]
        if all(result.check in TRUSTED_CHECKS for result in read):
            return FieldLock.LOCKED, prefill[form_field]
        return FieldLock.EDITABLE, None
    not_present = all(
        result is not None and result.value is None and result.check is FieldCheck.UNVERIFIED for result in results
    )
    if warnings or not_present:
        return FieldLock.EDITABLE, None
    return FieldLock.BLOCKED, None


def registration_locks(
    entity_type: str,
    analyses: Iterable[tuple[str, Mapping[str, FieldResult]]],
    insurer_catalog: Iterable[tuple[int, str]],
) -> dict[str, tuple[FieldLock, Any]]:
    """Return the lock and expected value of every form field that the `(declared type, field results)` analyses map.

    A field read by several documents is locked to their trusted value, and blocked when the trusted values
    disagree; without a trusted value it is blocked when any document blocks it, otherwise editable.
    """
    catalog = list(insurer_catalog)
    entries: dict[str, list[tuple[FieldLock, Any]]] = {}
    for declared_type, fields in analyses:
        for form_field, source in form_mapping(declared_type, entity_type, fields).items():
            entries.setdefault(form_field, []).append(_field_lock(form_field, source, fields, catalog))
    locks: dict[str, tuple[FieldLock, Any]] = {}
    for form_field, field_entries in entries.items():
        trusted = [value for lock, value in field_entries if lock is FieldLock.LOCKED]
        if trusted:
            agree = all(same_value(value, trusted[0]) for value in trusted[1:])
            locks[form_field] = (FieldLock.LOCKED, trusted[0]) if agree else (FieldLock.BLOCKED, None)
        elif any(lock is FieldLock.BLOCKED for lock, _ in field_entries):
            locks[form_field] = (FieldLock.BLOCKED, None)
        else:
            locks[form_field] = (FieldLock.EDITABLE, None)
    return locks


def registration_fields_requiring_owner(
    user_role: str,
    entity_type: str,
    submitted: Mapping[str, Any],
    analyses: Iterable[tuple[str, Mapping[str, FieldResult]]],
    insurer_catalog: Iterable[tuple[int, str]],
) -> list[str]:
    """Return the submitted document-sourced form fields that only an owner may send with that value.

    A locked field must equal the value read from the documents; a blocked field, or a document-sourced field
    that no analysis maps, can only be left empty. Owners may send any value.
    """
    if user_role == Role.OWNER:
        return []
    protected = ai_sourced_form_fields(entity_type)
    locks = registration_locks(entity_type, analyses, insurer_catalog)
    offending = []
    for form_field, value in submitted.items():
        if form_field not in protected:
            continue
        lock, expected = locks.get(form_field, (FieldLock.BLOCKED, None))
        if lock is FieldLock.EDITABLE:
            continue
        if lock is FieldLock.LOCKED and same_value(value, expected):
            continue
        if lock is FieldLock.BLOCKED and _is_empty(value):
            continue
        offending.append(form_field)
    return offending


def section_fields_requiring_owner(
    user_role: str,
    entity_type: str,
    submitted: Mapping[str, Any],
    analyses: Iterable[tuple[str, Mapping[str, FieldResult]]],
    stored: object,
    linked_types: Iterable[str],
    insurer_catalog: Iterable[tuple[int, str]],
) -> list[str]:
    """Return the submitted document-sourced fields that only an owner may send when saving a section of a stored entity.

    A field read by the new analyses follows the registration rules. Any other one must keep its stored value; when
    nothing is stored it can be filled, unless a document already linked to the entity reads it. Owners may send any
    value.
    """
    if user_role == Role.OWNER:
        return []
    analyses = list(analyses)
    protected = ai_sourced_form_fields(entity_type)
    locks = registration_locks(entity_type, analyses, insurer_catalog)
    read_by_linked = frozenset().union(*(mapped_form_fields(doc_type, entity_type) for doc_type in linked_types))
    new_values = {field: value for field, value in submitted.items() if field in locks}
    offending = registration_fields_requiring_owner(user_role, entity_type, new_values, analyses, insurer_catalog)
    for form_field, value in submitted.items():
        if form_field not in protected or form_field in locks:
            continue
        current = getattr(stored, form_field, None)
        if _is_empty(current):
            if form_field in read_by_linked and not _is_empty(value):
                offending.append(form_field)
        elif not same_value(value, current):
            offending.append(form_field)
    return offending


def protected_changes(
    user_role: str,
    entity_type: str,
    changes: Mapping[str, Any],
    stored: object,
) -> tuple[list[str], dict[str, Any]]:
    """Return the document-sourced fields of *changes* that differ from *stored* and the changes to apply.

    For a non-owner the changes to apply leave out the document-sourced fields, so a value that only restates the
    stored one keeps its stored format. Owners may change any field.
    """
    if user_role == Role.OWNER:
        return [], dict(changes)
    protected = ai_sourced_form_fields(entity_type)
    offending = [
        field for field, value in changes.items() if field in protected and not same_value(value, getattr(stored, field, None))
    ]
    return offending, {field: value for field, value in changes.items() if field not in protected}
