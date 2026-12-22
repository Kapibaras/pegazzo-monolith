from fastapi import APIRouter, Body, Depends, status

from app.auth import AuthUser, RequiresAuth
from app.dependencies import ServiceFactory, reject_unknown_query_params
from app.enum.auth import Role
from app.schemas.car import (
    CarDetailResponseSchema,
    CarListQuerySchema,
    CarListResponseSchema,
    CarResponseSchema,
    CarSchema,
    CarStatusUpdateSchema,
    CarUpdateSchema,
)
from app.schemas.car_folio import CarFolioRequestSchema, CarFolioResponseSchema
from app.schemas.user import ActionSuccess
from app.services.car import CarService
from app.services.car_folio import CarFolioService

router = APIRouter(prefix="/management/cars", tags=["Cars"])

_IMAGE_ERRORS = {
    400: {
        "description": (
            "Besides the field validations, a new image URL (`agencyImage`, `photos`) is rejected with a stable `code`: "
            "`invalid_upload_reference` (not issued for this car and slot), `uploaded_file_missing`, `empty_file`, "
            "`file_too_large` or `uploaded_file_mismatch`; an invalid stored image is deleted."
        ),
    },
    503: {"description": "`storage_unavailable`: the file storage could not be reached to check the file; retry later."},
}


@router.get(
    "",
    response_model=CarListResponseSchema,
    status_code=status.HTTP_200_OK,
    dependencies=[reject_unknown_query_params(CarListQuerySchema)],
)
def list_cars(
    params: CarListQuerySchema = Depends(CarListQuerySchema),
    service: CarService = Depends(ServiceFactory.car_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN, Role.EMPLOYEE])),
) -> CarListResponseSchema:
    """List cars with optional filters, fuzzy search, sorting and pagination.

    - **search**: fuzzy match over make, model and id. A 4-digit token is treated as a year filter.
      Precedence: exact id > model > make > id prefix > id fragment; when the text looks like a folio
      (hyphen, parenthesis or digit) id prefix and fragment go before model. Plate is not searched.
    - **year**: exact year filter (e.g. 2022). Overrides any year token found in search.
    - **status**: AVAILABLE, RENTED, IN_REPAIR or ARCHIVED.
    - **archived**: set to true to retrieve ARCHIVED cars; defaults to false (non-archived cars only).
    - **associateId**: only cars linked to this associate; an unknown id returns an empty page.
    - **sortBy**: make, plate, status, year or created_at.
    - **sortOrder**: asc or desc.
    """
    return service.list_cars(params)


@router.get("/{car_id}", response_model=CarDetailResponseSchema, status_code=status.HTTP_200_OK)
def get_car(
    car_id: str,
    service: CarService = Depends(ServiceFactory.car_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN, Role.EMPLOYEE])),
) -> CarDetailResponseSchema:
    """Return the full detail for a car.

    Includes all car fields, the insurance policies, linked associate, documents with presigned GET URLs
    and computed expiry status, and the assigned driver from the active contract (if any).

    Returns 404 if the car does not exist.
    """
    return service.get_car(car_id)


