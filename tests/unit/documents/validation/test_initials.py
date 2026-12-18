import pytest

from app.documents.validation.engine import FieldResult
from app.documents.validation.initials import curp_initials_match, name_initials_mismatches
from app.enum.document import FieldCheck, ValidationReason

DECLARATION = [
    {"code": "curp", "first_surname": "first_surname", "second_surname": "second_surname", "given_name": "given_name"},
]


def _fields(**values: str | None) -> dict[str, FieldResult]:
    return {name: FieldResult(value, FieldCheck.UNVERIFIED) for name, value in values.items()}


class TestCurpInitialsMatch:
    """CURP positions 1, 3 and 4 against the initials of the names (RENAPO rules)."""

    @pytest.mark.parametrize(
        ("curp", "first_surname", "second_surname", "given_name"),
        [
            ("HEGG560427MVZRRL04", "HERNANDEZ", "GARCIA", "GLORIA"),
            ("HEGG560427MVZRRL04", "Hernández", "García", "Gloria Ana"),
            ("HEGG560427MVZRRL04", "HERNANDEZ", "GARCIA", "MARIA GLORIA"),
            ("HEGG560427MVZRRL04", "HERNANDEZ", "GARCIA", "MA. GLORIA"),
            ("HEGG560427MVZRRL04", "HERNANDEZ", "GARCIA", "JOSE GLORIA"),
            ("HEGM560427HVZRRL04", "HERNANDEZ", "GARCIA", "MARIA"),
            ("REGG560427MVZRRL04", "DE LA ROSA", "GARCIA", "GLORIA"),
            ("HEXG560427MVZRRL04", "HERNANDEZ", "ÑUÑEZ", "GLORIA"),
            ("XEGG560427MVZRRL04", "ÑUÑEZ", "GARCIA", "GLORIA"),
            ("HEXG560427MVZRRL04", "HERNANDEZ", None, "GLORIA"),
            ("HEXG560427MVZRRL04", "HERNANDEZ", "", "GLORIA"),
            ("HXGG560427MVZRRL04", "HERNANDEZ", "GARCIA", "GLORIA"),
            ("GRGG560427MVZRRL04", "MC GREGOR", "GARCIA", "GLORIA"),
            ("HEGG5604", "PEREZ", "LOPEZ", "ANA"),
        ],
        ids=[
            "plain",
            "accents and compound given name",
            "maria skipped",
            "ma abbreviation skipped",
            "jose skipped",
            "maria alone is kept",
            "particles skipped",
            "n tilde in second surname is x",
            "n tilde in first surname is x",
            "no second surname",
            "empty second surname",
            "inconvenient word at position 2",
            "mc particle skipped",
            "other length not compared",
        ],
    )
    def test_match(self, curp, first_surname, second_surname, given_name):
        assert curp_initials_match(curp, first_surname, second_surname, given_name)

    @pytest.mark.parametrize(
        ("first_surname", "second_surname", "given_name"),
        [
            ("PEREZ", "GARCIA", "GLORIA"),
            ("HERNANDEZ", "LOPEZ", "GLORIA"),
            ("HERNANDEZ", "GARCIA", "ANA"),
        ],
        ids=["first surname", "second surname", "given name"],
    )
    def test_mismatch(self, first_surname, second_surname, given_name):
        assert not curp_initials_match("HEGG560427MVZRRL04", first_surname, second_surname, given_name)


class TestNameInitialsMismatches:
    """Declared code fields whose initials do not match the read names."""

    def test_matching_names_produce_nothing(self):
        fields = _fields(curp="HEGG560427MVZRRL04", first_surname="HERNANDEZ", second_surname="GARCIA", given_name="GLORIA")

        assert name_initials_mismatches(DECLARATION, fields) == []

    def test_mismatch_names_the_code_field(self):
        fields = _fields(curp="HEGG560427MVZRRL04", first_surname="PEREZ", second_surname="GARCIA", given_name="GLORIA")

        assert name_initials_mismatches(DECLARATION, fields) == ["curp"]

    def test_second_surname_not_present_is_not_compared(self):
        fields = {
            **_fields(curp="HEXG560427MVZRRL04", first_surname="HERNANDEZ", given_name="GLORIA"),
            "second_surname": FieldResult(None, FieldCheck.UNVERIFIED, reason=ValidationReason.NOT_PRESENT),
        }

        assert name_initials_mismatches(DECLARATION, fields) == []

    def test_second_surname_that_failed_is_not_compared(self):
        fields = {
            **_fields(curp="HEXG560427MVZRRL04", first_surname="HERNANDEZ", given_name="GLORIA"),
            "second_surname": FieldResult("GARC1A", FieldCheck.FAIL, reason=ValidationReason.FORMAT),
        }

        assert name_initials_mismatches(DECLARATION, fields) == []

    def test_surname_made_only_of_particles_is_not_compared(self):
        assert curp_initials_match("HEGG560427MVZRRL04", "DE LA", "GARCIA", "GLORIA")

    @pytest.mark.parametrize("name", ["curp", "first_surname", "given_name"])
    def test_unusable_value_skips_the_comparison(self, name):
        fields = {
            **_fields(curp="HEGG560427MVZRRL04", first_surname="PEREZ", second_surname="GARCIA", given_name="ANA"),
            name: FieldResult("X", FieldCheck.FAIL, reason=ValidationReason.FORMAT),
        }

        assert name_initials_mismatches(DECLARATION, fields) == []
