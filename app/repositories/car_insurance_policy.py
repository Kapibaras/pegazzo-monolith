from sqlalchemy import func

from app.errors.database import DBOperationError
from app.models.car import Car
from app.models.car_insurance_policy import CarInsurancePolicy
from app.utils.logging_config import logger

from .abstract import DBRepository


class CarInsurancePolicyRepository(DBRepository):
    """Data-access layer for the insurance policies of a car."""

    def get_by_id(self, policy_id: int) -> CarInsurancePolicy | None:
        """Retrieve a policy by id."""
        return self.db.query(CarInsurancePolicy).filter(CarInsurancePolicy.id == policy_id).first()

    def count_for_car(self, car_id: str, *, lock: bool = False) -> int:
        """Return how many policies the car has.

        Pass lock=True to lock the car row (FOR UPDATE) so concurrent creations are serialized; a car without
        policies has no policy rows to lock.
        """
        if lock:
            self.db.query(Car).filter(Car.id == car_id).with_for_update().first()
        return self.db.query(func.count(CarInsurancePolicy.id)).filter(CarInsurancePolicy.car_id == car_id).scalar()

    def create(self, policy: CarInsurancePolicy) -> CarInsurancePolicy:
        """Persist a new policy."""
        try:
            self.db.add(policy)
            self.db.commit()
            self.db.refresh(policy)
        except Exception as ex:
            self.db.rollback()
            logger.error("Error creating insurance policy for car %s: %s", policy.car_id, ex, exc_info=True)
            raise DBOperationError("Error creating insurance policy in the database") from ex
        return policy

    def update(self, policy: CarInsurancePolicy) -> CarInsurancePolicy:
        """Update an existing policy."""
        try:
            self.db.commit()
            self.db.refresh(policy)
        except Exception as ex:
            self.db.rollback()
            logger.error("Error updating insurance policy %s: %s", policy.id, ex, exc_info=True)
            raise DBOperationError("Error updating insurance policy in the database") from ex
        return policy

    def delete(self, policy: CarInsurancePolicy) -> None:
        """Delete a policy."""
        try:
            self.db.delete(policy)
            self.db.commit()
        except Exception as ex:
            self.db.rollback()
            logger.error("Error deleting insurance policy %s: %s", policy.id, ex, exc_info=True)
            raise DBOperationError("Error deleting insurance policy") from ex
