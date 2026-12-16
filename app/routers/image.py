from fastapi import APIRouter, Body, Depends, Path, status

from app.auth import AuthUser, RequiresAuth
from app.dependencies import ServiceFactory
from app.enum.auth import Role
from app.schemas.image import (
    CarAddPhotoSchema,
    CarAgencyImageSchema,
    CarRemovePhotoSchema,
    DriverPhotoSchema,
    ImageUploadUrlRequestSchema,
    ImageUploadUrlResponseSchema,
)
from app.schemas.user import ActionSuccess
from app.services.image import ImageService

router = APIRouter(prefix="/management/images", tags=["Images"])

_SIZE_ERRORS = {
    400: {
        "description": (
            "Validation error with a stable `code`: `unsupported_content_type`, `empty_file` or `file_too_large` "
            "(the limit is returned in `max_bytes`)."
        ),
        "content": {
            "application/json": {
                "example": {"detail": "The file exceeds ...", "code": "file_too_large", "max_bytes": 10485760},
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
    503: {"description": "`storage_unavailable`: the file storage could not be reached to check the file; retry later."},
}


@router.post(
    "/upload-url",
    response_model=ImageUploadUrlResponseSchema,
    status_code=status.HTTP_200_OK,
    responses=_SIZE_ERRORS,
)
def request_upload_url(
    body: ImageUploadUrlRequestSchema = Body(...),
    service: ImageService = Depends(ServiceFactory.image_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> ImageUploadUrlResponseSchema:
    """Generate a presigned PUT URL for uploading an image to the public bucket.

    Allowed content types: image/jpeg, image/png, image/webp; up to UPLOAD_MAX_IMAGE_BYTES.
    Returns the presigned PUT URL and the deterministic public URL immediately.
    """
    return service.request_upload_url(body)


@router.patch("/cars/{car_id}/agency-image", response_model=ActionSuccess, responses=_STORED_FILE_ERRORS)
def set_car_agency_image(
    car_id: str = Path(..., description="ID of the car"),
    body: CarAgencyImageSchema = Body(...),
    service: ImageService = Depends(ServiceFactory.image_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> ActionSuccess:
    """Set or replace the agency (hero) image for a car."""
    service.set_car_agency_image(car_id, body)
    return {"message": f"Agency image for car '{car_id}' was successfully updated."}


@router.post(
    "/cars/{car_id}/photos",
    response_model=ActionSuccess,
    status_code=status.HTTP_201_CREATED,
    responses=_STORED_FILE_ERRORS,
)
def add_car_photo(
    car_id: str = Path(..., description="ID of the car"),
    body: CarAddPhotoSchema = Body(...),
    service: ImageService = Depends(ServiceFactory.image_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> ActionSuccess:
    """Add a photo to the car's photos array. Maximum 4 photos per car."""
    service.add_car_photo(car_id, body)
    return {"message": f"Photo added to car '{car_id}' successfully."}


@router.delete("/cars/{car_id}/photos", response_model=ActionSuccess)
def remove_car_photo(
    car_id: str = Path(..., description="ID of the car"),
    body: CarRemovePhotoSchema = Body(...),
    service: ImageService = Depends(ServiceFactory.image_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> ActionSuccess:
    """Remove a photo URL from the car's photos array."""
    service.remove_car_photo(car_id, body)
    return {"message": f"Photo removed from car '{car_id}' successfully."}


@router.patch("/drivers/{driver_id}/photo", response_model=ActionSuccess, responses=_STORED_FILE_ERRORS)
def set_driver_photo(
    driver_id: str = Path(..., description="ID of the driver"),
    body: DriverPhotoSchema = Body(...),
    service: ImageService = Depends(ServiceFactory.image_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> ActionSuccess:
    """Set or replace the profile photo for a driver."""
    service.set_driver_photo(driver_id, body)
    return {"message": f"Photo for driver '{driver_id}' was successfully updated."}
