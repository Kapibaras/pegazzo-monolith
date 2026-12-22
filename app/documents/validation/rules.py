import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from app.documents.validation.check_digits import (
    CURP_CLASSES,
    CURP_PATTERN,
    RFC_CLASSES,
    RFC_PATTERN,
    clabe_bank_name,
    clabe_control_digit,
    is_valid_curp,
    is_valid_rfc,
    lookalike_correction,
    vin_check_digit,
)
from app.documents.validation.normalizers import compact, normalize_amount, normalize_date, upper
from app.enum.crm import LegalOwnerType
from app.enum.document import FieldCheck, ValidationReason

MIN_YEAR = 1900
MAX_YEARS_AHEAD = 1
MAX_EXPIRY_YEARS_AHEAD = 10
REGEX_PREFIX = "regex:"

VIN_PATTERN = re.compile(r"[A-HJ-NPR-Z0-9]{17}")
PLATE_PATTERN = re.compile(r"(?=.*\d)[A-Z0-9]{5,8}")
VALIDITY_WORDS = frozenset({"CONDICIONADA", "CONDICIONADO", "PERMANENTE", "INDEFINIDA", "INDEFINIDO"})
OWNER_TYPES = frozenset(LegalOwnerType)
SEX_VALUES = {"H": "H", "HOMBRE": "H", "M": "M", "MUJER": "M", "X": "X"}
NAME_SYMBOLS = frozenset(" '`\u00b4\u2018\u2019-.,&")


@dataclass(frozen=True)
class Outcome:
    """Result of one validator: the normalized value, its check and the reason of a non-pass check."""

    check: FieldCheck
    value: str
    reason: ValidationReason | None = None


def _passed(value: str) -> Outcome:
    return Outcome(FieldCheck.PASS, value)


def _failed(value: str, reason: ValidationReason) -> Outcome:
    return Outcome(FieldCheck.FAIL, value, reason)


def _digits(value: str, length: int) -> Outcome:
    if not (value.isascii() and value.isdecimal()):
        return _failed(value, ValidationReason.FORMAT)
    if len(value) != length:
        return _failed(value, ValidationReason.LENGTH)
    return _passed(value)


def _with_correction(value: str, classes: str, pattern: re.Pattern, is_valid: Callable[[str], bool]) -> Outcome:
    if is_valid(value):
        return _passed(value)
    corrected = lookalike_correction(value, classes, is_valid)
    if corrected is not None:
        return Outcome(FieldCheck.CORRECTED, corrected)
    reason = ValidationReason.CHECK_DIGIT if pattern.fullmatch(value) else ValidationReason.FORMAT
    return _failed(value, reason)


def curp(raw: str) -> Outcome:
    """CURP: 18 characters, RENAPO format and verifier digit, with look-alike correction."""
    value = compact(raw)
    if len(value) != 18:
        return _failed(value, ValidationReason.LENGTH)
    return _with_correction(value, CURP_CLASSES, CURP_PATTERN, is_valid_curp)


def rfc(raw: str) -> Outcome:
    """RFC: 12 (legal entity) or 13 (person) characters, SAT format and check character, with look-alike correction."""
    value = compact(raw)
    if len(value) not in RFC_CLASSES:
        return _failed(value, ValidationReason.LENGTH)
    return _with_correction(value, RFC_CLASSES[len(value)], RFC_PATTERN, is_valid_rfc)


def _is_valid_vin(value: str) -> bool:
    return bool(VIN_PATTERN.fullmatch(value)) and vin_check_digit(value) == value[8]


def vin(raw: str) -> Outcome:
    """VIN: 17 characters without I, O or Q; a wrong position-9 check digit is the non-blocking `vin_check_digit`."""
    value = compact(raw)
    if len(value) != 17:
        return _failed(value, ValidationReason.LENGTH)
    if not VIN_PATTERN.fullmatch(value):
        corrected = lookalike_correction(value, "A" * 17, _is_valid_vin)
        if corrected is not None:
            return Outcome(FieldCheck.CORRECTED, corrected)
        return _failed(value, ValidationReason.FORMAT)
    if vin_check_digit(value) != value[8]:
        return _failed(value, ValidationReason.VIN_CHECK_DIGIT)
    return _passed(value)


def _has_clabe_control_digit(value: str) -> bool:
    return _digits(value, 18).check is FieldCheck.PASS and clabe_control_digit(value) == value[17]


def clabe(raw: str) -> Outcome:
    """CLABE: 18 digits (look-alike correction when a letter is read), Banxico control digit and a known bank code."""
    outcome = _digits(compact(raw), 18)
    value, check = outcome.value, FieldCheck.PASS
    if outcome.reason is ValidationReason.FORMAT and len(value) == 18:
        corrected = lookalike_correction(value, "D" * 18, _has_clabe_control_digit)
        if corrected is None:
            return outcome
        value, check = corrected, FieldCheck.CORRECTED
    elif outcome.check is FieldCheck.FAIL:
        return outcome
    if clabe_control_digit(value) != value[17]:
        return _failed(value, ValidationReason.CHECK_DIGIT)
    if clabe_bank_name(value) is None:
        return _failed(value, ValidationReason.UNKNOWN_BANK)
    return Outcome(check, value)


