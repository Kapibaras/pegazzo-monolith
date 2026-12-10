from sqlalchemy.exc import IntegrityError

from app.errors.insurance import (
    InsuranceInUseException,
    InsuranceNameAlreadyExistsException,
    InsuranceNotFoundException,
)
from app.models.car import Insurance
from app.repositories.insurance import InsuranceRepository
from app.schemas.insurance import InsurancePatchSchema, InsuranceResponseSchema, InsuranceSchema


class InsuranceService:
    """Insurance service class."""

    def __init__(self, repository: InsuranceRepository):
        self.repository = repository

    def _to_response(self, insurance: Insurance, car_count: int | None = None) -> InsuranceResponseSchema:
        if car_count is None:
            car_count = self.repository.count_cars_by_insurer([insurance.id]).get(insurance.id, 0)
        return InsuranceResponseSchema(
            id=insurance.id,
            name=insurance.name,
            email=insurance.email,
            telephones=insurance.telephones,
            car_count=car_count,
        )

    def _ensure_name_free(self, name: str, insurance_id: int | None = None) -> None:
        existing = self.repository.get_by_name(name)
        if existing and existing.id != insurance_id:
            raise InsuranceNameAlreadyExistsException(name)

    def create(self, data: InsuranceSchema) -> InsuranceResponseSchema:
        """Create a new insurance provider; the name must be unique ignoring case."""
        self._ensure_name_free(data.name)

        insurance = Insurance(
            name=data.name,
            email=data.email,
            telephones=data.telephones or [],
        )
        try:
            created = self.repository.create(insurance)
        except IntegrityError as ex:
            raise InsuranceNameAlreadyExistsException(data.name) from ex
        return self._to_response(created, car_count=0)

    def list_all(self, search: str | None = None) -> list[InsuranceResponseSchema]:
        """List all insurance providers with the number of cars that have a policy of each one."""
        insurances = self.repository.list_all(search=search)
        counts = self.repository.count_cars_by_insurer([insurance.id for insurance in insurances])
        return [self._to_response(insurance, counts.get(insurance.id, 0)) for insurance in insurances]

    def update(self, insurance_id: int, data: InsurancePatchSchema) -> InsuranceResponseSchema:
        """Update an insurance provider partially; an explicit null email removes it."""
        insurance = self.repository.get_by_id(insurance_id)
        if not insurance:
            raise InsuranceNotFoundException(insurance_id)

        if data.name is not None and data.name != insurance.name:
            self._ensure_name_free(data.name, insurance_id)
            insurance.name = data.name

        if "email" in data.model_fields_set:
            insurance.email = data.email

        if data.telephones is not None:
            insurance.telephones = data.telephones

        try:
            updated = self.repository.update(insurance)
        except IntegrityError as ex:
            raise InsuranceNameAlreadyExistsException(insurance.name) from ex
        return self._to_response(updated)

    def delete(self, insurance_id: int) -> None:
        """Delete an insurance provider if no policy uses it."""
        insurance = self.repository.get_by_id(insurance_id)
        if not insurance:
            raise InsuranceNotFoundException(insurance_id)

        if self.repository.is_used_by_policy(insurance_id):
            raise InsuranceInUseException(insurance_id)

        self.repository.delete(insurance)
