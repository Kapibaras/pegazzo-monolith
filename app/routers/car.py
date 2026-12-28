from fastapi import APIRouter, Body, Depends, status

from app.auth import AuthUser, RequiresAuth
from app.dependencies import ServiceFactory, reject_unknown_query_params
from app.enum.auth import Role
from app.schemas.car import (
    CarDetailResponseSchema,
    CarIdentitySchema,
    CarInvoiceSectionSchema,
    CarListQuerySchema,
    CarListResponseSchema,
    CarRegistrationRequirementsSchema,
    CarResponseSchema,
    CarStatusUpdateSchema,
    CarTechnicalSectionSchema,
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


@router.get(
    "/registration/requirements",
    response_model=CarRegistrationRequirementsSchema,
    status_code=status.HTTP_200_OK,
)
def get_registration_requirements(
    service: CarService = Depends(ServiceFactory.car_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> CarRegistrationRequirementsSchema:
    """Return the document types of the invoice section, required and optional, for `liquidated` and `financed`.

    The same lists decide when `sections.invoice` of a car is complete.
    """
    return service.registration_requirements()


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
    responses={
        400: {
            "description": (
                "Duplicated `id`, `vin` or `plate`; unknown associate; `section_document_required` (not exactly one "
                "circulation card); and the promotion codes: `document_type_not_allowed`, `analysis_not_analyzed`, "
                "`analysis_duplicated`, `manual_entry_not_allowed`, `analysis_file_missing`, `uploaded_file_mismatch`."
            ),
        },
        403: {
            "description": (
                "`field_requires_owner`: an administrator sent a document-sourced value that differs from the one read "
                "from the circulation card (or left a read value empty); `manual_entry_requires_owner`: an administrator "
                "sent manualAnalysisIds."
            ),
        },
        404: {"description": "`analysis_not_found`: unknown analysis, or created by another user."},
        409: {"description": "`analysis_consumed` or `analysis_file_changed`."},
    },
)
def create_car(
    body: CarIdentitySchema = Body(..., description="Identity section: the circulation card data and its documents"),
    service: CarService = Depends(ServiceFactory.car_service),
    user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> CarResponseSchema:
    """Register a car by its identity section, with status AVAILABLE.

    Requires exactly one circulation card: an `analyzed` analysis in `analysisIds`, or, for an owner only, a
    failed or rejected one in `manualAnalysisIds` with the data typed by hand. Plates can be attached as evidence
    (uploaded, no analysis). The car and its documents are saved in one transaction: if any step fails nothing is
    saved. `documents[].expiryDate` sets the expiry of a document; when omitted, the one read is kept.

    The invoice, financing, battery and tires are saved later by their sections; `GET /{car_id}` returns
    `sections` with the completeness of each one.
    """
    return service.create_identity(data=body, caller=user)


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


@router.put(
    "/{car_id}/invoice",
    response_model=CarDetailResponseSchema,
    status_code=status.HTTP_200_OK,
    responses={
        400: {
            "description": (
                "`car_archived`; missing financing data of a financed car; `section_document_required` (a required "
                "document missing, or two of the same type); `analysis_entity_mismatch` (an analysis made for another "
                "entity or without one); and the promotion codes: `document_type_not_allowed`, `analysis_not_analyzed`, "
                "`analysis_duplicated`, `manual_entry_not_allowed`, `analysis_file_missing`, `uploaded_file_mismatch`."
            ),
        },
        403: {
            "description": (
                "`field_requires_owner`: an administrator sent a document-sourced value that differs from the one read, "
                "left a read value empty, or changed a stored one without a new document; `manual_entry_requires_owner`."
            ),
        },
        404: {"description": "Unknown or deleted car; `analysis_not_found`."},
        409: {"description": "`analysis_consumed` or `analysis_file_changed`."},
    },
)
def save_invoice_section(
    car_id: str,
    body: CarInvoiceSectionSchema = Body(..., description="Invoice and financing section and its documents"),
    service: CarService = Depends(ServiceFactory.car_service),
    user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> CarDetailResponseSchema:
    """Save the invoice and financing section of a car with its documents, in one transaction.

    Documents (`GET /registration/requirements`): liquidated, the invoice; financed, the invoice letter and the
    invoice without value, plus optionally the credit contract and the amortization table. Plates can be attached
    as evidence. Each analysis must have been made for this car (`entityId`). A required document already linked
    does not have to be sent again; a new one of the same type replaces it (plates accumulate).

    A financed car requires the financing agency, purchase date, term and remaining amount. A liquidated car keeps
    its financing data as history; the financing values sent are ignored. `unitBillingValue` is optional.

    Returns the car detail with `sections`.
    """
    return service.save_invoice_section(car_id, body, caller=user)


@router.put(
    "/{car_id}/technical",
    response_model=CarDetailResponseSchema,
    status_code=status.HTTP_200_OK,
    responses={
        400: {"description": "`car_archived`."},
        404: {"description": "Unknown or deleted car."},
    },
)
def save_technical_section(
    car_id: str,
    body: CarTechnicalSectionSchema = Body(..., description="The four tires and the battery"),
    service: CarService = Depends(ServiceFactory.car_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> CarDetailResponseSchema:
    """Save the technical section of a car: one tire per position (FL, FR, RL, RR) and the battery.

    Saving it again replaces the tire data. Returns the car detail with `sections`.
    """
    return service.save_technical_section(car_id, body)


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
