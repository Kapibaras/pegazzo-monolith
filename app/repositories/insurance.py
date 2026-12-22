from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.errors.database import DBOperationError
from app.models.car import Insurance
from app.models.car_insurance_policy import CarInsurancePolicy
from app.utils.logging_config import logger

from .abstract import DBRepository
from .search import escape_like

_NAME_INDEX = "uq_insurance_name_lower"


def _is_name_conflict(ex: IntegrityError) -> bool:
    """Return whether the violated constraint is the case-insensitive unique index on the name."""
    diag = getattr(ex.orig, "diag", None)
    return _NAME_INDEX in (getattr(diag, "constraint_name", None) or str(ex))


class InsuranceRepository(DBRepository):
    """Insurance repository class."""

    def get_by_id(self, insurance_id: int) -> Insurance | None:
        """Retrieve an insurance provider by id."""
        return self.db.query(Insurance).filter(Insurance.id == insurance_id).first()

    def get_by_name(self, name: str) -> Insurance | None:
        """Retrieve an insurance provider by name, ignoring case."""
        return self.db.query(Insurance).filter(func.lower(Insurance.name) == name.lower()).first()

    def list_all(self, search: str | None = None) -> list[Insurance]:
        """List all insurance providers, optionally filtered by name."""
        query = self.db.query(Insurance)
        if search:
            query = query.filter(Insurance.name.ilike(f"%{escape_like(search)}%", escape="\\"))
        return query.all()

    def is_used_by_policy(self, insurance_id: int) -> bool:
        """Check whether any car insurance policy uses this insurance provider."""
        return (
            self.db.query(CarInsurancePolicy.id).filter(CarInsurancePolicy.insurance_provider_id == insurance_id).first()
            is not None
        )

    def count_cars_by_insurer(self, insurance_ids: list[int]) -> dict[int, int]:
        """Return, per insurance provider id, how many distinct cars have at least one policy of it."""
        if not insurance_ids:
            return {}
        rows = (
            self.db.query(CarInsurancePolicy.insurance_provider_id, func.count(func.distinct(CarInsurancePolicy.car_id)))
            .filter(CarInsurancePolicy.insurance_provider_id.in_(insurance_ids))
            .group_by(CarInsurancePolicy.insurance_provider_id)
            .all()
        )
        return dict(rows)

    def create(self, insurance: Insurance) -> Insurance:
        """Create a new insurance provider."""
        try:
            self.db.add(insurance)
            self.db.commit()
            self.db.refresh(insurance)
        except IntegrityError as ex:
            self.db.rollback()
            if _is_name_conflict(ex):
                raise
            logger.error("Error creating insurance provider due to: %s", ex, exc_info=True)
            raise DBOperationError("Error creating insurance provider in the database") from ex
        except Exception as ex:
            self.db.rollback()
            logger.error("Error creating insurance provider due to: %s", ex, exc_info=True)
            raise DBOperationError("Error creating insurance provider in the database") from ex
        return insurance

    def update(self, insurance: Insurance) -> Insurance:
        """Update an existing insurance provider."""
        try:
            self.db.commit()
            self.db.refresh(insurance)
        except IntegrityError as ex:
            self.db.rollback()
            if _is_name_conflict(ex):
                raise
            logger.error("Error updating insurance provider %s due to: %s", insurance.id, ex, exc_info=True)
            raise DBOperationError("Error updating insurance provider in the database") from ex
        except Exception as ex:
            self.db.rollback()
            logger.error("Error updating insurance provider %s due to: %s", insurance.id, ex, exc_info=True)
            raise DBOperationError("Error updating insurance provider in the database") from ex
        return insurance

    def delete(self, insurance: Insurance) -> None:
        """Delete an insurance provider."""
        try:
            self.db.delete(insurance)
            self.db.commit()
        except Exception as ex:
            self.db.rollback()
            logger.error("Error deleting insurance provider %s due to: %s", insurance.id, ex, exc_info=True)
            raise DBOperationError("Error deleting insurance provider in the database") from ex
