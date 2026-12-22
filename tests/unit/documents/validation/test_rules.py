from datetime import UTC, datetime

import pytest

from app.documents.validation.normalizers import upper
from app.documents.validation.rules import (
    amount,
    clabe,
    curp,
    date_value,
    get_validator,
    non_empty,
    owner_type,
    person_name,
    plate,
    postal_code,
    rfc,
    sex,
    vin,
    year,
)
from app.enum.document import FieldCheck, ValidationReason

PASS, FAIL, CORRECTED, UNVERIFIED = FieldCheck.PASS, FieldCheck.FAIL, FieldCheck.CORRECTED, FieldCheck.UNVERIFIED


def _assert(outcome, check, value, reason=None):
    assert (outcome.check, outcome.value, outcome.reason) == (check, value, reason)


class TestSpikeCases:
    """Known cases of the PGZ-121 spike."""

    def test_toyota_vin_with_a_wrong_digit_fails_the_check_digit(self):
        _assert(vin("MR2BF8C30P0014362"), FAIL, "MR2BF8C30P0014362", ValidationReason.VIN_CHECK_DIGIT)

    def test_toyota_vin_passes(self):
        _assert(vin("MR2BF8C30P0014382"), PASS, "MR2BF8C30P0014382")

    def test_rfc_read_with_a_one_is_corrected(self):
        _assert(rfc("CLV060210214"), CORRECTED, "CLV0602102I4")

    def test_corrected_rfc_passes(self):
        _assert(rfc("CLV0602102I4"), PASS, "CLV0602102I4")

    @pytest.mark.parametrize("value", ["1234567890123456789", "12345678901"])
    def test_truncated_and_eleven_digit_registrations_fail(self, value):
        _assert(get_validator("regex:\\d{10}")(value), FAIL, value, ValidationReason.FORMAT)


class TestCurpRule:
    """CURP: length, format, verifier digit and correction."""

    @pytest.mark.parametrize(
        ("value", "check", "normalized", "reason"),
        [
            ("HEGG560427MVZRRL04", PASS, "HEGG560427MVZRRL04", None),
            ("hegg 5604 27mvzrrl04", PASS, "HEGG560427MVZRRL04", None),
            ("HEGG56O427MVZRRL04", CORRECTED, "HEGG560427MVZRRL04", None),
            ("HEGG560427MVZRRL05", FAIL, "HEGG560427MVZRRL05", ValidationReason.CHECK_DIGIT),
            ("HEGG560427QVZRRL04", FAIL, "HEGG560427QVZRRL04", ValidationReason.FORMAT),
            ("HEGG560427MVZRRL0", FAIL, "HEGG560427MVZRRL0", ValidationReason.LENGTH),
        ],
    )
    def test_curp(self, value, check, normalized, reason):
        _assert(curp(value), check, normalized, reason)


class TestRfcRule:
    """RFC: 12 or 13 characters, check character, generic allow-list."""

    @pytest.mark.parametrize(
        ("value", "check", "normalized", "reason"),
        [
            ("GODE-561231-GR8", PASS, "GODE561231GR8", None),
            ("XAXX010101000", PASS, "XAXX010101000", None),
            ("XEXX010101000", PASS, "XEXX010101000", None),
            ("GODE561231GR9", FAIL, "GODE561231GR9", ValidationReason.CHECK_DIGIT),
            ("GOD3561231GR8", FAIL, "GOD3561231GR8", ValidationReason.FORMAT),
            ("GODE561231", FAIL, "GODE561231", ValidationReason.LENGTH),
        ],
    )
    def test_rfc(self, value, check, normalized, reason):
        _assert(rfc(value), check, normalized, reason)


