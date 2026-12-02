import re

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

SIMILARITY_THRESHOLD = 0.3
_FOLIO_HINT_RE = re.compile(r"[-(\d]")


def escape_like(text: str) -> str:
    """Escape LIKE wildcards so the text is matched literally."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def id_match_conditions(column, text: str) -> tuple:
    """Return the exact, prefix and fragment case-insensitive match conditions for an id column."""
    escaped = escape_like(text)
    return column.ilike(escaped), column.ilike(f"{escaped}%"), column.ilike(f"%{escaped}%")


def looks_like_folio(text: str) -> bool:
    """Return True when the text contains a hyphen, a parenthesis or a digit, as folios do."""
    return _FOLIO_HINT_RE.search(text) is not None


def ranked_search(id_column, text: str, field_matches: list) -> tuple:
    """Return the match condition and the priority expression of a folio plus fields search.

    The exact id always ranks first. Id prefix and fragment rank above the fields only when the text looks like a
    folio; otherwise they rank below them, as a fallback.
    """
    id_exact, id_prefix, id_fragment = id_match_conditions(id_column, text)
    if looks_like_folio(text):
        ranked = [id_exact, id_prefix, id_fragment, *field_matches]
    else:
        ranked = [id_exact, *field_matches, id_prefix, id_fragment]
    priority = case(*((condition, len(ranked) - rank) for rank, condition in enumerate(ranked)), else_=0)
    return or_(id_fragment, *field_matches), priority


def word_match(column, text: str):
    """Return the indexable word-similarity condition between the text and the column."""
    return column.op("%>")(text)


def set_word_similarity_threshold(db: Session) -> None:
    """Set the pg_trgm word similarity threshold for the current transaction."""
    db.execute(select(func.set_config("pg_trgm.word_similarity_threshold", str(SIMILARITY_THRESHOLD), True)))