def plate(raw: str) -> Outcome:
    """Mexican plate, permissive on purpose: 5 to 8 letters or digits with at least one digit."""
    value = compact(raw)
    if not 5 <= len(value) <= 8:
        return _failed(value, ValidationReason.LENGTH)
    return _passed(value) if PLATE_PATTERN.fullmatch(value) else _failed(value, ValidationReason.FORMAT)


def date_value(raw: str) -> Outcome:
    """Date normalized to ISO; a validity word (`CONDICIONADA`, `PERMANENTE`) is `non_date_value`."""
    iso = normalize_date(raw)
    if iso is not None:
        return _passed(iso)
    if VALIDITY_WORDS.intersection(upper(raw).split()):
        return Outcome(FieldCheck.UNVERIFIED, upper(raw), ValidationReason.NON_DATE_VALUE)
    return _failed(" ".join(raw.split()), ValidationReason.FORMAT)


def _year_up_to(raw: str, years_ahead: int) -> Outcome:
    outcome = _digits(compact(raw), 4)
    if outcome.check is FieldCheck.FAIL:
        return outcome
    if not MIN_YEAR <= int(outcome.value) <= datetime.now(UTC).year + years_ahead:
        return _failed(outcome.value, ValidationReason.OUT_OF_RANGE)
    return outcome


def year(raw: str) -> Outcome:
    """Four-digit year between ``MIN_YEAR`` and next year (model, issue and registration years)."""
    return _year_up_to(raw, MAX_YEARS_AHEAD)


def expiry_year(raw: str) -> Outcome:
    """Four-digit year between ``MIN_YEAR`` and ``MAX_EXPIRY_YEARS_AHEAD`` years from now (e.g. INE validity)."""
    return _year_up_to(raw, MAX_EXPIRY_YEARS_AHEAD)


def postal_code(raw: str) -> Outcome:
    """Mexican postal code: 5 digits."""
    return _digits(compact(raw), 5)


def amount(raw: str) -> Outcome:
    """Money amount normalized to a decimal string (`$1,234.50 MXN` -> `1234.50`)."""
    value = normalize_amount(raw)
    return _passed(str(value)) if value is not None else _failed(" ".join(raw.split()), ValidationReason.FORMAT)


def non_empty(raw: str) -> Outcome:
    """Any non-blank value (e.g. policy numbers, whose layout changes by insurer)."""
    return _passed(" ".join(raw.split()))


def sex(raw: str) -> Outcome:
    """Sex as `H`, `M` or `X` (also `HOMBRE` / `MUJER`)."""
    value = upper(raw)
    return _passed(SEX_VALUES[value]) if value in SEX_VALUES else _failed(value, ValidationReason.FORMAT)


def owner_type(raw: str) -> Outcome:
    """Legal owner type: `PERSON` or `COMPANY`."""
    value = upper(raw)
    return _passed(value) if value in OWNER_TYPES else _failed(value, ValidationReason.FORMAT)


def person_name(raw: str) -> Outcome:
    """Person name: letters (accents, Ñ and Ü included), spaces, `- . , &` and apostrophes; a digit or another symbol is `format`.

    The characters of a legal entity name (`PEGAZZO, S.A. DE C.V.`) are accepted too. A well-formed name stays
    `unverified`: the format does not prove the name was read right.
    """
    value = " ".join(raw.split())
    if all(char.isalpha() or char in NAME_SYMBOLS or unicodedata.combining(char) for char in value):
        return Outcome(FieldCheck.UNVERIFIED, value)
    return _failed(value, ValidationReason.FORMAT)


def regex(pattern: str) -> Callable[[str], Outcome]:
    """Build a validator that matches the compact value against *pattern*."""
    compiled = re.compile(pattern, re.ASCII)

    def validate(raw: str) -> Outcome:
        value = compact(raw)
        return _passed(value) if compiled.fullmatch(value) else _failed(value, ValidationReason.FORMAT)

    return validate


VALIDATORS: dict[str, Callable[[str], Outcome]] = {
    "amount": amount,
    "clabe": clabe,
    "curp": curp,
    "date": date_value,
    "expiry_year": expiry_year,
    "non_empty": non_empty,
    "owner_type": owner_type,
    "person_name": person_name,
    "plate": plate,
    "postal_code": postal_code,
    "rfc": rfc,
    "sex": sex,
    "vin": vin,
    "year": year,
}


def get_validator(name: str) -> Callable[[str], Outcome]:
    r"""Return the validator declared as *name* in a doc type (`vin`, `date`, `regex:\d{10}`...)."""
    if name.startswith(REGEX_PREFIX):
        return regex(name.removeprefix(REGEX_PREFIX))
    if name not in VALIDATORS:
        msg = f"Unknown validator '{name}'"
        raise ValueError(msg)
    return VALIDATORS[name]