class TestVinRule:
    """VIN: 17 characters without I, O or Q."""

    @pytest.mark.parametrize(
        ("value", "normalized", "reason"),
        [
            ("MR2BF8C30P001438", "MR2BF8C30P001438", ValidationReason.LENGTH),
            ("MR2BF8C3OP0014362", "MR2BF8C3OP0014362", ValidationReason.FORMAT),
            ("MR2BF8C30P0014362", "MR2BF8C30P0014362", ValidationReason.VIN_CHECK_DIGIT),
        ],
    )
    def test_failures(self, value, normalized, reason):
        _assert(vin(value), FAIL, normalized, reason)

    def test_compact_form_is_validated(self):
        _assert(vin("mr2 bf8c30p0014382."), PASS, "MR2BF8C30P0014382")

    @pytest.mark.parametrize("value", ["MR2BF8C3OP0014382", "MR2BF8C30P00I4382"])
    def test_look_alike_is_corrected_when_the_format_fails(self, value):
        _assert(vin(value), CORRECTED, "MR2BF8C30P0014382")


class TestClabeRule:
    """CLABE: 18 digits, control digit and known bank."""

    @pytest.mark.parametrize(
        ("value", "check", "normalized", "reason"),
        [
            ("002 010 07777777777 1", PASS, "002010077777777771", None),
            ("002010077777777772", FAIL, "002010077777777772", ValidationReason.CHECK_DIGIT),
            ("032180000118359719", FAIL, "032180000118359719", ValidationReason.UNKNOWN_BANK),
            ("00201007777777777", FAIL, "00201007777777777", ValidationReason.LENGTH),
            ("00201007777777777O", FAIL, "00201007777777777O", ValidationReason.FORMAT),
        ],
    )
    def test_clabe(self, value, check, normalized, reason):
        _assert(clabe(value), check, normalized, reason)

    @pytest.mark.parametrize("value", ["O02010077777777771", "002O10077777777771"])
    def test_look_alike_is_corrected_when_the_format_fails(self, value):
        _assert(clabe(value), CORRECTED, "002010077777777771")

    def test_two_letters_are_not_corrected(self):
        _assert(clabe("OO2010077777777771"), FAIL, "OO2010077777777771", ValidationReason.FORMAT)

    def test_superscript_digit_fails_without_crashing(self):
        _assert(clabe("00218070012122345²"), FAIL, "00218070012122345²", ValidationReason.FORMAT)


class TestPlateRule:
    """Permissive Mexican plate: 5 to 8 alphanumerics with a digit."""

    @pytest.mark.parametrize("value", ["ABC-12-34", "SMU 123", "12345", "A1B2C3D4"])
    def test_valid(self, value):
        assert plate(value).check is PASS

    @pytest.mark.parametrize(
        ("value", "reason"),
        [
            ("ABCDEF", ValidationReason.FORMAT),
            ("AB/123", ValidationReason.FORMAT),
            ("A12", ValidationReason.LENGTH),
            ("A123456789", ValidationReason.LENGTH),
        ],
    )
    def test_invalid(self, value, reason):
        assert plate(value).reason is reason


class TestDateRule:
    """Parseable dates and validity words."""

    def test_date_is_normalized(self):
        _assert(date_value("15/ENE/2025"), PASS, "2025-01-15")

    @pytest.mark.parametrize(
        ("value", "normalized"),
        [
            ("condicionada", "CONDICIONADA"),
            ("Permanente", "PERMANENTE"),
            ("Indefinido", "INDEFINIDO"),
            ("VIGENCIA PERMANENTE", "VIGENCIA PERMANENTE"),
        ],
    )
    def test_validity_words_are_not_errors(self, value, normalized):
        _assert(date_value(value), UNVERIFIED, normalized, ValidationReason.NON_DATE_VALUE)

    @pytest.mark.parametrize("value", ["31/02/2025", "ANUAL", "---", "VER CARATULA"])
    def test_unparseable_date_fails(self, value):
        _assert(date_value(value), FAIL, value, ValidationReason.FORMAT)


