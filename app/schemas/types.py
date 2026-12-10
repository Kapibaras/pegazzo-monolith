import re
from datetime import UTC, datetime
from typing import Annotated

from pydantic import AfterValidator, AwareDatetime, EmailStr, Field


def _normalize_to_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


RequestUTCDatetime = Annotated[AwareDatetime, AfterValidator(_normalize_to_utc)]
"""Pydantic type for request schemas datetime fields.

Enforces timezone-aware input (rejects naive datetimes) and normalizes
any timezone to UTC before the value reaches the service layer.

Use this on any datetime field that comes from client requests, not on response schemas.
"""


_TELEPHONE_PATTERN = re.compile(r"\+?[\d\s()-]+")
_TELEPHONE_MIN_DIGITS = 7


def _validate_telephone(value: str) -> str:
    value = value.strip()
    if not _TELEPHONE_PATTERN.fullmatch(value):
        raise ValueError("A telephone may only contain digits, spaces, hyphens, parentheses and a leading +")
    if sum(char.isdigit() for char in value) < _TELEPHONE_MIN_DIGITS:
        raise ValueError(f"A telephone must have at least {_TELEPHONE_MIN_DIGITS} digits")
    return value


Telephone = Annotated[str, Field(max_length=20), AfterValidator(_validate_telephone)]
"""Telephone number: digits with spaces, hyphens, parentheses and a leading +, at least 7 digits, stored trimmed."""

LowerEmail = Annotated[EmailStr, AfterValidator(str.lower)]
"""Valid email address, stored lower-cased."""
