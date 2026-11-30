from sqlalchemy import func, select
from sqlalchemy.orm import Session

SIMILARITY_THRESHOLD = 0.3


def escape_like(text: str) -> str:
    """Escape LIKE wildcards so the text is matched literally."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def id_match_conditions(column, text: str) -> tuple:
    """Return the exact, prefix and fragment case-insensitive match conditions for an id column."""
    escaped = escape_like(text)
    return column.ilike(escaped), column.ilike(f"{escaped}%"), column.ilike(f"%{escaped}%")


def word_match(column, text: str):
    """Return the indexable word-similarity condition between the text and the column."""
    return column.op("%>")(text)


def set_word_similarity_threshold(db: Session) -> None:
    """Set the pg_trgm word similarity threshold for the current transaction."""
    db.execute(select(func.set_config("pg_trgm.word_similarity_threshold", str(SIMILARITY_THRESHOLD), True)))
