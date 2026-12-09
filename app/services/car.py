from datetime import UTC, datetime

from app.enum.crm import CarStatus, ImageEntityType
from app.errors.car import (
    AssociateNotFoundException,
    CarAlreadyArchivedException,
    CarArchivedException,
    CarFinancingDataRequiredException,
    CarHasActiveAssignmentException,
    CarIdAlreadyExistsException,
    CarMustBeArchivedException,
    CarNotArchivedException,
    CarNotFoundException,
    CarPlateAlreadyExistsException,
    CarStatusNotAssignableException,
    CarVinAlreadyExistsException,
    InsuranceProviderNotFoundException,
    PolicyExpirationDateInPastException,
)
from app.models.car import Car
from app.repositories.car import CarRepository
from app.schemas.car import (
    AssignedDriverSchema,
    AssociateDetailSchema,
    CarDetailResponseSchema,
    CarListQuerySchema,
    CarListResponseSchema,
    CarSchema,
    CarTireSchema,
    CarUpdateSchema,
    DocumentDetailSchema,
    InsuranceDetailSchema,
    PaginationSchema,
)
from app.schemas.user import ActionSuccess
from app.services.uploads import verify_new_images
from app.storage import r2
from app.utils.dates import compute_expiry_status
from app.utils.logging_config import logger

_FINANCING_FIELDS = (
    "is_financed_liquidated",
    "financing_agency",
    "financing_purchase_date",
    "financing_term_months",
    "financing_remaining_amount",
)


