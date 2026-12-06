import pytest

from app.documents.validation.consistency import (
    amounts_sum,
    curp_birth_date,
    curp_sex,
    dates_in_order,
    distrusted_fields,
    elector_key_birth_date,
    elector_key_sex,
    run_consistency,
)
from app.enum.document import ValidationReason

CURP = "HEGG560427MVZRRL04"
ELECTOR_KEY = "HRGRGL56042730M800"
CHECKS = [
    {"check": "curp_birth_date", "fields": ["curp", "date_of_birth"]},
    {"check": "elector_key_birth_date", "fields": ["clave_elector", "date_of_birth"]},
    {"check": "curp_sex", "fields": ["curp", "gender"]},
]
DISTRUST_CHECKS = [{**CHECKS[0], "distrust": "date_of_birth"}, *CHECKS[1:]]


class TestEncodedBirthDateAndSex:
    """CURP and clave de elector against the extracted birth date and sex."""

    def test_curp_birth_date(self):
        assert curp_birth_date(CURP, "1956-04-27")
        assert not curp_birth_date(CURP, "1956-04-28")

    def test_curp_born_from_2000_uses_a_letter_at_position_17(self):
        assert curp_birth_date("MAHJ050603MSPRRVA9", "2005-06-03")
        assert not curp_birth_date("MAHJ050603MSPRRVA9", "1905-06-03")

    def test_curp_sex(self):
        assert curp_sex(CURP, "M")
        assert not curp_sex(CURP, "H")

    def test_elector_key(self):
        assert elector_key_birth_date(ELECTOR_KEY, "1956-04-27")
        assert not elector_key_birth_date(ELECTOR_KEY, "1965-04-27")
        assert elector_key_sex(ELECTOR_KEY, "M")
        assert not elector_key_sex(ELECTOR_KEY, "H")


class TestAmountsAndDates:
    """Invoice totals and date order."""

    @pytest.mark.parametrize(
        ("subtotal", "tax", "total", "consistent"),
        [
            ("387931.03", "62068.97", "450000.00", True),
            ("387931.03", "62068.97", "450000.99", True),
            ("387931.03", "62068.97", "450001.01", False),
            ("387931.03", "62068.97", "405000.00", False),
        ],
    )
    def test_amounts_sum(self, subtotal, tax, total, consistent):
        assert amounts_sum(subtotal, tax, total) is consistent

    @pytest.mark.parametrize(
        ("earlier", "later", "in_order"),
        [
            ("2025-01-15", "2026-01-15", True),
            ("2025-01-15", "2025-01-15", True),
            ("2026-01-15", "2025-01-15", False),
            ("2016", "2026", True),
            ("2026", "2016", False),
            ("2025", "2024-01-01", True),
        ],
    )
    def test_dates_in_order(self, earlier, later, in_order):
        assert dates_in_order(earlier, later) is in_order


class TestRunConsistency:
    """Declared checks run only on trusted values."""

    def test_all_consistent(self):
        values = {"curp": CURP, "clave_elector": ELECTOR_KEY, "date_of_birth": "1956-04-27", "gender": "M"}

        assert run_consistency(CHECKS, values) == []

    def test_reasons_are_reported_once(self):
        values = {"curp": CURP, "clave_elector": ELECTOR_KEY, "date_of_birth": "1957-04-27", "gender": "H"}

        assert run_consistency(CHECKS, values) == [
            ValidationReason.INCONSISTENT_BIRTH_DATE,
            ValidationReason.INCONSISTENT_SEX,
        ]

    def test_checks_with_a_missing_value_are_skipped(self):
        assert run_consistency(CHECKS, {"curp": CURP, "gender": "H"}) == [ValidationReason.INCONSISTENT_SEX]


class TestDistrustedFields:
    """Field without a check digit named by a failing check."""

    def test_failing_check_distrusts_its_field(self):
        values = {"curp": CURP, "clave_elector": ELECTOR_KEY, "date_of_birth": "1956-08-08", "gender": "H"}

        assert distrusted_fields(DISTRUST_CHECKS, values) == {"date_of_birth": ValidationReason.INCONSISTENT_BIRTH_DATE}

    def test_passing_check_distrusts_nothing(self):
        values = {"curp": CURP, "clave_elector": ELECTOR_KEY, "date_of_birth": "1956-04-27", "gender": "M"}

        assert distrusted_fields(DISTRUST_CHECKS, values) == {}
