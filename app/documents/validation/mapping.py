from collections.abc import Iterable, Mapping
from typing import Any

from app.documents.registry import get_all_specs, get_doc_type_spec
from app.documents.validation.engine import NON_BLOCKING_REASONS, TRUSTED_CHECKS, FieldResult
from app.documents.validation.normalizers import title_words, words
from app.enum.document import FieldCheck, ValidationWarningCode

TRANSFORM_TITLE_WORDS = "title_words"
TRANSFORM_INSURER_CATALOG = "insurer_catalog"
TRANSFORMS = frozenset({TRANSFORM_TITLE_WORDS, TRANSFORM_INSURER_CATALOG})

INSURER_STOPWORDS = frozenset({"S", "A", "SA", "SAB", "DE", "C", "V", "CV", "SEGUROS", "SEGURO", "COMPANIA", "CIA"})


def form_mapping(declared_type: str, entity_type: str, fields: Mapping[str, FieldResult]) -> dict[str, Any]:
    """Return the `form_mapping` of *declared_type* for *entity_type* (form field -> source), empty when undefined.

    An entry `{"by": field, value: source, ...}` takes the source of the trusted value of *field* in *fields*; the
    form field is left out when that value is not trusted or has no source.
    """
    spec = get_doc_type_spec(declared_type) or {}
    mapping = {}
    for form_field, source in spec.get("form_mapping", {}).get(entity_type, {}).items():
        if isinstance(source, dict) and "by" in source:
            selector = fields.get(source["by"])
            if selector is None or selector.check not in TRUSTED_CHECKS or selector.value not in source:
                continue
            source = source[selector.value]
        mapping[form_field] = source
    return mapping


def mapping_sources(source: str | list[str] | dict[str, Any]) -> tuple[list[str], str | None]:
    """Return the extracted fields and the transform of one mapping entry (`"vin"`, `["a", "b"]` or `{from, transform}`)."""
    if isinstance(source, str):
        return [source], None
    if isinstance(source, list):
        return source, None
    origin = source["from"]
    return ([origin] if isinstance(origin, str) else origin), source.get("transform")


def document_values(
    declared_type: str,
    entity_type: str,
    fields: Mapping[str, FieldResult],
    form_values: Mapping[str, Any],
) -> dict[str, Any]:
    """Return the saved *form_values* keyed by the extracted field each one maps from (single-source entries only)."""
    values = {}
    for form_field, source in form_mapping(declared_type, entity_type, fields).items():
        sources, _ = mapping_sources(source)
        if len(sources) == 1 and form_field in form_values:
            values[sources[0]] = form_values[form_field]
    return values


def ai_sourced_form_fields(entity_type: str) -> frozenset[str]:
    """Return every form field of *entity_type* that a document mapping fills (protected fields of PGZ-184)."""
    return frozenset(
        form_field for spec in get_all_specs().values() for form_field in spec.get("form_mapping", {}).get(entity_type, {})
    )


def mapped_form_fields(declared_type: str, entity_type: str) -> frozenset[str]:
    """Return the form fields of *entity_type* that a document of *declared_type* fills."""
    return frozenset((get_doc_type_spec(declared_type) or {}).get("form_mapping", {}).get(entity_type, {}))


def is_prefillable(result: FieldResult) -> bool:
    """Prefill rule: a field with a value is prefilled unless it is in conflict or failed for a blocking reason."""
    if result.value is None or result.check is FieldCheck.CONFLICT:
        return False
    return result.check is not FieldCheck.FAIL or result.reason in NON_BLOCKING_REASONS


def _insurer_words(name: str) -> frozenset[str]:
    return frozenset(words(name)) - INSURER_STOPWORDS


def match_insurer(
    value: str,
    catalog: Iterable[tuple[int, str]],
) -> tuple[int | None, ValidationWarningCode | None]:
    """Return the id of the only catalog insurer whose name words are all in *value*, or the warning code."""
    document = _insurer_words(value)
    candidates = [(insurer_id, name) for insurer_id, name in catalog if (known := _insurer_words(name)) and known <= document]
    exact = [candidate for candidate in candidates if _insurer_words(candidate[1]) == document]
    chosen = exact if len(candidates) > 1 and exact else candidates
    if len(chosen) == 1:
        return chosen[0][0], None
    return None, ValidationWarningCode.INSURER_AMBIGUOUS if chosen else ValidationWarningCode.INSURER_NOT_IN_CATALOG


def build_prefill(
    mapping: Mapping[str, Any],
    fields: Mapping[str, FieldResult],
    insurer_catalog: Iterable[tuple[int, str]],
) -> tuple[dict[str, str | int], list[tuple[ValidationWarningCode, str]]]:
    """Return the form prefill of *mapping* and the `(warning code, extracted field)` pairs of unmatched insurers.

    A form field filled from several extracted fields (surnames) is skipped when its first source is not
    prefillable or another source failed; the prefillable parts are joined with one space.
    """
    prefill: dict[str, str | int] = {}
    warnings: list[tuple[ValidationWarningCode, str]] = []
    for form_field, source in mapping.items():
        names, transform = mapping_sources(source)
        results = [fields.get(name) for name in names]
        first = results[0]
        if first is None or not is_prefillable(first):
            continue
        if any(
            result is not None and result.check is not FieldCheck.UNVERIFIED and not is_prefillable(result)
            for result in results
        ):
            continue
        value = " ".join(result.value for result in results if result is not None and is_prefillable(result))
        if transform == TRANSFORM_TITLE_WORDS:
            prefill[form_field] = title_words(value)
        elif transform == TRANSFORM_INSURER_CATALOG:
            insurer_id, warning = match_insurer(value, insurer_catalog)
            if insurer_id is None:
                warnings.append((warning, names[0]))
            else:
                prefill[form_field] = insurer_id
        else:
            prefill[form_field] = value
    return prefill, warnings