class CarService:
    """Car service class."""

    def __init__(self, repository: CarRepository):
        """Initialize the car service with a repository."""
        self.repository = repository

    def _get_active_car(self, car_id: str) -> Car:
        """Return the car or raise 404 if it does not exist or was soft-deleted."""
        car = self.repository.get_by_id(car_id)
        if not car or car.deleted_at is not None:
            raise CarNotFoundException(car_id)
        return car

    def get_car(self, car_id: str) -> CarDetailResponseSchema:
        """Return the full detail for a single car, or raise 404 if not found."""
        car = self._get_active_car(car_id)

        documents = [
            DocumentDetailSchema(
                id=doc.id,
                type=doc.type,
                category=doc.category,
                expiry_date=doc.expiry_date,
                url=r2.generate_document_read_url(doc.url),
                expiry_status=compute_expiry_status(doc.expiry_date),
            )
            for doc in self.repository.get_car_documents(car_id)
        ]

        contract = self.repository.get_active_contract_for_car(car_id)
        assigned_driver = None
        if contract and contract.driver:
            assigned_driver = AssignedDriverSchema(
                id=contract.driver.id,
                name=contract.driver.name,
                surnames=contract.driver.surnames,
            )

        associate = None
        if car.associate:
            a = car.associate[0]
            associate = AssociateDetailSchema(
                id=a.id,
                name=a.name,
                surnames=a.surnames,
                telephones=a.telephones,
            )

        ins = car.insurance_provider
        insurance = InsuranceDetailSchema(
            id=ins.id,
            name=ins.name,
            policy_number=car.policy_number,
            policy_expiration_date=car.policy_expiration_date,
            policy_type=car.policy_type,
        )

        return CarDetailResponseSchema(
            id=car.id,
            make=car.make,
            model=car.model,
            year=car.year,
            color=car.color,
            status=car.status,
            vin=car.vin,
            plate=car.plate,
            body_type=car.body_type,
            engine_type=car.engine_type,
            transmission=car.transmission,
            engine_serial_number=car.engine_serial_number,
            odometer=car.odometer,
            doors_number=car.doors_number,
            passengers_number=car.passengers_number,
            unit_billing_value=float(car.unit_billing_value),
            bill_number=car.bill_number,
            battery_model=car.battery_model,
            battery_serial_number=car.battery_serial_number,
            battery_date=car.battery_date,
            legal_owner_name=car.legal_owner_name,
            legal_owner_surnames=car.legal_owner_surnames,
            is_financed_liquidated=car.is_financed_liquidated,
            financing_agency=car.financing_agency,
            financing_purchase_date=car.financing_purchase_date,
            financing_term_months=car.financing_term_months,
            financing_remaining_amount=car.financing_remaining_amount,
            financing_contract_number=car.financing_contract_number,
            agency_color=car.agency_color,
            notes=car.notes,
            tires=[CarTireSchema.model_validate(tire) for tire in self.repository.get_car_tires(car_id)],
            features=car.features,
            details=car.details,
            agency_image=car.agency_image,
            photos=car.photos,
            archived_at=car.archived_at,
            created_at=car.created_at,
            updated_at=car.updated_at,
            insurance=insurance,
            associate=associate,
            documents=documents,
            assigned_driver=assigned_driver,
        )

    def list_cars(self, params: CarListQuerySchema) -> CarListResponseSchema:
        """Return a paginated, filtered and sorted list of cars."""
        offset = (params.page - 1) * params.limit
        total = self.repository.count_cars(
            status=params.status,
            search=params.search,
            year=params.year,
            archived=params.archived,
            associate_id=params.associate_id,
        )
        cars = self.repository.list_cars(
            status=params.status,
            search=params.search,
            year=params.year,
            archived=params.archived,
            associate_id=params.associate_id,
            sort_by=params.sort_by,
            sort_order=params.sort_order,
            limit=params.limit,
            offset=offset,
        )
        return CarListResponseSchema(
            cars=cars,
            pagination=PaginationSchema.build(params.page, params.limit, total),
        )

    def create_car(self, data: CarSchema) -> Car:
        """Create a new car with validations."""
        if self.repository.get_by_id(data.id):
            raise CarIdAlreadyExistsException(data.id)

        if self.repository.get_by_vin(data.vin):
            raise CarVinAlreadyExistsException(data.vin)

        if self.repository.get_by_plate(data.plate):
            raise CarPlateAlreadyExistsException(data.plate)

        now_utc = datetime.now(UTC)
        if data.policy_expiration_date <= now_utc:
            raise PolicyExpirationDateInPastException

        if not self.repository.get_insurance_by_id(data.insurance_provider_id):
            raise InsuranceProviderNotFoundException(data.insurance_provider_id)

        associate = None
        if data.associate_id is not None:
            associate = self.repository.get_associate_by_id(data.associate_id)
            if not associate:
                raise AssociateNotFoundException(data.associate_id)

        car = Car(
            id=data.id,
            make=data.make,
            model=data.model,
            year=data.year,
            color=data.color,
            agency_color=data.agency_color,
            status=CarStatus.AVAILABLE,
            vin=data.vin,
            plate=data.plate,
            body_type=data.body_type,
            engine_type=data.engine_type,
            transmission=data.transmission,
            engine_serial_number=data.engine_serial_number,
            odometer=data.odometer,
            doors_number=data.doors_number,
            passengers_number=data.passengers_number,
            unit_billing_value=data.unit_billing_value,
            bill_number=data.bill_number,
            battery_model=data.battery_model,
            battery_serial_number=data.battery_serial_number,
            battery_date=data.battery_date,
            legal_owner_name=data.legal_owner_name,
            legal_owner_surnames=data.legal_owner_surnames,
            is_financed_liquidated=data.is_financed_liquidated,
            financing_agency=data.financing_agency,
            financing_purchase_date=data.financing_purchase_date,
            financing_term_months=data.financing_term_months,
            financing_remaining_amount=data.financing_remaining_amount,
            financing_contract_number=None if data.is_financed_liquidated else data.financing_contract_number,
            features=data.features,
            details=data.details,
            insurance_provider_id=data.insurance_provider_id,
            policy_number=data.policy_number,
            policy_expiration_date=data.policy_expiration_date,
            policy_type=data.policy_type,
        )

        return self.repository.create_car(car, associate)

    def update_car(self, car_id: str, data: CarUpdateSchema) -> Car:
        """Update a car partially (status excluded), re-validating uniqueness, dates and foreign keys."""
        car = self._get_active_car(car_id)

        if data.vin is not None and self.repository.get_by_vin(data.vin, exclude_id=car.id):
            raise CarVinAlreadyExistsException(data.vin)

        if data.plate is not None and self.repository.get_by_plate(data.plate, exclude_id=car.id):
            raise CarPlateAlreadyExistsException(data.plate)

        if data.policy_expiration_date is not None and data.policy_expiration_date <= datetime.now(UTC):
            raise PolicyExpirationDateInPastException

        if data.insurance_provider_id is not None and not self.repository.get_insurance_by_id(data.insurance_provider_id):
            raise InsuranceProviderNotFoundException(data.insurance_provider_id)

        associate = None
        if data.associate_id is not None:
            associate = self.repository.get_associate_by_id(data.associate_id)
            if not associate:
                raise AssociateNotFoundException(data.associate_id)

        # exclude_unset keeps explicit nulls, which clear the nullable fields (the schema rejects the rest).
        changes = data.model_dump(exclude_unset=True, exclude={"associate_id"})

        current_images = [car.agency_image, *(car.photos or [])]
        verify_new_images([changes.get("agency_image")], current_images, ImageEntityType.CAR_AGENCY_IMAGE, car.id)
        verify_new_images(changes.get("photos") or [], current_images, ImageEntityType.CAR_PHOTO, car.id)

        # Validate the financing fields against the resulting state, not only the ones sent.
        resulting = {f: changes.get(f, getattr(car, f)) for f in _FINANCING_FIELDS}
        if resulting["is_financed_liquidated"] is False:
            missing = [f for f in _FINANCING_FIELDS[1:] if resulting[f] is None]
            if missing:
                raise CarFinancingDataRequiredException(missing)

        if resulting["is_financed_liquidated"]:
            changes["financing_contract_number"] = None

        for field, value in changes.items():
            setattr(car, field, value)
        if associate is not None:
            car.associate = [associate]

        return self.repository.update_car(car)

    def update_status(self, car_id: str, new_status: CarStatus) -> Car:
        """Change the status of a car; ARCHIVED is only set by `archive_car`."""
        if new_status == CarStatus.ARCHIVED:
            raise CarStatusNotAssignableException
        car = self._get_active_car(car_id)
        if car.status == CarStatus.ARCHIVED:
            raise CarArchivedException(car_id)
        car.status = new_status
        return self.repository.update_car(car)

    def archive_car(self, car_id: str) -> Car:
        """Archive a car unless it is already archived or has an active or upcoming contract."""
        car = self._get_active_car(car_id)
        if car.status == CarStatus.ARCHIVED:
            raise CarAlreadyArchivedException(car_id)
        if self.repository.get_open_contract_for_car(car_id):
            raise CarHasActiveAssignmentException
        car.status = CarStatus.ARCHIVED
        car.archived_at = datetime.now(UTC)
        return self.repository.update_car(car)

    def unarchive_car(self, car_id: str) -> Car:
        """Restore an archived car as AVAILABLE."""
        car = self._get_active_car(car_id)
        if car.status != CarStatus.ARCHIVED:
            raise CarNotArchivedException(car_id)
        car.status = CarStatus.AVAILABLE
        car.archived_at = None
        return self.repository.update_car(car)

    def delete_car(self, car_id: str) -> ActionSuccess:
        """Delete an archived car.

        Cars with history (contracts, transactions, events or incidences) are soft-deleted and keep
        all their data. Cars without history are permanently deleted together with their exclusive
        documents; their storage objects are moved to the `deleted/` prefix (best effort).
        """
        car = self._get_active_car(car_id)
        if car.status != CarStatus.ARCHIVED:
            raise CarMustBeArchivedException

        if self.repository.has_history(car_id):
            self.repository.soft_delete_car(car)
            return ActionSuccess(message=f"Car '{car_id}' was deleted (history preserved)")

        image_urls = self._own_image_urls(car)
        document_keys = self.repository.hard_delete_car(car)

        for key in document_keys:
            self._safe_storage_call(r2.soft_delete_document, key)
        for url in image_urls:
            self._safe_storage_call(r2.soft_delete_image, url)

        return ActionSuccess(message=f"Car '{car_id}' was deleted")

    @staticmethod
    def _own_image_urls(car: Car) -> list[str]:
        """Return the car's image URLs that live under its own storage folders.

        `agency_image` and `photos` can be set from the client via PATCH, so a URL may point to another
        entity's file. Only files uploaded for this car (`car_photo/<id>/` or `car_agency_image/<id>/`)
        are safe to move; anything else is skipped and logged.
        """
        prefixes = tuple(
            r2.get_image_public_url(f"{entity_type}/{car.id}/")
            for entity_type in (ImageEntityType.CAR_AGENCY_IMAGE, ImageEntityType.CAR_PHOTO)
        )
        urls = [u for u in [car.agency_image, *(car.photos or [])] if u]
        own = [u for u in urls if u.startswith(prefixes)]
        for url in urls:
            if url not in own:
                logger.warning("Skipping image '%s' of car '%s': it is not stored under the car's own folder", url, car.id)
        return own

    @staticmethod
    def _safe_storage_call(func, arg: str) -> None:
        """Run a storage cleanup call, logging instead of failing the request."""
        try:
            func(arg)
        except Exception as ex:  # noqa: BLE001, RUF100 - best-effort cleanup must never fail the request
            logger.error("Storage cleanup failed for '%s': %s", arg, ex, exc_info=True)
