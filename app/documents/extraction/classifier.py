import re
from dataclasses import dataclass
from typing import Any

from app.documents.extraction.errors import ExtractionError, ProviderErrorClass

DAILY_QUOTA_MARKERS = ("perday", "per_day")
BILLING_MARKERS = ("billing", "credit", "prepay", "spend", "payment")
SPEND_CAP_MARKERS = ("spending cap", "spend cap", "credits are depleted")
INPUT_MESSAGE_PATTERNS = (
    "unable to process input",
    "unsupported mime type",
    "inline_data",
    "file or media",
    "document has no pages",
    "request payload size exceeds",
)
CONTENT_BLOCK_REASONS = frozenset(
    {"SAFETY", "PROHIBITED_CONTENT", "SPII", "BLOCKLIST", "RECITATION", "IMAGE_SAFETY", "IMAGE_PROHIBITED_CONTENT"},
)
CONFIGURATION_CODES = frozenset({400, 401, 403, 404})
RETRY_DELAY = re.compile(r"^\s*(\d+(?:\.\d+)?)s\s*$")


@dataclass(frozen=True)
class ProviderErrorInfo:
    """What the classifier read from a provider error: class, retry delay and the provider identifiers for ops."""

    error_class: ProviderErrorClass
    retry_after: float | None
    status: str | None
    reason: str | None


def _error_body(details: Any) -> dict[str, Any]:
    if isinstance(details, dict):
        error = details.get("error", details)
        return error if isinstance(error, dict) else {}
    return {}


def _detail_items(body: dict[str, Any]) -> list[dict[str, Any]]:
    items = body.get("details")
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def _of_type(items: list[dict[str, Any]], suffix: str) -> list[dict[str, Any]]:
    return [item for item in items if str(item.get("@type", "")).endswith(suffix)]


def _retry_after(items: list[dict[str, Any]]) -> float | None:
    for item in _of_type(items, "RetryInfo"):
        match = RETRY_DELAY.match(str(item.get("retryDelay", "")))
        if match:
            return float(match.group(1))
    return None


def _quota_ids(items: list[dict[str, Any]]) -> list[str]:
    return [
        str(violation.get("quotaId", ""))
        for item in _of_type(items, "QuotaFailure")
        for violation in item.get("violations", [])
        if isinstance(violation, dict)
    ]


def _error_reason(items: list[dict[str, Any]]) -> str | None:
    reasons = [str(item["reason"]) for item in _of_type(items, "ErrorInfo") if item.get("reason")]
    return reasons[0] if reasons else None


def _mentions(text: str, markers: tuple[str, ...]) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in markers)


def classify_api_error(code: int | None, status: str | None, message: str | None, details: Any) -> ProviderErrorInfo:
    """Classify a provider HTTP error from its code, status, message and raw error body.

    An unrecognized ``400``, ``401``, ``403`` or ``404`` is ``configuration``; any other unrecognized ``4xx`` is ``transient``.
    """
    body = _error_body(details)
    items = _detail_items(body)
    status = status or body.get("status")
    message = message or body.get("message") or ""
    reason = _error_reason(items)
    retry_after = _retry_after(items)
    quota_ids = _quota_ids(items)

    if code == 429:
        if any(_mentions(quota_id, DAILY_QUOTA_MARKERS) for quota_id in quota_ids) or _mentions(
            message,
            SPEND_CAP_MARKERS,
        ):
            error_class = ProviderErrorClass.QUOTA_OR_BILLING
            retry_after = None
        else:
            error_class = ProviderErrorClass.TRANSIENT
        return ProviderErrorInfo(error_class, retry_after, status, reason or (quota_ids[0] if quota_ids else None))
    if code == 501:
        return ProviderErrorInfo(ProviderErrorClass.CONFIGURATION, None, status, reason)
    if code is None or code == 408 or code >= 500:
        return ProviderErrorInfo(ProviderErrorClass.TRANSIENT, retry_after, status, reason)
    if (
        code == 402
        or _mentions(reason or "", BILLING_MARKERS)
        or (status == "FAILED_PRECONDITION" and _mentions(message, BILLING_MARKERS))
    ):
        return ProviderErrorInfo(ProviderErrorClass.QUOTA_OR_BILLING, None, status, reason)
    if code == 413 or (code == 400 and reason is None and _mentions(message, INPUT_MESSAGE_PATTERNS)):
        return ProviderErrorInfo(ProviderErrorClass.INPUT, None, status, reason)
    if code in CONFIGURATION_CODES:
        return ProviderErrorInfo(ProviderErrorClass.CONFIGURATION, None, status, reason)
    return ProviderErrorInfo(ProviderErrorClass.TRANSIENT, retry_after, status, reason)


def classify_provider_error(exc: Exception) -> ProviderErrorClass:
    """Return the class of an extraction failure; anything that is not an ``ExtractionError`` is transient."""
    return exc.error_class if isinstance(exc, ExtractionError) else ProviderErrorClass.TRANSIENT


def is_content_block(finish_reason: str | None) -> bool:
    """Return whether a candidate finish reason means the provider refused the content."""
    return bool(finish_reason) and finish_reason.upper() in CONTENT_BLOCK_REASONS
