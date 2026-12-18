from collections.abc import Mapping
from typing import Any

from app.documents.validation.engine import FieldResult
from app.documents.validation.mapping import is_prefillable
from app.documents.validation.normalizers import name_tokens

CURP_LENGTH = 18
NAME_PARTICLES = frozenset(
    {"DA", "DAS", "DE", "DEL", "DER", "DI", "DIE", "DD", "EL", "LA", "LAS", "LE", "LES", "LOS", "MAC", "MC", "VAN", "VON", "Y"},
)
SKIPPED_GIVEN_NAMES = frozenset({"MARIA", "M", "JOSE", "J"})


def _initial(tokens: list[str]) -> str | None:
    words = [token for token in tokens if token not in NAME_PARTICLES]
    if not words:
        return None
    return "X" if words[0][0] == "Ñ" else words[0][0]


def _given_name_initial(given_name: str) -> str | None:
    tokens = [token for token in name_tokens(given_name) if token not in NAME_PARTICLES]
    if len(tokens) > 1 and tokens[0] in SKIPPED_GIVEN_NAMES:
        tokens = tokens[1:]
    return _initial(tokens)


def curp_initials_match(curp: str, first_surname: str, second_surname: str | None, given_name: str) -> bool:
    """Compare CURP positions 1, 3 and 4 with the initials of the first surname, second surname and given name.

    RENAPO rules applied: particles (`DE`, `LA`, `DEL`...) are skipped, `MARÍA` / `JOSÉ` give way to the next
    given name, `Ñ` is `X`. Position 2 (first inner vowel, replaced by `X` in inconvenient words) is not compared,
    nor position 3 without a second surname. A CURP of another length is not compared.
    """
    if len(curp) != CURP_LENGTH:
        return True
    expected = {
        0: _initial(name_tokens(first_surname)),
        2: _initial(name_tokens(second_surname)) if second_surname else None,
        3: _given_name_initial(given_name),
    }
    return all(curp[position] == initial for position, initial in expected.items() if initial is not None)


def name_initials_mismatches(declarations: list[dict[str, str]], fields: Mapping[str, FieldResult]) -> list[str]:
    """Return the code field of every declaration whose code does not start with the initials of the read names.

    A declaration is skipped when its code, first surname or given name has no usable value; the second surname
    is compared only when it has one.
    """
    mismatches: list[str] = []
    for entry in declarations:
        values: dict[str, Any] = {
            key: result.value if (result := fields.get(name)) is not None and is_prefillable(result) else None
            for key, name in entry.items()
        }
        if values["code"] is None or values["first_surname"] is None or values["given_name"] is None:
            continue
        if not curp_initials_match(values["code"], values["first_surname"], values.get("second_surname"), values["given_name"]):
            mismatches.append(entry["code"])
    return mismatches
