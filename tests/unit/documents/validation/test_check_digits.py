import pytest

from app.documents.validation.banks import BANK_CODES
from app.documents.validation.check_digits import (
    clabe_bank_name,
    clabe_control_digit,
    curp_check_digit,
    is_valid_curp,
    is_valid_rfc,
    lookalike_correction,
    rfc_check_char,
    vin_check_digit,
)


class TestCurp:
    """RENAPO verifier digit."""

    @pytest.mark.parametrize("curp", ["HEGG560427MVZRRL04", "BEML920313HCMLNS09", "MAHJ280603MSPRRV09"])
    def test_published_examples_pass(self, curp):
        assert curp_check_digit(curp) == curp[17]
        assert is_valid_curp(curp)

    @pytest.mark.parametrize("curp", ["HEGG560427MVZRRL05", "HEGG56O427MVZRRL04", "HEGG560427MVZRRL0"])
    def test_wrong_digit_or_format_fails(self, curp):
        assert not is_valid_curp(curp)


class TestRfc:
    """SAT check character and generic RFC allow-list."""

    @pytest.mark.parametrize(
        ("rfc", "expected"),
        [("GODE561231GR8", "8"), ("CLV0602102I4", "4"), ("CLV060210214", "5"), ("GODE561231AJ0", "0"), ("GODE561231AEA", "A")],
    )
    def test_check_char(self, rfc, expected):
        assert rfc_check_char(rfc) == expected

    @pytest.mark.parametrize("rfc", ["GODE561231GR8", "CLV0602102I4", "XAXX010101000", "XEXX010101000"])
    def test_valid(self, rfc):
        assert is_valid_rfc(rfc)

    @pytest.mark.parametrize("rfc", ["CLV060210214", "GODE561231GR9", "XAXX010101001", "GODE56123"])
    def test_invalid(self, rfc):
        assert not is_valid_rfc(rfc)

    def test_generic_rfc_does_not_pass_the_algorithm(self):
        assert rfc_check_char("XAXX010101000") != "0"


class TestVin:
    """ISO 3779 position-9 check digit."""

    @pytest.mark.parametrize(
        ("vin", "expected"),
        [("MR2BF8C30P0014382", "0"), ("MR2BF8C30P0014362", "5"), ("1M8GDM9AXKP042788", "X")],
    )
    def test_check_digit(self, vin, expected):
        assert vin_check_digit(vin) == expected


class TestClabe:
    """Banxico control digit and bank catalog."""

    @pytest.mark.parametrize(
        ("clabe", "expected"),
        [("002010077777777771", "1"), ("032180000118359719", "9"), ("012180001234567891", "9")],
    )
    def test_control_digit(self, clabe, expected):
        assert clabe_control_digit(clabe) == expected

    @pytest.mark.parametrize(
        ("clabe", "bank"),
        [("002010077777777771", "BANAMEX"), ("012180001234567899", "BBVA MEXICO"), ("646180000000000000", "STP")],
    )
    def test_bank_name(self, clabe, bank):
        assert clabe_bank_name(clabe) == bank

    def test_code_outside_the_catalog(self):
        assert clabe_bank_name("032180000118359719") is None

    def test_catalog_codes_are_three_digits(self):
        assert all(len(code) == 3 and code.isdigit() for code in BANK_CODES)


class TestLookalikeCorrection:
    """Only one valid single-character substitution is accepted."""

    def test_spike_rfc_is_corrected(self):
        assert lookalike_correction("CLV060210214", "LLLDDDDDDAAA", is_valid_rfc) == "CLV0602102I4"

    def test_letter_read_in_a_digit_position(self):
        assert lookalike_correction("HEGG56O427MVZRRL04", "LLLLDDDDDDLLLLLLAD", is_valid_curp) == "HEGG560427MVZRRL04"

    def test_no_candidate(self):
        assert lookalike_correction("HEGG560427MVZRRL05", "LLLLDDDDDDLLLLLLAD", is_valid_curp) is None

    def test_two_candidates_is_no_correction(self):
        assert lookalike_correction("A1B0", "AAAA", lambda value: value in {"AIB0", "A1BO"}) is None

    def test_only_positions_whose_class_allows_the_replacement(self):
        tried = []
        lookalike_correction("1O", "DD", lambda value: tried.append(value) or False)

        assert tried == ["10"]
