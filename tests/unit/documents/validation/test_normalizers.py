from decimal import Decimal

import pytest

from app.documents.validation.normalizers import (
    compact,
    name_tokens,
    normalize_amount,
    normalize_date,
    strip_accents,
    title_words,
    upper,
    words,
)


class TestNormalizeDate:
    """Dates to ISO `YYYY-MM-DD`."""

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("15/01/2025", "2025-01-15"),
            ("15-01-2025", "2025-01-15"),
            ("15.01.2025", "2025-01-15"),
            ("5/1/2025", "2025-01-05"),
            ("2025-01-15", "2025-01-15"),
            ("15/ENE/2025", "2025-01-15"),
            ("15-ago-2024", "2024-08-15"),
            ("01/SEPT/2024", "2024-09-01"),
            ("15 de enero de 2025", "2025-01-15"),
            ("3 DE DICIEMBRE DEL 2026", "2026-12-03"),
            ("15 febrero 2025", "2025-02-15"),
            ("15/01/25", "2025-01-15"),
            ("27/04/56", "1956-04-27"),
            ("01/01/49", "2049-01-01"),
            ("01/01/50", "1950-01-01"),
        ],
    )
    def test_recognized(self, value, expected):
        assert normalize_date(value) == expected

    @pytest.mark.parametrize(
        "value",
        [
            "31/02/2025",
            "15/13/2025",
            "CONDICIONADA",
            "PERMANENTE",
            "2025",
            "15/01",
            "15/XYZ/2025",
            "15/01/202",
            "15/01/2025 10:30",
        ],
    )
    def test_not_a_date(self, value):
        assert normalize_date(value) is None


class TestNormalizeAmount:
    """Amounts to ``Decimal``."""

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("1234.50", Decimal("1234.50")),
            ("$1,234,567.89", Decimal("1234567.89")),
            ("$ 450,000.00 MXN", Decimal("450000.00")),
            ("12,500.00 M.N.", Decimal("12500.00")),
            ("12500 MN", Decimal(12500)),
            ("-15.00", Decimal("-15.00")),
        ],
    )
    def test_recognized(self, value, expected):
        assert normalize_amount(value) == expected

    @pytest.mark.parametrize("value", ["", "SIN VALOR", "12.5.0", "$", "1,2a", "1234,56", "1.234,56", "1,00", "12,34,567"])
    def test_not_an_amount(self, value):
        assert normalize_amount(value) is None


class TestTextNormalizers:
    """Upper case, compact form and accents."""

    def test_upper_collapses_spaces(self):
        assert upper("  rojo   cristal ") == "ROJO CRISTAL"

    def test_upper_folds_full_width_and_superscript_digits(self):
        assert upper("\uff12\uff10\u00b24") == "2024"

    @pytest.mark.parametrize(
        ("value", "expected"),
        [("abc-123 4", "ABC1234"), ("MR2.BF8C30P0014382.", "MR2BF8C30P0014382"), ("peña", "PEÑA")],
    )
    def test_compact(self, value, expected):
        assert compact(value) == expected

    def test_strip_accents_keeps_enye(self):
        assert strip_accents("Café Ñandú") == "Cafe Ñandu"


class TestNames:
    """Words, person names and capitalized words."""

    def test_words_drop_accents_and_punctuation(self):
        assert words("Quálitas, S.A. de C.V.") == ["QUALITAS", "S", "A", "DE", "C", "V"]

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("Ma. José Peña", ["MARIA", "JOSE", "PEÑA"]),
            ("GPE.  hernández", ["GUADALUPE", "HERNANDEZ"]),
            ("Fco. J. López", ["FRANCISCO", "J", "LOPEZ"]),
        ],
    )
    def test_name_tokens(self, value, expected):
        assert name_tokens(value) == expected

    @pytest.mark.parametrize(("value", "expected"), [("gris   plata", "Gris Plata"), (" BLANCO PERLA ", "Blanco Perla")])
    def test_title_words(self, value, expected):
        assert title_words(value) == expected