class TestSimpleRules:
    """Year, postal code, amount, non-empty and sex."""

    def test_year_range(self):
        next_year = datetime.now(UTC).year + 1

        assert year("1990").check is PASS
        assert year(str(next_year)).check is PASS
        assert year(str(next_year + 1)).reason is ValidationReason.OUT_OF_RANGE
        assert year("1899").reason is ValidationReason.OUT_OF_RANGE

    @pytest.mark.parametrize(
        ("value", "reason"),
        [("99", ValidationReason.LENGTH), ("20X4", ValidationReason.FORMAT), ("20²4", ValidationReason.FORMAT)],
    )
    def test_year_format(self, value, reason):
        assert year(value).reason is reason

    @pytest.mark.parametrize(
        ("value", "check", "reason"),
        [("64000", PASS, None), ("6400", FAIL, ValidationReason.LENGTH), ("64OOO", FAIL, ValidationReason.FORMAT)],
    )
    def test_postal_code(self, value, check, reason):
        outcome = postal_code(value)

        assert (outcome.check, outcome.reason) == (check, reason)

    def test_amount(self):
        _assert(amount("$12,500.00"), PASS, "12500.00")
        _assert(amount("SIN VALOR"), FAIL, "SIN VALOR", ValidationReason.FORMAT)

    def test_non_empty(self):
        _assert(non_empty("EM  44238637"), PASS, "EM 44238637")

    @pytest.mark.parametrize(("value", "normalized"), [("h", "H"), ("MUJER", "M"), ("X", "X")])
    def test_sex(self, value, normalized):
        _assert(sex(value), PASS, normalized)

    def test_sex_unknown(self):
        _assert(sex("F"), FAIL, "F", ValidationReason.FORMAT)

    @pytest.mark.parametrize(("value", "normalized"), [("person", "PERSON"), ("COMPANY", "COMPANY")])
    def test_owner_type(self, value, normalized):
        _assert(owner_type(value), PASS, normalized)

    def test_owner_type_unknown(self):
        _assert(owner_type("MORAL"), FAIL, "MORAL", ValidationReason.FORMAT)


class TestPersonNameRule:
    """Letters and the punctuation of names; a well-formed name stays unverified."""

    @pytest.mark.parametrize(
        "value",
        [
            "GLORIA",
            "MARÍA JOSÉ",
            "PEÑA NIETO",
            "MÜLLER",
            "O'BRIEN",
            "O\u2019BRIEN",
            "O\u2018BRIEN",
            "O`BRIEN",
            "GARCÍA-LÓPEZ",
            "MA. GUADALUPE",
            "DE LA ROSA",
            "PEGAZZO, S.A. DE C.V.",
            "LÓPEZ & ASOCIADOS",
        ],
    )
    def test_valid(self, value):
        _assert(person_name(value), UNVERIFIED, value)

    def test_acute_accent_used_as_apostrophe_passes_after_normalization(self):
        assert person_name(upper("O\u00b4CONNOR")).check is UNVERIFIED

    def test_spaces_are_collapsed(self):
        _assert(person_name("  ANA   SOFÍA "), UNVERIFIED, "ANA SOFÍA")

    @pytest.mark.parametrize("value", ["GL0RIA", "JUAN 2", "MAR1A", "ANA@SOFIA", "JOSE_LUIS", "ANA/SOFIA"])
    def test_digit_or_symbol_fails(self, value):
        _assert(person_name(value), FAIL, value, ValidationReason.FORMAT)


class TestGetValidator:
    """Validators declared by name in the doc types."""

    def test_regex(self):
        assert get_validator("regex:[0-9A-F]{32}")("6f0e1a2b-3c4d-5e6f-7a8b-9c0d1e2f3a4b").check is PASS

    def test_named(self):
        assert get_validator("vin") is vin

    def test_unknown_name(self):
        with pytest.raises(ValueError, match="Unknown validator 'iban'"):
            get_validator("iban")