@router.post(
    "/folio",
    response_model=CarFolioResponseSchema,
    status_code=status.HTTP_200_OK,
)
def compute_car_folio(
    body: CarFolioRequestSchema = Body(..., description="Inputs for folio computation"),
    service: CarFolioService = Depends(ServiceFactory.car_folio_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> CarFolioResponseSchema:
    """Compute the internal folio for a car without persisting anything.

    The folio encodes the owner prefix, associate initials, car model abbreviation,
    transmission (`TA` for both TA and TA_CVT, `TM` for manual) and a per-associate consecutive counter.

    Returns 400 if the associate does not exist or the make/model pair is not
    registered in the CarModel catalog.
    """
    return service.compute_folio(data=body)


@router.post(
    "",
    response_model=CarResponseSchema,
    status_code=status.HTTP_201_CREATED,
)
def create_car(
    body: CarSchema = Body(..., description="Car data"),
    service: CarService = Depends(ServiceFactory.car_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> CarResponseSchema:
    """Register a new car with status AVAILABLE.

    The color must be one of the finite list and is stored with its canonical spelling. The financing
    contract number is dropped when the car is liquidated. Tires are not part of this request.
    """
    return service.create_car(data=body)


@router.patch(
    "/{car_id}",
    response_model=CarResponseSchema,
    status_code=status.HTTP_200_OK,
    responses={
        **_IMAGE_ERRORS,
        403: {
            "description": (
                "`field_requires_owner`: a non-owner changed a document-sourced field (plate, VIN, engine, make, model, "
                "year, passengers, legal owner, invoice and financing data read from documents); the detail lists the "
                "fields, never the values."
            ),
            "content": {
                "application/json": {
                    "example": {
                        "detail": "Only an owner can change these document-sourced fields: plate, vin",
                        "code": "field_requires_owner",
                    },
                },
            },
        },
    },
)
def update_car(
    car_id: str,
    body: CarUpdateSchema = Body(..., description="Fields to update; omitted fields are left unchanged"),
    service: CarService = Depends(ServiceFactory.car_service),
    user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> CarResponseSchema:
    """Update a car partially (car data, associate and image URLs).

    The status is changed through `PATCH /{car_id}/status`. Documents and the assigned driver are
    managed elsewhere. Changing `vin` or `plate` re-validates uniqueness (excluding the car itself).

    The policies are managed through `/{car_id}/policies`.

    Only an owner can change a document-sourced field; an administrator sending the stored value is accepted.

    Returns 404 if the car does not exist; 403 `field_requires_owner` if a non-owner changes a document-sourced
    field; 400 if the vin/plate already exist, the associate does not exist, or the resulting financing data is
    incomplete; 422 if the body is empty or invalid.
    """
    return service.update_car(car_id, body, user_role=user.role)


@router.patch("/{car_id}/status", response_model=CarResponseSchema, status_code=status.HTTP_200_OK)
def update_car_status(
    car_id: str,
    body: CarStatusUpdateSchema = Body(..., description="New status"),
    service: CarService = Depends(ServiceFactory.car_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> CarResponseSchema:
    """Change the car status (AVAILABLE, RENTED or IN_REPAIR).

    Returns 404 if the car does not exist; 400 if the car is archived, or with code
    `car_status_not_assignable` if the status is ARCHIVED (use the archive endpoint); 422 if the
    status is not a valid value.
    """
    return service.update_status(car_id, body.status)


@router.patch("/{car_id}/archive", response_model=CarResponseSchema, status_code=status.HTTP_200_OK)
def archive_car(
    car_id: str,
    service: CarService = Depends(ServiceFactory.car_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> CarResponseSchema:
    """Archive a car (sets `status = ARCHIVED` and `archived_at`).

    Returns 404 if the car does not exist and 400 if it is already archived or has an active or
    upcoming assignment ("Cannot archive a car with an active or upcoming assignment").
    """
    return service.archive_car(car_id)


@router.patch("/{car_id}/unarchive", response_model=CarResponseSchema, status_code=status.HTTP_200_OK)
def unarchive_car(
    car_id: str,
    service: CarService = Depends(ServiceFactory.car_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> CarResponseSchema:
    """Restore an archived car (sets `status = AVAILABLE` and clears `archived_at`).

    Returns 404 if the car does not exist and 400 if it is not archived.
    """
    return service.unarchive_car(car_id)


@router.delete("/{car_id}", response_model=ActionSuccess, status_code=status.HTTP_200_OK)
def delete_car(
    car_id: str,
    service: CarService = Depends(ServiceFactory.car_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> ActionSuccess:
    """Delete an archived car.

    A car without history (contracts, transactions, events, incidences) is permanently deleted along
    with its exclusive documents, and its storage files are moved to the `deleted/` prefix. A car
    with history is soft-deleted: its data is kept but it disappears from every endpoint. Its VIN and
    plate stay reserved.

    Returns 404 if the car does not exist and 400 if it is not archived ("Car must be archived before deletion").
    """
    return service.delete_car(car_id)
