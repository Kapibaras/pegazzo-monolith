from fastapi import status

from app.errors import PegazzoException


class InvalidUploadReferenceException(PegazzoException):
    """Raised when a key or image URL was not issued by our upload URL for this entity."""

    def __init__(self):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The file reference was not issued for this entity; request a new upload URL",
            code="invalid_upload_reference",
        )


class UploadedFileMissingException(PegazzoException):
    """Raised when the referenced file was never uploaded to storage."""

    def __init__(self):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The file was not uploaded; upload it with the upload URL first",
            code="uploaded_file_missing",
        )


class UploadedFileMismatchException(PegazzoException):
    """Raised when the stored file does not have an allowed content type or the declared content type or size."""

    def __init__(self):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The uploaded file does not match the declared content type or size",
            code="uploaded_file_mismatch",
        )


class DocumentKeyInUseException(PegazzoException):
    """Raised when the uploaded file is already linked to another document."""

    def __init__(self):
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            detail="The file is already linked to another document",
            code="document_key_in_use",
        )


class StorageUnavailableException(PegazzoException):
    """Raised when the storage cannot be reached to check an uploaded file."""

    def __init__(self):
        super().__init__(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The file storage is not available; try again later",
            code="storage_unavailable",
        )
