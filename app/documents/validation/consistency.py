from collections.abc import Callable, Mapping
from decimal import Decimal

from app.documents.validation.check_digits import GENERIC_RFCS
from app.enum.crm import LegalOwnerType
from app.enum.document import ValidationReason

AMOUNT_TOLERANCE = Decimal("1.00")
PERSON_RFC_LENGTH = 13
COMPANY_RFC_LENGTH = 12


def curp_birth_date(curp: str, birth_date: str) -> bool:
    """Compare the `YYMMDD` of CURP positions 5-10 (position 17: digit before 2000, letter from 2000) with *birth_date*."""
    century = 1900 if curp[16].isdigit() else 2000
    return f"{century + int(curp[4:6]):04d}-{curp[6:8]}-{curp[8:10]}" == birth_date


def curp_sex(curp: str, sex: str) -> bool:
    """Compare the sex encoded at CURP position 11 (`H`, `M` or `X`) with *sex*."""
    return curp[10] == sex


def elector_key_birth_date(elector_key: str, birth_date: str) -> bool:
    """Compare the `YYMMDD` of clave de elector positions 7-12 with *birth_date*."""
    return elector_key[6:12] == f"{birth_date[2:4]}{birth_date[5:7]}{birth_date[8:10]}"


def elector_key_sex(elector_key: str, sex: str) -> bool:
    """Compare the sex encoded at clave de elector position 15 (`H` or `M`) with *sex*."""
    return elector_key[14] == sex


def has_person_rfc_date(rfc: str) -> bool:
    """Tell whether *rfc* encodes a birth date: a 13-character person RFC that is not a generic one."""
    return len(rfc) == PERSON_RFC_LENGTH and rfc not in GENERIC_RFCS


def rfc_birth_date(rfc: str, birth_date: str) -> bool:
    """Compare the `YYMMDD` of person RFC positions 5-10 with an ISO *birth_date*."""
    return rfc[4:10] == f"{birth_date[2:4]}{birth_date[5:7]}{birth_date[8:10]}"


def rfc_curp(rfc: str, curp: str) -> bool:
    """Check that a person RFC and a CURP encode the same `YYMMDD` (positions 5-10); other RFCs are not compared."""
    return not has_person_rfc_date(rfc) or rfc[4:10] == curp[4:10]


def rfc_owner_type(rfc: str, owner_type: str) -> bool:
    """Check that a 12-character RFC belongs to a `COMPANY` and a 13-character one to a `PERSON`; generic RFCs pass."""
    return rfc in GENERIC_RFCS or (owner_type == LegalOwnerType.COMPANY) == (len(rfc) == COMPANY_RFC_LENGTH)


def amounts_sum(subtotal: str, tax: str, total: str) -> bool:
    """Check `subtotal + tax = total` within ``AMOUNT_TOLERANCE`` (rounding on printed CFDI)."""
    return abs(Decimal(subtotal) + Decimal(tax) - Decimal(total)) <= AMOUNT_TOLERANCE


def dates_in_order(earlier: str, later: str) -> bool:
    """Check that *later* is not before *earlier* (ISO dates or four-digit years of the same kind)."""
    return len(earlier) != len(later) or earlier <= later


def birth_before_issue_year(birth_date: str, issue_year: str) -> bool:
    """Check that the year of an ISO *birth_date* is before the four-digit *issue_year* of the document."""
    return int(birth_date[:4]) < int(issue_year)


CHECKS: dict[str, tuple[Callable[..., bool], ValidationReason]] = {
    "amounts_sum": (amounts_sum, ValidationReason.AMOUNTS_MISMATCH),
    "birth_before_issue_year": (birth_before_issue_year, ValidationReason.DATES_OUT_OF_ORDER),
    "curp_birth_date": (curp_birth_date, ValidationReason.INCONSISTENT_BIRTH_DATE),
    "curp_sex": (curp_sex, ValidationReason.INCONSISTENT_SEX),
    "dates_in_order": (dates_in_order, ValidationReason.DATES_OUT_OF_ORDER),
    "elector_key_birth_date": (elector_key_birth_date, ValidationReason.INCONSISTENT_BIRTH_DATE),
    "elector_key_sex": (elector_key_sex, ValidationReason.INCONSISTENT_SEX),
    "rfc_curp": (rfc_curp, ValidationReason.INCONSISTENT_BIRTH_DATE),
    "rfc_owner_type": (rfc_owner_type, ValidationReason.INCONSISTENT_OWNER_TYPE),
}


def failed_checks(checks: list[dict], values: Mapping[str, str]) -> list[dict]:
    """Return the declared checks whose fields all have a trusted value and that fail."""
    return [
        entry
        for entry in checks
        if all(name in values for name in entry["fields"])
        and not CHECKS[entry["check"]][0](*(values[name] for name in entry["fields"]))
    ]


def run_consistency(checks: list[dict], values: Mapping[str, str]) -> list[ValidationReason]:
    """Run the declared checks whose fields all have a trusted value; return the reasons of the failing ones."""
    return list(dict.fromkeys(CHECKS[entry["check"]][1] for entry in failed_checks(checks, values)))


def inconsistent_key_fields(checks: list[dict], values: Mapping[str, str], key_fields: list[str]) -> list[str]:
    """Return the key fields of every failing check (a key field that contradicts another value rejects the document)."""
    names = (name for entry in failed_checks(checks, values) for name in entry["fields"] if name in key_fields)
    return list(dict.fromkeys(names))


def distrusted_fields(checks: list[dict], values: Mapping[str, str]) -> dict[str, ValidationReason]:
    """Return the `distrust` field of every failing check (the value without a check digit) with the check reason."""
    return {entry["distrust"]: CHECKS[entry["check"]][1] for entry in failed_checks(checks, values) if "distrust" in entry}
