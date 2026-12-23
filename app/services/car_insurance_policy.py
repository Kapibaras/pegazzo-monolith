from datetime import UTC, datetime

from app.config.constants import InsurancePolicyConfig
from app.documents.validation.protection import protected_changes
from app.enum.crm import CarStatus
from app.errors.car import (
    CarArchivedException,
    CarNotFoundException,
    InsuranceProviderNotFoundException,
    PolicyExpirationDateInPastException,
)
from app.errors.car_insurance_policy import (
    CarInsurancePolicyNotFoundException,
    CarPolicyLimitReachedException,
    PolicyStartNotBeforeExpirationException,
)
from app.errors.document_analysis import FieldRequiresOwnerException
from app.models.car_insurance_policy import CarInsurancePolicy
from app.repositories.car import CarRepository
from app.repositories.car_insurance_policy import CarInsurancePolicyRepository
from app.schemas.car_insurance_policy import (
    CarInsurancePolicyCreateSchema,
    CarInsurancePolicyPatchSchema,
    CarInsurancePolicySchema,
    PolicyInsurerSchema,
)
from app.utils.dates import compute_expiry_status


def to_policy_schema(policy: CarInsurancePolicy) -> CarInsurancePolicySchema:
    """Build the response of a policy with its insurer and expiry status."""
    return CarInsurancePolicySchema(
        id=policy.id,
        insurer=PolicyInsurerSchema.model_validate(policy.insurance_provider),
        policy_number=policy.policy_number,
        origin=policy.origin,
        coverage_package=policy.coverage_package,
        start_date=policy.start_date,
        expiration_date=policy.expiration_date,
        expiry_status=compute_expiry_status(policy.expiration_date),
        agent_name=policy.agent_name,
        agent_phone=policy.agent_phone,
        agent_email=policy.agent_email,
    )


class CarInsurancePolicyService:
    """Business logic for the insurance policies of a car."""

    def __init__(self, repository: CarInsurancePolicyRepository, car_repository: CarRepository):
        self.repository = repository
        self.car_repository = car_repository

    def _ensure_car(self, car_id: str) -> None:
        car = self.car_repository.get_by_id(car_id)
        if not car or car.deleted_at is not None:
            raise CarNotFoundException(car_id)
        if car.status == CarStatus.ARCHIVED:
            raise CarArchivedException(car_id)

    def _get_owned(self, car_id: str, policy_id: int) -> CarInsurancePolicy:
        self._ensure_car(car_id)
        policy = self.repository.get_by_id(policy_id)
        if not policy or policy.car_id != car_id:
            raise CarInsurancePolicyNotFoundException(policy_id)
        return policy

    def _ensure_insurer(self, insurance_provider_id: int) -> None:
        if not self.car_repository.get_insurance_by_id(insurance_provider_id):
            raise InsuranceProviderNotFoundException(insurance_provider_id)

    @staticmethod
    def _check_dates(start_date: datetime | None, expiration_date: datetime, *, expiration_sent: bool) -> None:
        if expiration_sent and expiration_date <= datetime.now(UTC):
            raise PolicyExpirationDateInPastException
        if start_date is not None and start_date >= expiration_date:
            raise PolicyStartNotBeforeExpirationException

    def create_policy(self, car_id: str, data: CarInsurancePolicyCreateSchema) -> CarInsurancePolicySchema:
        """Add a policy to the car; a car has at most `InsurancePolicyConfig.MAX_PER_CAR` policies."""
        self._ensure_car(car_id)
        self._ensure_insurer(data.insurance_provider_id)
        self._check_dates(data.start_date, data.expiration_date, expiration_sent=True)

        if self.repository.count_for_car(car_id, lock=True) >= InsurancePolicyConfig.MAX_PER_CAR:
            raise CarPolicyLimitReachedException(car_id, InsurancePolicyConfig.MAX_PER_CAR)

        policy = CarInsurancePolicy(car_id=car_id, **data.model_dump())
        return to_policy_schema(self.repository.create(policy))

    def update_policy(
        self,
        car_id: str,
        policy_id: int,
        data: CarInsurancePolicyPatchSchema,
        user_role: str,
    ) -> CarInsurancePolicySchema:
        """Update the fields sent; the dates are checked against the resulting values.

        Only an owner can change a document-sourced field (`field_requires_owner`).
        """
        policy = self._get_owned(car_id, policy_id)
        changes = data.model_dump(exclude_unset=True)

        locked, changes = protected_changes(user_role, "car", changes, policy)
        if locked:
            raise FieldRequiresOwnerException(locked)

        if "insurance_provider_id" in changes:
            self._ensure_insurer(changes["insurance_provider_id"])
        self._check_dates(
            changes.get("start_date", policy.start_date),
            changes.get("expiration_date", policy.expiration_date),
            expiration_sent="expiration_date" in changes,
        )

        for field, value in changes.items():
            setattr(policy, field, value)
        return to_policy_schema(self.repository.update(policy))

    def delete_policy(self, car_id: str, policy_id: int) -> None:
        """Remove a policy of the car."""
        policy = self._get_owned(car_id, policy_id)
        self.repository.delete(policy)
