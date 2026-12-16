from fastapi import APIRouter, Body, Depends, Path, status

from app.auth import AuthUser, RequiresAuth
from app.dependencies import ServiceFactory
from app.enum.auth import Role
from app.schemas.document import (
    DocumentConfirmSchema,
    DocumentDetailSchema,
    DocumentResponseSchema,
    UploadUrlRequestSchema,
    UploadUrlResponseSchema,
)
from app.schemas.user import ActionSuccess
from app.services.document import DocumentService

router = APIRouter(prefix="/management/documents", tags=["Documents"])

_SIZE_ERRORS = {
    400: {
        "description": (
            "Validation error with a stable `code`: `unsupported_content_type`, `empty_file` or `file_too_large` "
            "(the limit is returned in `max_bytes`)."
        ),
        "content": {
            "application/json": {
                "example": {"detail": "The file exceeds ...", "code": "file_too_large", "max_bytes": 15728640},
            },
        },
    },
}

_STORED_FILE_ERRORS = {
    400: {
        "description": (
            "The stored file was rejected with a stable `code`: `invalid_upload_reference` (not issued for this entity), "
            "`uploaded_file_missing`, `empty_file`, `file_too_large` or `uploaded_file_mismatch`; "
            "an invalid stored file is deleted."
        ),
    },
    409: {"description": "`document_key_in_use`: the file is already linked to another document."},
    503: {"description": "`storage_unavailable`: the file storage could not be reached to check the file; retry later."},
}


@router.post(
    "/upload-url",
    response_model=UploadUrlResponseSchema,
    status_code=status.HTTP_200_OK,
    responses=_SIZE_ERRORS,
)
def request_upload_url(
    body: UploadUrlRequestSchema = Body(...),
    service: DocumentService = Depends(ServiceFactory.document_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> UploadUrlResponseSchema:
    """Generate a presigned PUT URL for uploading a document to private storage.

    Allowed content types: application/pdf, image/jpeg, image/png, image/webp; up to UPLOAD_MAX_DOCUMENT_BYTES.
    The client must PUT the file binary directly to the returned URL, with the declared size, before confirming.
    """
    return service.request_upload_url(body)


@router.post("", response_model=DocumentResponseSchema, status_code=status.HTTP_201_CREATED, responses=_STORED_FILE_ERRORS)
def create_document(
    body: DocumentConfirmSchema = Body(...),
    service: DocumentService = Depends(ServiceFactory.document_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> DocumentResponseSchema:
    """Create a Document record and link it to the target entity after uploading the file."""
    return service.create_document(body)


@router.get("/{document_id}", response_model=DocumentDetailSchema)
def get_document(
    document_id: int = Path(..., description="ID of the document"),
    service: DocumentService = Depends(ServiceFactory.document_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN, Role.EMPLOYEE])),
) -> DocumentDetailSchema:
    """Get document metadata and a temporary presigned download URL."""
    return service.get_document(document_id)


@router.delete("/{document_id}", response_model=ActionSuccess)
def delete_document(
    document_id: int = Path(..., description="ID of the document"),
    service: DocumentService = Depends(ServiceFactory.document_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> ActionSuccess:
    """Delete a document record."""
    service.delete_document(document_id)
    return {"message": f"Document '{document_id}' was successfully deleted."}
