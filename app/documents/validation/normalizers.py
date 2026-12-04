import re
import unicodedata
from datetime import date
from decimal import Decimal

TWO_DIGIT_YEAR_PIVOT = 50

NAME_ABBREVIATIONS = {"MA": "MARIA", "GPE": "GUADALUPE", "FCO": "FRANCISCO"}

MONTHS = {
    "ENE": 1,
    "FEB": 2,
    "MAR": 3,
    "ABR": 4,
    "MAY": 5,
    "JUN": 6,
    "JUL": 7,
    "AGO": 8,
    "SEP": 9,
    "SET": 9,
    "OCT": 10,
    "NOV": 11,
    "DIC": 12,
}

_DATE_SEPARATORS = re.compile(r"[\s/\-.,]+")
_DATE_CONNECTORS = re.compile(r"\bDEL?\b")
_AMOUNT_NOISE = re.compile(r"\$|\bMXN\b|\bM\.?\s?N\.?(?=\s|$)|\s")
_AMOUNT = re.compile(r"-?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?")
_COMPACT_NOISE = re.compile(r"[\s\-.]")
_PUNCTUATION = re.compile(r"[^\w\s]")


def strip_accents(value: str) -> str:
    """Remove diacritics except the Ñ (`Café` -> `Cafe`, `Ñ` stays)."""
    marked = value.replace("Ñ", "\0").replace("ñ", "\1")
    plain = "".join(c for c in unicodedata.normalize("NFKD", marked) if not unicodedata.combining(c))
    return plain.replace("\0", "Ñ").replace("\1", "ñ")


def upper(value: str) -> str:
    """Upper-case, collapse inner whitespace and fold compatibility characters (`２０²４` -> `2024`)."""
    return " ".join(unicodedata.normalize("NFKC", value).split()).upper()


def compact(value: str) -> str:
    """Upper-case identifier without spaces, hyphens or dots (`abc-123 4` -> `ABC1234`)."""
    return _COMPACT_NOISE.sub("", value).upper()


def words(value: str) -> list[str]:
    """Upper-case words without accents or punctuation (`Quálitas, S.A.` -> `['QUALITAS', 'S', 'A']`)."""
    return _PUNCTUATION.sub(" ", strip_accents(value).upper()).split()


def name_tokens(value: str) -> list[str]:
    """Words of a person name with the common abbreviations expanded (`Ma. José` -> `['MARIA', 'JOSE']`)."""
    return [NAME_ABBREVIATIONS.get(word, word) for word in words(value)]


def title_words(value: str) -> str:
    """Trim, collapse spaces and capitalize each word (`gris   plata` -> `Gris Plata`)."""
    return " ".join(word.capitalize() for word in value.split())


def _year(token: str) -> int | None:
    if not token.isdigit() or len(token) not in {2, 4}:
        return None
    number = int(token)
    if len(token) == 4:
        return number
    return 2000 + number if number < TWO_DIGIT_YEAR_PIVOT else 1900 + number


def _month(token: str) -> int | None:
    if token.isdigit():
        return int(token)
    return MONTHS.get(token[:3]) if len(token) >= 3 else None


def normalize_date(value: str) -> str | None:
    """Return the date as ISO `YYYY-MM-DD`, or ``None`` when it is not a recognizable date.

    Accepts `dd/mm/yyyy`, `dd-mm-yyyy`, `dd.mm.yyyy`, `yyyy-mm-dd`, Spanish month names and abbreviations
    (`15/ENE/2025`, `15 de enero de 2025`) and two-digit years (`00`-`49` -> 2000s, `50`-`99` -> 1900s).
    """
    text = _DATE_CONNECTORS.sub(" ", strip_accents(value).upper())
    tokens = [token for token in _DATE_SEPARATORS.split(text) if token]
    if len(tokens) != 3:
        return None
    if len(tokens[0]) == 4 and tokens[0].isdigit():
        year_token, month_token, day_token = tokens
    else:
        day_token, month_token, year_token = tokens
    year, month = _year(year_token), _month(month_token)
    if year is None or month is None or not day_token.isdigit():
        return None
    try:
        return date(year, month, int(day_token)).isoformat()
    except ValueError:
        return None


def normalize_amount(value: str) -> Decimal | None:
    """Return the amount as ``Decimal`` without `$`, `MXN`, `M.N.` or thousands separators, or ``None``."""
    text = _AMOUNT_NOISE.sub("", value.upper())
    return Decimal(text.replace(",", "")) if _AMOUNT.fullmatch(text) else None
