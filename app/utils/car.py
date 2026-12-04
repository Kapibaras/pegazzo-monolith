import unicodedata

CAR_COLORS = (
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


def _color_key(text: str) -> str:
    """Return the text trimmed, without accents and case-folded."""
    return unicodedata.normalize("NFKD", text.strip()).encode("ascii", "ignore").decode("ascii").casefold()


_COLORS_BY_KEY = {_color_key(color): color for color in CAR_COLORS}


def canonical_car_color(value: str) -> str | None:
    """Return the color of the list that matches the value ignoring accents and case, or None."""
    return _COLORS_BY_KEY.get(_color_key(value))


def normalize_agency_color(value: str) -> str:
    """Trim, collapse inner spaces and capitalize each word (`gris  plata` -> `Gris Plata`)."""
    return " ".join(word.capitalize() for word in value.split())
