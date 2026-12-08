import re
from collections.abc import Callable

from app.documents.validation.banks import BANK_CODES

GENERIC_RFCS = frozenset({"XAXX010101000", "XEXX010101000"})

CURP_PATTERN = re.compile(r"[A-Z]{4}\d{6}[HMX][A-Z]{2}[A-Z]{3}[A-Z0-9]\d", re.ASCII)
RFC_PATTERN = re.compile(r"[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3}", re.ASCII)

CURP_CLASSES = "LLLLDDDDDDLLLLLLAD"
RFC_CLASSES = {12: "LLLDDDDDDAAA", 13: "LLLLDDDDDDAAA"}

LOOKALIKES = {"1": "I", "I": "1", "0": "O", "O": "0", "5": "S", "S": "5", "8": "B", "B": "8", "2": "Z", "Z": "2"}

_CURP_DICTIONARY = "0123456789ABCDEFGHIJKLMNÑOPQRSTUVWXYZ"
_RFC_VALUES = {
    **{str(digit): digit for digit in range(10)},
    **{letter: 10 + index for index, letter in enumerate("ABCDEFGHIJKLMN")},
    "&": 24,
    **{letter: 25 + index for index, letter in enumerate("OPQRSTUVWXYZ")},
    " ": 37,
    "Ñ": 38,
}
_VIN_VALUES = {
    **{str(digit): digit for digit in range(10)},
    **dict(zip("ABCDEFGH", range(1, 9), strict=True)),
    **dict(zip("JKLMN", range(1, 6), strict=True)),
    "P": 7,
    "R": 9,
    **dict(zip("STUVWXYZ", range(2, 10), strict=True)),
}
_VIN_WEIGHTS = (8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2)
_CLABE_WEIGHTS = (3, 7, 1) * 6


def curp_check_digit(curp: str) -> str:
    """Return the verifier digit (position 18) of a CURP, RENAPO algorithm (Instructivo normativo para la asignación de la CURP)."""
    total = sum(_CURP_DICTIONARY.index(char) * (18 - index) for index, char in enumerate(curp[:17]))
    return str((10 - total % 10) % 10)


def is_valid_curp(curp: str) -> bool:
    """Tell whether *curp* has the CURP format and a correct verifier digit."""
    return bool(CURP_PATTERN.fullmatch(curp)) and curp_check_digit(curp) == curp[17]


def rfc_check_char(rfc: str) -> str:
    """Return the check character (last position) of an RFC, SAT algorithm for the RFC homoclave and verifier digit.

    A 12-character RFC (legal entity) is padded with a leading space to the 13-character layout.
    """
    base = (rfc if len(rfc) == 13 else f" {rfc}")[:12]
    remainder = sum(_RFC_VALUES.get(char, 0) * (13 - index) for index, char in enumerate(base)) % 11
    if remainder == 0:
        return "0"
    return "A" if remainder == 1 else str(11 - remainder)


def is_valid_rfc(rfc: str) -> bool:
    """Tell whether *rfc* has the RFC format and a correct check character; the generic RFCs are always valid."""
    if rfc in GENERIC_RFCS:
        return True
    return bool(RFC_PATTERN.fullmatch(rfc)) and rfc_check_char(rfc) == rfc[-1]


def vin_check_digit(vin: str) -> str:
    """Return the check digit (position 9) of a VIN, ISO 3779 / 49 CFR 565.15 (mandatory only for North American vehicles)."""
    remainder = sum(_VIN_VALUES[char] * weight for char, weight in zip(vin, _VIN_WEIGHTS, strict=True)) % 11
    return "X" if remainder == 10 else str(remainder)


def clabe_control_digit(clabe: str) -> str:
    """Return the control digit (position 18) of a CLABE, Banxico CLABE standard (weights 3, 7, 1 over the first 17 digits)."""
    total = sum(int(digit) * weight % 10 for digit, weight in zip(clabe[:17], _CLABE_WEIGHTS, strict=False))
    return str((10 - total % 10) % 10)


def clabe_bank_name(clabe: str) -> str | None:
    """Return the bank of a CLABE from its first 3 digits, or ``None`` when the code is not in the Banxico catalog."""
    return BANK_CODES.get(clabe[:3])


def _allows(position_class: str, char: str) -> bool:
    if position_class == "D":
        return char.isdigit()
    if position_class == "L":
        return char.isalpha()
    return True


def lookalike_correction(value: str, classes: str, is_valid: Callable[[str], bool]) -> str | None:
    """Return the only single-character look-alike substitution of *value* that is valid, or ``None``.

    Only one character is replaced per candidate (`1/I`, `0/O`, `5/S`, `8/B`, `2/Z`), and only at positions whose
    class in *classes* (`D` digit, `L` letter, `A` any) allows the replacement, so at most ``len(value)`` candidates.
    """
    candidates = {
        f"{value[:index]}{LOOKALIKES[char]}{value[index + 1 :]}"
        for index, (char, position_class) in enumerate(zip(value, classes, strict=False))
        if char in LOOKALIKES and _allows(position_class, LOOKALIKES[char])
    }
    valid = [candidate for candidate in candidates if is_valid(candidate)]
    return valid[0] if len(valid) == 1 else None
