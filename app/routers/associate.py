from typing import Annotated

from fastapi import APIRouter, Body, Depends, Path, Query, status

from app.auth import AuthUser, RequiresAuth
from app.dependencies import ServiceFactory, reject_unknown_query_params
from app.enum.auth import Role
from app.schemas.associate import (
    AssociateDetailResponseSchema,
    AssociateListQuerySchema,
    AssociatePatchSchema,
    AssociateResponseSchema,
    AssociateSchema,
    AssociateSummarySchema,
)
from app.schemas.user import ActionSuccess
from app.services.associate import AssociateService

router = APIRouter(prefix="/management/cars/associate", tags=["Cars", "Associates"])


@router.post(
    "",
    response_model=AssociateResponseSchema,
    status_code=status.HTTP_201_CREATED,
)
def create_associate(
    body: AssociateSchema = Body(..., description="Associate data"),
    service: AssociateService = Depends(ServiceFactory.associate_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER])),
) -> AssociateResponseSchema:
    """Create a new associate. Owner only."""
    return service.create(data=body)


@router.get(
    "",
    response_model=list[AssociateResponseSchema | AssociateSummarySchema],
    status_code=status.HTTP_200_OK,
    dependencies=[reject_unknown_query_params(AssociateListQuerySchema)],
)
def list_associates(
    params: Annotated[AssociateListQuerySchema, Query()],
    service: AssociateService = Depends(ServiceFactory.associate_service),
    user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> list[AssociateResponseSchema] | list[AssociateSummarySchema]:
    """List all associates. Owner and admin.

    An admin gets only `id`, `name`, `surnames` and `telephones` (to pick or filter by an associate); an owner also
    gets `car_count`.
    """
    return service.list_all(user_role=user.role, search=params.search)


@router.get(
    "/{associate_id}",
    response_model=AssociateDetailResponseSchema,
    status_code=status.HTTP_200_OK,
)
def get_associate(
    associate_id: int = Path(..., description="Associate id"),
    service: AssociateService = Depends(ServiceFactory.associate_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER])),
) -> AssociateDetailResponseSchema:
    """Get an associate with the cars linked to it. Owner only."""
    return service.get(associate_id=associate_id)


@router.patch(
    "/{associate_id}",
    response_model=AssociateResponseSchema,
    status_code=status.HTTP_200_OK,
)
def update_associate(
    associate_id: int = Path(..., description="Associate id"),
    body: AssociatePatchSchema = Body(..., description="Fields to update"),
    service: AssociateService = Depends(ServiceFactory.associate_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER])),
) -> AssociateResponseSchema:
    """Update an associate. Owner only."""
    return service.update(associate_id=associate_id, data=body)


@router.delete(
    "/{associate_id}",
    response_model=ActionSuccess,
    status_code=status.HTTP_200_OK,
)
def delete_associate(
    associate_id: int = Path(..., description="Associate id"),
    service: AssociateService = Depends(ServiceFactory.associate_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER])),
) -> ActionSuccess:
    """Delete an associate. Blocked if linked to cars. Owner only."""
    service.delete(associate_id=associate_id)
    return {"message": "Associate deleted successfully"}
