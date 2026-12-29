from dataclasses import dataclass
from typing import Any

from fastapi import status

from app.documents.extraction.errors import ProviderErrorClass
from app.documents.validation.level2 import AnalysisValidationResult
from app.enum.auth import Role
from app.enum.document import AnalysisErrorCode, AnalysisStatus, DocumentErrorReason

MANUAL_ENTRY_KEY = "manual_entry_allowed"
NO_MANUAL_ENTRY_REASONS = frozenset({DocumentErrorReason.WRONG_DOCUMENT, DocumentErrorReason.CROSS_CHECK_CONFLICT})


@dataclass(frozen=True)
class AnalysisOutcome:
    """HTTP status and body of one analysis response."""

    status_code: int
    body: dict[str, Any]


@dataclass(frozen=True)
class FailureResponse:
    """How one class of extraction failure is stored, answered and alerted."""

    analysis_status: AnalysisStatus
    reason: DocumentErrorReason
    status_code: int
    detail: str
    alert: str | None = None


FAILURE_RESPONSES: dict[ProviderErrorClass, FailureResponse] = {
    ProviderErrorClass.TRANSIENT: FailureResponse(
        AnalysisStatus.FAILED,
        DocumentErrorReason.PROVIDER_UNAVAILABLE,
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "The document could not be analyzed right now; try again in a few minutes",
    ),
    ProviderErrorClass.QUOTA_OR_BILLING: FailureResponse(
        AnalysisStatus.FAILED,
        DocumentErrorReason.AI_SERVICE_UNAVAILABLE,
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "The document analysis service is not available",
        alert="ai_provider_quota_or_billing",
    ),
    ProviderErrorClass.CONFIGURATION: FailureResponse(
        AnalysisStatus.FAILED,
        DocumentErrorReason.AI_SERVICE_UNAVAILABLE,
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "The document analysis service is not available",
        alert="ai_provider_configuration",
    ),
    ProviderErrorClass.CIRCUIT_OPEN: FailureResponse(
        AnalysisStatus.FAILED,
        DocumentErrorReason.AI_SERVICE_UNAVAILABLE,
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "The document analysis service is not available",
    ),
    ProviderErrorClass.OUTPUT_LIMIT: FailureResponse(
        AnalysisStatus.FAILED,
        DocumentErrorReason.EXTRACTION_FAILED,
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "The document could not be read completely",
        alert="ai_provider_output_limit",
    ),
    ProviderErrorClass.INPUT: FailureResponse(
        AnalysisStatus.REJECTED,
        DocumentErrorReason.UNREADABLE,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "The file cannot be read; upload another file",
    ),
    ProviderErrorClass.CONTENT_BLOCKED: FailureResponse(
        AnalysisStatus.REJECTED,
        DocumentErrorReason.DOCUMENT_NOT_PROCESSABLE,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "The document cannot be processed automatically",
    ),
}


def manual_entry_allowed(role: Role, analysis_status: str, reason: str | None) -> bool:
    """Return whether *role* may type the data of an analysis that ended in *analysis_status* with *reason*.

    Never for another document or one that contradicts the saved data (``NO_MANUAL_ENTRY_REASONS``).
    """
    if role != Role.OWNER:
        return False
    if analysis_status == AnalysisStatus.FAILED.value:
        return True
    return analysis_status == AnalysisStatus.REJECTED.value and reason not in NO_MANUAL_ENTRY_REASONS


def success_body(
    analysis_id: str,
    declared_type: str,
    detected_type: str,
    validation: AnalysisValidationResult,
) -> dict[str, Any]:
    """Body of a ``200``: fields, prefill, warnings and expiry date of an acceptable document."""
    data = validation.to_dict()
    return {
        "analysis_id": analysis_id,
        "declared_type": declared_type,
        "detected_type": detected_type,
        "fields": data["fields"],
        "prefill": data["prefill"],
        "warnings": data["warnings"],
        "expiry_date": data["expiry_date"],
    }


QUALITY_REJECTION_DETAIL = "The file is not good enough to read; take or upload it again"


def rejected_body(
    reason: str,
    fields: list[str],
    detail: str | None = None,
    reasons: list[str] | None = None,
    file_index: int | None = None,
) -> dict[str, Any]:
    """Body of a ``422`` (without ``manual_entry_allowed``, computed per request).

    ``reasons`` lists every reason (the quality gate can find several, ``reason`` is the first one) and
    ``file_index`` is the file the quality gate rejected (``null`` for the other rejections).
    """
    return {
        "detail": detail or "The document is not acceptable",
        "code": AnalysisErrorCode.ANALYSIS_REJECTED.value,
        "reason": reason,
        "reasons": reasons or [reason],
        "fields": fields,
        "file_index": file_index,
    }


def unavailable_body(code: AnalysisErrorCode, detail: str) -> dict[str, Any]:
    """Body of a ``503`` or of the re-analysis cap (without ``manual_entry_allowed``)."""
    return {"detail": detail, "code": code.value}


def failure_code(response: FailureResponse) -> AnalysisErrorCode:
    """Return the response code of a failure that is not a rejection."""
    if response.reason is DocumentErrorReason.PROVIDER_UNAVAILABLE:
        return AnalysisErrorCode.PROVIDER_UNAVAILABLE
    if response.reason is DocumentErrorReason.EXTRACTION_FAILED:
        return AnalysisErrorCode.EXTRACTION_FAILED
    return AnalysisErrorCode.AI_SERVICE_UNAVAILABLE


def respond(outcome: AnalysisOutcome, role: Role, analysis_status: str, reason: str | None) -> AnalysisOutcome:
    """Add ``manual_entry_allowed`` for the caller to a ``422`` / ``503`` / ``409`` outcome; ``200`` is unchanged."""
    if outcome.status_code == status.HTTP_200_OK:
        return outcome
    body = {**outcome.body, MANUAL_ENTRY_KEY: manual_entry_allowed(role, analysis_status, reason)}
    return AnalysisOutcome(outcome.status_code, body)
