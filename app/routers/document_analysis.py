from fastapi import APIRouter, Body, Depends, status
from fastapi.responses import JSONResponse

from app.auth import AuthUser, RequiresAuth
from app.dependencies import ServiceFactory
from app.enum.auth import Role
from app.schemas.document_analysis import (
    AnalysisConflictSchema,
    AnalysisRejectedSchema,
    AnalysisResultSchema,
    AnalysisUnavailableSchema,
    AnalysisUploadUrlRequestSchema,
    AnalysisUploadUrlResponseSchema,
    AnalyzeRequestSchema,
)
from app.services.document_analysis import DocumentAnalysisService

router = APIRouter(prefix="/management/documents/analysis", tags=["Document analysis"])


@router.post(
    "/upload-url",
    response_model=AnalysisUploadUrlResponseSchema,
    status_code=status.HTTP_200_OK,
    responses={
        400: {
            "description": (
                "Validation error with a stable `code`: `document_type_not_allowed`, `too_many_files`, "
                "`unsupported_content_type`, `empty_file` or `file_too_large` (the limit is returned in `max_bytes`)."
            ),
            "content": {
                "application/json": {
                    "example": {"detail": "File 0 exceeds ...", "code": "file_too_large", "max_bytes": 15728640},
                },
            },
        },
        403: {"description": "Only owners and administrators can request uploads."},
    },
)
def request_analysis_upload_url(
    body: AnalysisUploadUrlRequestSchema = Body(...),
    service: DocumentAnalysisService = Depends(ServiceFactory.document_analysis_service),
    user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> AnalysisUploadUrlResponseSchema:
    """Start a temporary analysis and get one presigned PUT URL per file.

    Use it before the vehicle, driver or associate exists. The declared type must be uploadable in a registration
    flow, with at most the files its type allows (INE: front and back). Each file must be PDF, JPEG, PNG or WebP,
    non-empty and at most 15 MB. The browser PUTs each file to its URL with the exact `Content-Type` and
    `Content-Length` declared (both are signed); URLs expire after one hour.

    The returned `analysis_id` is only usable by its creator. It is analyzed by `POST /management/documents/analysis`
    and becomes final documents when a registration section is saved. Not consumed analyses are deleted after 24 h.
    """
    return service.request_upload_urls(body, user)


@router.post(
    "",
    response_model=AnalysisResultSchema,
    status_code=status.HTTP_200_OK,
    responses={
        400: {
            "description": (
                "Precondition failed, with a stable `code`: `declared_type_mismatch`, `document_type_not_analyzable`, "
                "`document_type_not_allowed` (type not allowed for `entity_type`), `analysis_file_missing` (not "
                "uploaded or expired) or `analysis_file_invalid` (content type or size differ from the upload)."
            ),
        },
        403: {"description": "Only owners and administrators can analyze documents."},
        404: {"description": "`analysis_not_found` (unknown, expired or of another user) or `entity_not_found`."},
        409: {
            "model": AnalysisConflictSchema,
            "description": (
                "`analysis_consumed` (already saved in a section), `analysis_in_progress` (being analyzed: wait a "
                "few seconds and call again, do not upload again) or `analysis_attempts_exceeded` (too many failed "
                "runs: upload again, or an owner can type the data; includes `manual_entry_allowed`)."
            ),
        },
        422: {
            "model": AnalysisRejectedSchema,
            "description": (
                "`analysis_rejected`: the document is not acceptable; no prefill. Upload another file (new "
                "`analysis_id`), except for `cross_check_conflict`, which is validated again when `entity_id` or "
                "`related_analysis_ids` change. An invalid request body also returns `422`, with only `detail`."
            ),
        },
        500: {
            "description": (
                "Unexpected error, with only `detail`. The analysis can be analyzed again; the run counts when the "
                "provider was already called."
            ),
        },
        503: {
            "model": AnalysisUnavailableSchema,
            "description": (
                "`provider_unavailable` (retry the same `analysis_id` later), `ai_service_unavailable` (service "
                "configuration, billing or quota; does not spend a run) or `extraction_failed`. The analysis is "
                "marked failed; it can be analyzed again until its runs are spent, then the next call returns "
                "`409 analysis_attempts_exceeded`."
            ),
        },
    },
)
async def analyze_document(
    body: AnalyzeRequestSchema = Body(...),
    service: DocumentAnalysisService = Depends(ServiceFactory.document_analysis_service),
    user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> JSONResponse:
    """Analyze an uploaded document and return the data that pre-fills the registration form.

    The whole analysis runs within the request (usually 10-15 s, at most about 60 s when the provider has to be
    retried). `entity_type` says which form the document fills (the same INE fills a driver or an associate);
    `entity_id` cross-checks an existing entity and `related_analysis_ids` cross-checks other analyzed documents of
    the same registration. A finished analysis is returned from storage on repeated calls without a new provider
    call. `manual_entry_allowed` (in `422`, `503` and `analysis_attempts_exceeded`) is true only for an owner and
    never for a wrong document.
    """
    outcome = await service.analyze(body, user)
    return JSONResponse(status_code=outcome.status_code, content=outcome.body)
