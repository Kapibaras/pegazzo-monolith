from fastapi import APIRouter, Body, Depends, Path, status

from app.auth import AuthUser, RequiresAuth
from app.dependencies import ServiceFactory
from app.enum.auth import Role
from app.schemas.car_insurance_policy import (
    CarInsurancePolicyCreateSchema,
    CarInsurancePolicyPatchSchema,
    CarInsurancePolicySchema,
)
from app.schemas.user import ActionSuccess
from app.services.car_insurance_policy import CarInsurancePolicyService

router = APIRouter(prefix="/management", tags=["Cars", "Insurance"])


@router.post(
    "/cars/{car_id}/policies",
    response_model=CarInsurancePolicySchema,
    status_code=status.HTTP_201_CREATED,
)
def create_policy(
    car_id: str = Path(..., description="Car id"),
    body: CarInsurancePolicyCreateSchema = Body(..., description="Policy data"),
    service: CarInsurancePolicyService = Depends(ServiceFactory.car_insurance_policy_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> CarInsurancePolicySchema:
    """Add an insurance policy to the car. A car has at most two policies of any origin."""
    return service.create_policy(car_id=car_id, data=body)


@router.patch(
    "/cars/{car_id}/policies/{policy_id}",
    response_model=CarInsurancePolicySchema,
    status_code=status.HTTP_200_OK,
)
def update_policy(
    car_id: str = Path(..., description="Car id"),
    policy_id: int = Path(..., description="Policy id"),
    body: CarInsurancePolicyPatchSchema = Body(..., description="Fields to update"),
    service: CarInsurancePolicyService = Depends(ServiceFactory.car_insurance_policy_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> CarInsurancePolicySchema:
    """Update a policy of the car. Only the fields sent are validated and changed."""
    return service.update_policy(car_id=car_id, policy_id=policy_id, data=body)


@router.delete(
    "/cars/{car_id}/policies/{policy_id}",
    response_model=ActionSuccess,
    status_code=status.HTTP_200_OK,
)
def delete_policy(
    car_id: str = Path(..., description="Car id"),
    policy_id: int = Path(..., description="Policy id"),
    service: CarInsurancePolicyService = Depends(ServiceFactory.car_insurance_policy_service),
    _user: AuthUser = Depends(RequiresAuth([Role.OWNER, Role.ADMIN])),
) -> ActionSuccess:
    """Remove a policy of the car."""
    service.delete_policy(car_id=car_id, policy_id=policy_id)
    return {"message": "Insurance policy removed successfully"}
