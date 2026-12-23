from fastapi import status
from pydantic.alias_generators import to_camel

from app.errors import PegazzoException


class DocumentTypeNotAllowedException(PegazzoException):
    """Raised when a document type cannot be uploaded in a registration flow or is not allowed for a section/entity."""

    def __init__(self, doc_type: str, scope: str = "a registration flow"):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Document type '{doc_type}' is not allowed for {scope}",
            code="document_type_not_allowed",
        )


class TooManyFilesException(PegazzoException):
    """Raised when an upload has more files than its document type allows."""

    def __init__(self, doc_type: str, max_files: int):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Document type '{doc_type}' accepts at most {max_files} file(s)",
            code="too_many_files",
        )


class EmptyFileException(PegazzoException):
    """Raised when a declared or stored file size is zero or negative."""

    def __init__(self, index: int | None = None):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The file is empty" if index is None else f"File {index} is empty",
            code="empty_file",
        )


class FileTooLargeException(PegazzoException):
    """Raised when a declared or stored file size exceeds its limit; the limit is returned in ``max_bytes``."""

    def __init__(self, index: int | None, max_bytes: int):
        subject = "The file" if index is None else f"File {index}"
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{subject} exceeds the maximum size of {max_bytes} bytes ({max_bytes // (1024 * 1024)} MB)",
            code="file_too_large",
            extra={"max_bytes": max_bytes},
        )


class AnalysisNotFoundException(PegazzoException):
    """Raised when an analysis does not exist or belongs to another user (never reveals which)."""

    def __init__(self, analysis_id: object):
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Analysis '{analysis_id}' was not found",
            code="analysis_not_found",
        )


class AnalysisConsumedException(PegazzoException):
    """Raised when an analysis was already promoted to final documents."""

    def __init__(self, analysis_id: object):
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Analysis '{analysis_id}' was already used",
            code="analysis_consumed",
        )


class AnalysisNotAnalyzedException(PegazzoException):
    """Raised when an analyzable document is promoted without a successful analysis."""

    def __init__(self, analysis_id: object, analysis_status: str):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Analysis '{analysis_id}' is '{analysis_status}' and cannot be saved without a successful analysis",
            code="analysis_not_analyzed",
        )


class AnalysisFileMissingException(PegazzoException):
    """Raised when a temporary file of an analysis is not in storage (never uploaded or already cleaned up)."""

    def __init__(self, analysis_id: object, index: int):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File {index} of analysis '{analysis_id}' was not uploaded or has expired",
            code="analysis_file_missing",
        )


class AnalysisFileChangedException(PegazzoException):
    """Raised when a temporary file is not the version that was analyzed."""

    def __init__(self, analysis_id: object, index: int):
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"File {index} of analysis '{analysis_id}' changed after it was analyzed",
            code="analysis_file_changed",
        )


class AnalysisDuplicatedException(PegazzoException):
    """Raised when the same analysis is sent more than once in a promotion."""

    def __init__(self, analysis_id: object):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Analysis '{analysis_id}' was sent more than once",
            code="analysis_duplicated",
        )


class ManualEntryRequiresOwnerException(PegazzoException):
    """Raised when a non-owner sends manual-entry analyses."""

    def __init__(self):
        super().__init__(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an owner can save a document with manually typed data",
            code="manual_entry_requires_owner",
        )


class FieldRequiresOwnerException(PegazzoException):
    """Raised when a non-owner sends a document-sourced field with a value only an owner may set."""

    def __init__(self, fields: list[str]):
        super().__init__(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Only an owner can change these document-sourced fields: {', '.join(to_camel(f) for f in fields)}",
            code="field_requires_owner",
        )


class ManualEntryNotAllowedException(PegazzoException):
    """Raised when an analysis cannot be saved by manual entry (not failed, or rejected as a wrong document)."""

    def __init__(self, analysis_id: object):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Analysis '{analysis_id}' cannot be saved by manual entry",
            code="manual_entry_not_allowed",
        )


class SectionDocumentRequiredException(PegazzoException):
    """Raised when a section is saved without exactly one document of a required type."""

    def __init__(self, doc_type: str, section: str):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"The {section} section requires exactly one '{doc_type}' document",
            code="section_document_required",
        )


class AnalysisEntityMismatchException(PegazzoException):
    """Raised when a section is saved with an analysis made for another entity, or without one."""

    def __init__(self, analysis_id: object, entity_type: str, entity_id: str):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Analysis '{analysis_id}' was not made for {entity_type} '{entity_id}'; analyze it with that entity",
            code="analysis_entity_mismatch",
        )


class DeclaredTypeMismatchException(PegazzoException):
    """Raised when the analysis request declares another type than the upload."""

    def __init__(self, declared_type: str, uploaded_type: str):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"The analysis was uploaded as '{uploaded_type}', not '{declared_type}'",
            code="declared_type_mismatch",
        )


class DocumentTypeNotAnalyzableException(PegazzoException):
    """Raised when the declared type is not analyzed by AI (evidence-only documents)."""

    def __init__(self, doc_type: str):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Document type '{doc_type}' is not analyzed; save it as evidence with its section",
            code="document_type_not_analyzable",
        )


class AnalysisFileInvalidException(PegazzoException):
    """Raised when a stored file does not have the content type or size declared at upload."""

    def __init__(self, analysis_id: object, index: int):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File {index} of analysis '{analysis_id}' does not match the declared content type or size",
            code="analysis_file_invalid",
        )


class AnalysisInProgressException(PegazzoException):
    """Raised when the analysis is being analyzed by another request."""

    def __init__(self, analysis_id: object):
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Analysis '{analysis_id}' is being analyzed; wait a few seconds and call again",
            code="analysis_in_progress",
        )


class EntityNotFoundException(PegazzoException):
    """Raised when the entity of the analysis context does not exist."""

    def __init__(self, entity_type: str, entity_id: str):
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"The {entity_type} '{entity_id}' was not found",
            code="entity_not_found",
        )
