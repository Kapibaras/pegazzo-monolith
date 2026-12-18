from collections.abc import Callable, Mapping
from dataclasses import replace
from difflib import SequenceMatcher
from enum import IntEnum
from typing import Any

from app.config.constants import ValidationConfig
from app.documents.validation.consistency import curp_birth_date, has_person_rfc_date, rfc_birth_date
from app.documents.validation.engine import FieldResult, Level1Result
from app.documents.validation.mapping import is_prefillable
from app.documents.validation.normalizers import compact, name_tokens
from app.enum.document import FieldCheck

CURP_LENGTH = 18


class Match(IntEnum):
    """Outcome of comparing a value with a reference, ordered from best to worst; `NOT_COMPARABLE` is ignored."""

    SAME = 0
    CLOSE = 1
    SHORT_CLOSE = 2
    DIFFERENT = 3
    NOT_COMPARABLE = 4


def levenshtein(first: str, second: str) -> int:
    """Return the number of single-character edits between *first* and *second*."""
    previous = list(range(len(second) + 1))
    for index, char in enumerate(first, start=1):
        current = [index]
        for other_index, other in enumerate(second, start=1):
            current.append(min(previous[other_index] + 1, current[-1] + 1, previous[other_index - 1] + (char != other)))
        previous = current
    return previous[-1]


def _ratio(first: str, second: str) -> float:
    return SequenceMatcher(None, first, second).ratio()


def compare_codes(value: str, reference: str) -> Match:
    """Compare compact identifiers: long fields by matching ratio, short ones by edit distance (`SHORT_CLOSE`)."""
    first, second = compact(value), compact(reference)
    if first == second:
        return Match.SAME
    if max(len(first), len(second)) >= ValidationConfig.LONG_FIELD_MIN_LENGTH:
        return Match.CLOSE if _ratio(first, second) >= ValidationConfig.LONG_FIELD_MIN_RATIO else Match.DIFFERENT
    return Match.SHORT_CLOSE if levenshtein(first, second) <= ValidationConfig.SHORT_FIELD_MAX_DIFF else Match.DIFFERENT


def _match_with_initials(first: list[str], second: list[str]) -> bool:
    if len(first) != len(second):
        return False
    remaining = list(second)
    for token in sorted(first, key=len, reverse=True):
        match = next(
            (
                other
                for other in remaining
                if other == token
                or (len(token) == 1 and other.startswith(token))
                or (len(other) == 1 and token.startswith(other))
            ),
            None,
        )
        if match is None:
            return False
        remaining.remove(match)
    return True


def compare_names(value: str, reference: str) -> Match:
    """Compare person names ignoring accents, punctuation, word order and abbreviations; initials match as `CLOSE`."""
    first, second = name_tokens(value), name_tokens(reference)
    if sorted(first) == sorted(second):
        return Match.SAME
    if _match_with_initials(first, second):
        return Match.CLOSE
    ratio = _ratio(" ".join(sorted(first)), " ".join(sorted(second)))
    return Match.CLOSE if ratio >= ValidationConfig.LONG_FIELD_MIN_RATIO else Match.DIFFERENT


def compare_curp_birth_date(curp: str, birth_date: str) -> Match:
    """Compare the birth date encoded in *curp* with an ISO *birth_date*."""
    if len(curp) != CURP_LENGTH:
        return Match.DIFFERENT
    return Match.SAME if curp_birth_date(curp, birth_date) else Match.DIFFERENT


def compare_rfc_birth_date(rfc: str, birth_date: str) -> Match:
    """Compare the birth date encoded in a person *rfc* with an ISO *birth_date*; other RFCs are `NOT_COMPARABLE`."""
    if not has_person_rfc_date(rfc):
        return Match.NOT_COMPARABLE
    return Match.SAME if rfc_birth_date(rfc, birth_date) else Match.DIFFERENT


COMPARISONS: dict[str, Callable[[str, str], Match]] = {
    "code": compare_codes,
    "curp_birth_date": compare_curp_birth_date,
    "name": compare_names,
    "rfc_birth_date": compare_rfc_birth_date,
}


def _usable(result: FieldResult | None) -> bool:
    return result is not None and is_prefillable(result)


def _references(
    check: Mapping[str, Any],
    siblings: Mapping[str, Level1Result],
    entity: Mapping[str, Any] | None,
) -> list[str]:
    references: list[str] = []
    keys = check.get("entity")
    if entity and keys:
        parts = [str(entity[key]) for key in ([keys] if isinstance(keys, str) else keys) if entity.get(key)]
        if parts:
            references.append(" ".join(parts))
    for doc_type, field in check.get("siblings", {}).items():
        sibling = siblings.get(doc_type)
        result = sibling.fields.get(field) if sibling else None
        if result is not None and _usable(result):
            references.append(result.value)
    return references


def run_cross_checks(
    checks: list[dict[str, Any]],
    fields: Mapping[str, FieldResult],
    key_fields: list[str],
    siblings: Mapping[str, Level1Result],
    entity: Mapping[str, Any] | None,
) -> tuple[dict[str, FieldResult], list[str]]:
    """Compare the declared fields with the entity and the other documents; return the fields and the conflicts.

    A clear difference turns the field into `conflict` with the first differing `reference_value` and lists it
    as a conflict (the document is rejected). A difference within tolerance takes the reference value as
    `corrected`, keeping what was read as `raw_value`. A short field within one edit counts as close only if
    another key field of the document matches a reference exactly. A `NOT_COMPARABLE` outcome is ignored. The
    entity is compared first.
    """
    outcomes: list[tuple[str, Match, str]] = []
    for check in checks:
        own = fields.get(check["field"])
        if not _usable(own):
            continue
        compare = COMPARISONS[check["compare"]]
        compared = ((compare(own.value, reference), reference) for reference in _references(check, siblings, entity))
        outcomes.extend(
            (check["field"], match, reference) for match, reference in compared if match is not Match.NOT_COMPARABLE
        )

    exact_keys = {field for field, match, _ in outcomes if match is Match.SAME and field in key_fields}
    resolved = [
        (field, (Match.CLOSE if exact_keys - {field} else Match.DIFFERENT) if match is Match.SHORT_CLOSE else match, reference)
        for field, match, reference in outcomes
    ]
    updated = dict(fields)
    conflicts: list[str] = []
    for field, match, reference in resolved:
        if match is Match.DIFFERENT and field not in conflicts:
            conflicts.append(field)
            updated[field] = replace(fields[field], check=FieldCheck.CONFLICT, reference_value=reference)
    for field, match, reference in resolved:
        own = fields[field]
        if match is Match.CLOSE and field not in conflicts and updated[field] is own:
            updated[field] = replace(
                own,
                value=reference,
                check=FieldCheck.CORRECTED,
                raw_value=own.raw_value or own.value,
                reason=None,
            )
    return updated, conflicts
