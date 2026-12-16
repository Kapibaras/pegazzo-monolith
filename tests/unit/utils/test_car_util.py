import pytest

from app.utils.car import CAR_COLORS, canonical_car_color, normalize_agency_color


class TestCanonicalCarColor:
    """Colors of the finite list, matched ignoring accents, case and surrounding spaces."""

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("Café", "Café"),
            ("cafe", "Café"),
            ("CAFÉ", "Café"),
            ("  blanco ", "Blanco"),
            ("plata", "Plata"),
        ],
    )
    def test_returns_canonical_color(self, value, expected):
        assert canonical_car_color(value) == expected

    @pytest.mark.parametrize("value", ["White", "Gris Plata", "", "Azul marino"])
    def test_unknown_color_returns_none(self, value):
        assert canonical_car_color(value) is None

    def test_list_is_the_one_of_the_design(self):
        assert CAR_COLORS == (
            "Blanco",
            "Negro",
            "Gris",
            "Plata",
            "Rojo",
            "Azul",
            "Verde",
            "Amarillo",
            "Naranja",
            "Café",
            "Beige",
            "Dorado",
            "Morado",
            "Rosa",
        )

    def test_every_listed_color_is_its_own_canonical_value(self):
        assert all(canonical_car_color(color) == color for color in CAR_COLORS)


class TestNormalizeAgencyColor:
    """Agency color stored trimmed, with single spaces and capitalized words."""

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("gris plata", "Gris Plata"),
            ("  ROJO   cristal  ", "Rojo Cristal"),
            ("azul", "Azul"),
            ("   ", ""),
        ],
    )
    def test_normalizes(self, value, expected):
        assert normalize_agency_color(value) == expected
