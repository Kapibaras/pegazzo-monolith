from typing import Annotated

from fastapi import APIRouter, Body, Depends, Path, Query, status

from app.auth import AuthUser, RequiresAuth
from app.dependencies import ServiceFactory, reject_unknown_query_params
from app.enum.auth import Role
from app.schemas.driver import (
    DriverCreateSchema,
    DriverDetailResponseSchema,
    DriverExpelledCheckResponseSchema,
    DriverExpelledCheckSchema,
    DriverExpelSchema,
    DriverListQuerySchema,
    DriverListResponseSchema,
    DriverPatchSchema,
    DriverResponseSchema,
    DriverStatusSchema,
)
from app.schemas.user import ActionSuccess
from app.services.driver import DriverService

router = APIRouter(prefix="/management/drivers", tags=["Drivers"])

_IMAGE_ERRORS = {
    400: {
        "description": (
            "Besides the field validations, a new image URL (`photo`) is rejected with a stable `code`: "
            "`invalid_upload_reference` (not issued for this driver), `uploaded_file_missing`, `empty_file`, "
            "`file_too_large` or `uploaded_file_mismatch`; an invalid stored image is deleted."
        ),
    },
    503: {"description": "`storage_unavailable`: the file storage could not be reached to check the file; retry later."},
}


@router.get(
    "",
    response_model=DriverListResponseSchema,
    status_code=status.HTTP_200_OK,
    dependencies=[reject_unknown_query_params(DriverListQuerySchema)],
)
def list_drivers(
    params: Annotated[DriverListQuerySchema, Query()],
    service: DriverService = Depends(ServiceFactory.driver_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN, Role.EMPLOYEE])),
) -> DriverListResponseSchema:
    """Return a paginated, filtered and sorted list of drivers."""
    return service.list_drivers(params)


@router.post(
    "",
    response_model=DriverResponseSchema,
    status_code=status.HTTP_201_CREATED,
)
def create_driver(
    body: DriverCreateSchema = Body(..., description="Driver data"),
    service: DriverService = Depends(ServiceFactory.driver_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> DriverResponseSchema:
    """Register a new driver."""
    return service.create_driver(data=body)


@router.post(
    "/expelled/check",
    response_model=DriverExpelledCheckResponseSchema,
    response_model_exclude_none=True,
    status_code=status.HTTP_200_OK,
)
def check_expelled_driver(
    body: DriverExpelledCheckSchema = Body(..., description="CURP, license number or both"),
    service: DriverService = Depends(ServiceFactory.driver_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> DriverExpelledCheckResponseSchema:
    """Check whether a CURP or license number belongs to an expelled driver, before registering anyone."""
    return service.check_expelled(body.curp, body.license_number)


@router.get("/{driver_id}", response_model=DriverDetailResponseSchema, status_code=status.HTTP_200_OK)
def get_driver(
    driver_id: str,
    service: DriverService = Depends(ServiceFactory.driver_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN, Role.EMPLOYEE])),
) -> DriverDetailResponseSchema:
    """Return the full detail for a single driver."""
    return service.get_driver(driver_id)


@router.patch(
    "/{driver_id}/status",
    response_model=DriverResponseSchema,
    status_code=status.HTTP_200_OK,
)
def change_driver_status(
    driver_id: str = Path(..., description="Driver id"),
    body: DriverStatusSchema = Body(..., description="New driver status"),
    service: DriverService = Depends(ServiceFactory.driver_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> DriverResponseSchema:
    """Change a driver's operational status."""
    return service.change_driver_status(driver_id, body)


@router.post(
    "/{driver_id}/expel",
    response_model=DriverResponseSchema,
    status_code=status.HTTP_200_OK,
)
def expel_driver(
    driver_id: str = Path(..., description="Driver id"),
    body: DriverExpelSchema = Body(..., description="Expulsion reason"),
    service: DriverService = Depends(ServiceFactory.driver_service),
    user: AuthUser = Depends(RequiresAuth([Role.OWNER])),
) -> DriverResponseSchema:
    """Expel a driver permanently; the CURP and license number can never be registered again."""
    return service.expel_driver(driver_id, body, user.username)


@router.patch(
    "/{driver_id}/archive",
    response_model=DriverResponseSchema,
    status_code=status.HTTP_200_OK,
)
def archive_driver(
    driver_id: str = Path(..., description="Driver id"),
    service: DriverService = Depends(ServiceFactory.driver_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> DriverResponseSchema:
    """Archive a driver by setting archived_at."""
    return service.archive_driver(driver_id)


@router.patch(
    "/{driver_id}/unarchive",
    response_model=DriverResponseSchema,
    status_code=status.HTTP_200_OK,
)
def unarchive_driver(
    driver_id: str = Path(..., description="Driver id"),
    service: DriverService = Depends(ServiceFactory.driver_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> DriverResponseSchema:
    """Restore an archived driver."""
    return service.unarchive_driver(driver_id)


@router.patch(
    "/{driver_id}",
    response_model=DriverResponseSchema,
    status_code=status.HTTP_200_OK,
    responses={
        **_IMAGE_ERRORS,
        403: {
            "description": (
                "`field_requires_owner`: a non-owner changed a document-sourced field (name, surnames or CURP, "
                "`identificationNumber`); the detail lists the fields, never the values."
            ),
            "content": {
                "application/json": {
                    "example": {
                        "detail": "Only an owner can change these document-sourced fields: name, surnames",
                        "code": "field_requires_owner",
                    },
                },
            },
        },
    },
)
def update_driver(
    driver_id: str = Path(..., description="Driver id"),
    body: DriverPatchSchema = Body(..., description="Fields to update"),
    service: DriverService = Depends(ServiceFactory.driver_service),
    user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> DriverResponseSchema:
    """Update a driver's fields partially (excluding status).

    Only an owner can change the name, surnames or CURP; an administrator sending the stored value is accepted.
    """
    return service.update_driver(driver_id, body, user_role=user.role)


@router.delete(
    "/{driver_id}",
    response_model=ActionSuccess,
    status_code=status.HTTP_200_OK,
)
def delete_driver(
    driver_id: str = Path(..., description="Driver id"),
    service: DriverService = Depends(ServiceFactory.driver_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> ActionSuccess:
    """Delete an archived driver (soft delete when it has history, cascade delete otherwise)."""
    return service.delete_driver(driver_id)
