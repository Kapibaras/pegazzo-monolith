from uuid import UUID

from pydantic import BaseModel, Field

from app.config.constants import AnalysisConfig
from app.enum.document import AnalysisEntityType


class AnalysisFileSchema(BaseModel):
    """One file the browser is about to upload."""

    content_type: str = Field(..., description="MIME type: application/pdf, image/jpeg, image/png or image/webp")
    size: int = Field(..., description="Exact size in bytes; it is signed in the upload URL")


class AnalysisUploadUrlRequestSchema(BaseModel):
    """Request body to start a temporary analysis and get one presigned PUT URL per file."""

    declared_type: str = Field(..., min_length=1, max_length=40, description="Document type, e.g. 'ine'")
    files: list[AnalysisFileSchema] = Field(..., min_length=1, max_length=10)


class AnalysisUploadSchema(BaseModel):
    """Where to PUT one file."""

    key: str = Field(..., description="Storage key of the temporary file")
    url: str = Field(..., description="Presigned PUT URL; send the exact Content-Type and Content-Length declared")


class AnalysisUploadUrlResponseSchema(BaseModel):
    """Response with the analysis id and the presigned PUT URLs, in the order of the request files."""

    analysis_id: UUID
    uploads: list[AnalysisUploadSchema]
    expires_in: int = Field(..., description="Seconds until the upload URLs expire")


class AnalyzeRequestSchema(BaseModel):
    """Request body to analyze an uploaded document for one registration form."""

    analysis_id: UUID = Field(..., description="Id returned by the upload URL request")
    declared_type: str = Field(..., min_length=1, max_length=40, description="Document type of the upload, e.g. 'ine'")
    entity_type: AnalysisEntityType = Field(..., description="Form the document fills: car, driver, associate or guarantor")
    entity_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=30,
        description="Existing entity whose saved data is cross-checked (sections saved after the registration)",
    )
    related_analysis_ids: list[UUID] = Field(
        default_factory=list,
        max_length=AnalysisConfig.MAX_RELATED_ANALYSES,
        description="Other analyzed documents of the same registration, cross-checked with this one",
    )


class AnalysisFieldSchema(BaseModel):
    """One extracted field after validation."""

    value: str | None
    check: str = Field(..., description="pass, fail, corrected, unverified or conflict")
    reason: str | None = Field(default=None, description="Only when it applies")
    raw_value: str | None = Field(default=None, description="Value as read, only when the normalized value differs")
    reference_value: str | None = Field(default=None, description="Value of the other document, only on a conflict")


class AnalysisWarningSchema(BaseModel):
    """One warning for the form; the user-facing text is built by the frontend."""

    code: str
    field: str | None = None
    reason: str | None = None
    source: str | None = None


class AnalysisResultSchema(BaseModel):
    """Acceptable document: fields, form prefill, warnings and expiry date."""

    analysis_id: UUID
    declared_type: str
    detected_type: str
    fields: dict[str, AnalysisFieldSchema]
    prefill: dict[str, str | int]
    warnings: list[AnalysisWarningSchema]
    expiry_date: str | None


class AnalysisRejectedSchema(BaseModel):
    """Document not acceptable; there is no partial prefill."""

    detail: str
    code: str = Field(..., description="Always 'analysis_rejected'")
    reason: str = Field(
        ...,
        description=(
            "wrong_document, missing_key_fields, validation_failed, cross_check_conflict, unreadable, "
            "document_not_processable or a quality reason (document_not_found, too_dark, blurry); "
            "the first of `reasons`"
        ),
    )
    reasons: list[str] = Field(..., description="Every reason; the quality gate can report several for one file")
    fields: list[str] = Field(..., description="Fields that are missing or failed")
    file_index: int | None = Field(None, description="File rejected by the quality gate (0-based); null otherwise")
    manual_entry_allowed: bool = Field(..., description="Only an owner, and never for a wrong document")


class AnalysisUnavailableSchema(BaseModel):
    """The analysis could not be completed."""

    detail: str
    code: str = Field(..., description="provider_unavailable, ai_service_unavailable or extraction_failed")
    manual_entry_allowed: bool = Field(..., description="Only an owner")


class AnalysisConflictSchema(BaseModel):
    """The analysis cannot be run now."""

    detail: str
    code: str = Field(..., description="analysis_consumed, analysis_in_progress or analysis_attempts_exceeded")
    manual_entry_allowed: bool | None = Field(
        default=None,
        description="Only in analysis_attempts_exceeded: true only for an owner",
    )
