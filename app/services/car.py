import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.exc import IntegrityError

from app.auth import AuthUser
from app.config.constants import CarRegistrationConfig
from app.documents.validation.protection import protected_changes
from app.enum.auth import Role
from app.enum.crm import CarSectionStatus, CarStatus, DocumentEntityType, ImageEntityType, TirePosition
from app.enum.document import AnalysisStatus, DocumentType
from app.errors import PegazzoException
from app.errors.car import (
    AssociateNotFoundException,
    CarAlreadyArchivedException,
    CarArchivedException,
    CarFinancingDataRequiredException,
    CarHasActiveAssignmentException,
    CarIdAlreadyExistsException,
    CarLegalOwnerInvalidException,
    CarMustBeArchivedException,
    CarNotArchivedException,
    CarNotFoundException,
    CarPlateAlreadyExistsException,
    CarStatusNotAssignableException,
    CarVinAlreadyExistsException,
)
from app.errors.document_analysis import (
    AnalysisEntityMismatchException,
    FieldRequiresOwnerException,
    ManualEntryRequiresOwnerException,
    SectionDocumentRequiredException,
)
from app.models.car import Car
from app.models.car_tire import CarTire
from app.models.document_analysis import DocumentAnalysis
from app.repositories.car import CarRepository
from app.schemas.car import (
    AssignedDriverSchema,
    AssociateDetailSchema,
    CarDetailResponseSchema,
    CarIdentitySchema,
    CarInvoiceSectionSchema,
    CarListQuerySchema,
    CarListResponseSchema,
    CarRegistrationRequirementsSchema,
    CarSectionsSchema,
    CarTechnicalSectionSchema,
    CarTireSchema,
    CarUpdateSchema,
    DocumentDetailSchema,
    PaginationSchema,
)
from app.schemas.user import ActionSuccess
from app.services.car_insurance_policy import to_policy_schema
from app.services.document_analysis import (
    DocumentAnalysisService,
    finalize_promotion,
    rollback_promotion,
    section_final_values,
)
from app.services.uploads import verify_new_images
from app.storage import r2
from app.utils.car import legal_owner_error
from app.utils.dates import compute_expiry_status
from app.utils.logging_config import logger

_IDENTITY_DOCUMENT_TYPES = frozenset({DocumentType.CIRCULATION_CARD.value, DocumentType.PLATES.value})
_IDENTITY_FORM_FIELDS = frozenset(
    {
        "make",
        "model",
        "year",
        "color",
        "vin",
        "plate",
        "body_type",
        "engine_type",
        "transmission",
        "engine_serial_number",
        "odometer",
        "doors_number",
        "passengers_number",
        "legal_owner_type",
        "legal_owner_name",
        "legal_owner_surnames",
    },
)

_FINANCING_FIELDS = (
    "is_financed_liquidated",
    "financing_agency",
    "financing_purchase_date",
    "financing_term_months",
    "financing_remaining_amount",
)
_FINANCING_VALUE_FIELDS = (*_FINANCING_FIELDS[1:], "financing_contract_number")
_BATTERY_FIELDS = ("battery_model", "battery_serial_number", "battery_date")


def _section_status(complete: bool) -> CarSectionStatus:
    return CarSectionStatus.COMPLETE if complete else CarSectionStatus.PENDING


def _financing_status(is_financed_liquidated: bool) -> str:
    return "liquidated" if is_financed_liquidated else "financed"


def _missing_financing(values: dict[str, Any]) -> list[str]:
    return [field for field in _FINANCING_FIELDS[1:] if values.get(field) is None]


def _invoice_complete(car: Car, document_types: set[str]) -> bool:
    if car.is_financed_liquidated is None or not car.bill_number:
        return False
    if not car.is_financed_liquidated and _missing_financing({f: getattr(car, f) for f in _FINANCING_FIELDS}):
        return False
    required = CarRegistrationConfig.INVOICE_REQUIRED_DOCUMENTS[_financing_status(car.is_financed_liquidated)]
    return set(required) <= document_types


def car_sections(car: Car, document_types: set[str], tire_positions: set[str]) -> CarSectionsSchema:
    """Return the completeness of each registration section of *car*, given its document types and tire positions."""
    return CarSectionsSchema(
        identity=_section_status(DocumentType.CIRCULATION_CARD.value in document_types),
        invoice=_section_status(_invoice_complete(car, document_types)),
        policies=_section_status(bool(car.insurance_policies)),
        technical=_section_status(
            set(TirePosition) <= tire_positions and all(getattr(car, f) is not None for f in _BATTERY_FIELDS),
        ),
        photos=_section_status(bool(car.agency_image or car.photos)),
    )


class CarService:
    """Car service class."""

    def __init__(self, repository: CarRepository, analysis_service: DocumentAnalysisService):
        """Initialize the car service; the repository and the analysis service share one session."""
        self.repository = repository
        self.analysis_service = analysis_service

    @staticmethod
    def registration_requirements() -> CarRegistrationRequirementsSchema:
        """Return the documents of the invoice section by financing status."""
        return CarRegistrationRequirementsSchema(
            required={status: list(types) for status, types in CarRegistrationConfig.INVOICE_REQUIRED_DOCUMENTS.items()},
            optional={status: list(types) for status, types in CarRegistrationConfig.INVOICE_OPTIONAL_DOCUMENTS.items()},
        )

    def _get_active_car(self, car_id: str) -> Car:
        """Return the car or raise 404 if it does not exist or was soft-deleted."""
        car = self.repository.get_by_id(car_id)
        if not car or car.deleted_at is not None:
            raise CarNotFoundException(car_id)
        return car

    def get_car(self, car_id: str) -> CarDetailResponseSchema:
        """Return the full detail for a single car, or raise 404 if not found."""
        car = self._get_active_car(car_id)

        car_documents = self.repository.get_car_documents(car_id)
        tires = self.repository.get_car_tires(car_id)
        documents = [
            DocumentDetailSchema(
                id=doc.id,
                type=doc.type,
                category=doc.category,
                expiry_date=doc.expiry_date,
                url=r2.generate_document_read_url(doc.url),
                expiry_status=compute_expiry_status(doc.expiry_date),
            )
            for doc in car_documents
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
            unit_billing_value=None if car.unit_billing_value is None else float(car.unit_billing_value),
            bill_number=car.bill_number,
            battery_model=car.battery_model,
            battery_serial_number=car.battery_serial_number,
            battery_date=car.battery_date,
            legal_owner_type=car.legal_owner_type,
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
            tires=[CarTireSchema.model_validate(tire) for tire in tires],
            features=car.features,
            details=car.details,
            agency_image=car.agency_image,
            photos=car.photos,
            archived_at=car.archived_at,
            created_at=car.created_at,
            updated_at=car.updated_at,
            policies=[to_policy_schema(policy) for policy in car.insurance_policies],
            associate=associate,
            documents=documents,
            assigned_driver=assigned_driver,
            sections=car_sections(car, {doc.type for doc in car_documents}, {tire.position for tire in tires}),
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

    def create_identity(self, data: CarIdentitySchema, caller: AuthUser) -> Car:
        """Create a car from its identity section and promote its circulation card (and plates) in one transaction.

        An administrator can only send the document-sourced values read from the circulation card.
        """
        if self.repository.get_by_id(data.id):
            raise CarIdAlreadyExistsException(data.id)
        if self.repository.get_by_vin(data.vin):
            raise CarVinAlreadyExistsException(data.vin)
        if self.repository.get_by_plate(data.plate):
            raise CarPlateAlreadyExistsException(data.plate)
        associate = self.repository.get_associate_by_id(data.associate_id)
        if not associate:
            raise AssociateNotFoundException(data.associate_id)

        requested = [*data.analysis_ids, *data.manual_analysis_ids]
        form_values = data.model_dump(include=_IDENTITY_FORM_FIELDS)
        result = None
        try:
            analyses = self._lock_identity_analyses(requested, form_values, caller, manual=bool(data.manual_analysis_ids))
            car = self.repository.add_car(
                Car(
                    id=data.id,
                    status=CarStatus.AVAILABLE,
                    **form_values,
                    features={},
                    details={"notes": data.notes} if data.notes else {},
                ),
                associate,
            )
            result = self.analysis_service.promote_analyses(
                entity_type=DocumentEntityType.CAR,
                entity_id=car.id,
                analysis_ids=data.analysis_ids,
                manual_analysis_ids=data.manual_analysis_ids,
                allowed_types=set(_IDENTITY_DOCUMENT_TYPES),
                final_values=section_final_values(
                    DocumentEntityType.CAR,
                    analyses.values(),
                    form_values,
                    {document.analysis_id: document.expiry_date for document in data.documents},
                ),
                caller=caller,
            )
            self.repository.commit()
        except Exception as ex:
            self.repository.rollback()
            if result is not None:
                rollback_promotion(result)
            if isinstance(ex, IntegrityError):
                duplicate = self._duplicate_error(ex, data)
                if duplicate is not None:
                    raise duplicate from ex
            raise

        finalize_promotion(result)
        logger.info("Car %s created from its identity section by %s", car.id, caller.username)
        return car

    def _lock_identity_analyses(
        self,
        requested: list[uuid.UUID],
        form_values: dict[str, Any],
        caller: AuthUser,
        *,
        manual: bool,
    ) -> dict[uuid.UUID, DocumentAnalysis]:
        """Lock the analyses of the identity section and check its circulation card and the owner-only values."""
        if manual and caller.role != Role.OWNER:
            raise ManualEntryRequiresOwnerException
        analyses = self.analysis_service.lock_section_analyses(requested)
        cards = [i for i in requested if i in analyses and analyses[i].declared_type == DocumentType.CIRCULATION_CARD]
        if len(cards) != 1:
            raise SectionDocumentRequiredException(DocumentType.CIRCULATION_CARD.value, "identity")
        locked = self.analysis_service.fields_requiring_owner(DocumentEntityType.CAR, form_values, analyses.values(), caller)
        if locked:
            raise FieldRequiresOwnerException(locked)
        return analyses

    def save_invoice_section(self, car_id: str, data: CarInvoiceSectionSchema, caller: AuthUser) -> CarDetailResponseSchema:
        """Save the invoice and financing section of a car and promote its documents in one transaction.

        A liquidated car keeps its financing data as history. A document of a type already linked replaces it
        (plates accumulate). An administrator can only send the values read from the documents or already stored.
        """
        status = _financing_status(data.is_financed_liquidated)
        allowed_types = {
            *CarRegistrationConfig.INVOICE_REQUIRED_DOCUMENTS[status],
            *CarRegistrationConfig.INVOICE_OPTIONAL_DOCUMENTS[status],
        }
        values = data.model_dump(include={"is_financed_liquidated", "bill_number", "unit_billing_value", "agency_color"})
        if not data.is_financed_liquidated:
            values |= data.model_dump(include=set(_FINANCING_VALUE_FIELDS))

        result = None
        replaced_keys: list[str] = []
        try:
            car = self._get_section_car(car_id)
            self._check_financing(values)
            linked = self.repository.get_car_documents(car_id)
            linked_types = {document.type for document in linked}
            analyses = self.analysis_service.lock_validated_section_analyses(
                entity_type=DocumentEntityType.CAR,
                analysis_ids=data.analysis_ids,
                manual_analysis_ids=data.manual_analysis_ids,
                allowed_types=allowed_types,
                caller=caller,
            )
            requested = [*data.analysis_ids, *data.manual_analysis_ids]
            new_types = self._check_invoice_documents(car_id, status, [analyses[i] for i in requested], linked_types)
            self._check_section_owner_fields(values, analyses.values(), caller, car, linked_types)

            for field, value in values.items():
                setattr(car, field, value)
            result = self.analysis_service.promote_analyses(
                entity_type=DocumentEntityType.CAR,
                entity_id=car_id,
                analysis_ids=data.analysis_ids,
                manual_analysis_ids=data.manual_analysis_ids,
                allowed_types=allowed_types,
                final_values=section_final_values(
                    DocumentEntityType.CAR,
                    analyses.values(),
                    values,
                    {document.analysis_id: document.expiry_date for document in data.documents},
                ),
                caller=caller,
            )
            for document in linked:
                if document.type in new_types and document.type != DocumentType.PLATES.value:
                    key = self.repository.unlink_car_document(car_id, document)
                    if key:
                        replaced_keys.append(key)
            self.repository.commit()
        except Exception:
            self.repository.rollback()
            if result is not None:
                rollback_promotion(result)
            raise

        finalize_promotion(result)
        r2.soft_delete_documents_best_effort(replaced_keys)
        logger.info("Invoice section of car %s saved (%s) by %s", car_id, status, caller.username)
        return self.get_car(car_id)

    def save_technical_section(self, car_id: str, data: CarTechnicalSectionSchema) -> CarDetailResponseSchema:
        """Save the four tires and the battery of a car in one transaction."""
        try:
            car = self._get_section_car(car_id)
            tires = {tire.position: tire for tire in self.repository.get_car_tires(car_id)}
            for sent in data.tires:
                tire = tires.get(sent.position.value)
                if tire is None:
                    tire = CarTire(car_id=car_id, position=sent.position.value)
                    self.repository.add_tire(tire)
                tire.brand = sent.brand
                tire.mileage_km = sent.mileage_km
                tire.specification = sent.specification
            car.battery_model = data.battery_model
            car.battery_serial_number = data.battery_serial_number
            car.battery_date = data.battery_date
            self.repository.commit()
        except Exception:
            self.repository.rollback()
            raise
        return self.get_car(car_id)

    def _check_section_owner_fields(
        self,
        values: dict[str, Any],
        analyses: Iterable[DocumentAnalysis],
        caller: AuthUser,
        car: Car,
        linked_types: set[str],
    ) -> None:
        """Raise `field_requires_owner` for the document-sourced values only an owner may save."""
        locked = self.analysis_service.section_fields_requiring_owner(
            DocumentEntityType.CAR,
            values,
            analyses,
            caller,
            car,
            linked_types,
        )
        if locked:
            raise FieldRequiresOwnerException(locked)

    @staticmethod
    def _check_financing(values: dict[str, Any]) -> None:
        """Require the financing data of a financed car."""
        if values["is_financed_liquidated"] is False:
            missing = _missing_financing(values)
            if missing:
                raise CarFinancingDataRequiredException(missing)

    def _get_section_car(self, car_id: str) -> Car:
        """Row-lock the car of a section; 404 when missing or deleted, 400 when archived."""
        car = self.repository.get_by_id_for_update(car_id)
        if not car or car.deleted_at is not None:
            raise CarNotFoundException(car_id)
        if car.status == CarStatus.ARCHIVED:
            raise CarArchivedException(car_id)
        return car

    @staticmethod
    def _check_invoice_documents(
        car_id: str,
        status: str,
        analyses: list[DocumentAnalysis],
        linked_types: set[str],
    ) -> set[str]:
        """Check the documents of the invoice section and return their types."""
        types = [analysis.declared_type for analysis in analyses]
        for doc_type in set(types):
            if doc_type != DocumentType.PLATES.value and types.count(doc_type) > 1:
                raise SectionDocumentRequiredException(doc_type, "invoice")
        for doc_type in CarRegistrationConfig.INVOICE_REQUIRED_DOCUMENTS[status]:
            if doc_type not in types and doc_type not in linked_types:
                raise SectionDocumentRequiredException(doc_type, "invoice")
        for analysis in analyses:
            context = (analysis.result or {}).get("context")
            if context is None and analysis.status != AnalysisStatus.ANALYZED.value:
                continue
            if not context or context.get("entity_type") != DocumentEntityType.CAR.value or context.get("entity_id") != car_id:
                raise AnalysisEntityMismatchException(analysis.id, DocumentEntityType.CAR.value, car_id)
        return set(types)

    @staticmethod
    def _duplicate_error(ex: IntegrityError, data: CarIdentitySchema) -> PegazzoException | None:
        diag = getattr(ex.orig, "diag", None)
        if getattr(diag, "table_name", None) != Car.__tablename__:
            return None
        detail = getattr(diag, "message_detail", None) or ""
        if "(vin)" in detail:
            return CarVinAlreadyExistsException(data.vin)
        if "(plate)" in detail:
            return CarPlateAlreadyExistsException(data.plate)
        if "(id)" in detail:
            return CarIdAlreadyExistsException(data.id)
        return None

    def update_car(self, car_id: str, data: CarUpdateSchema, user_role: str) -> Car:
        """Update a car partially (status excluded), re-validating uniqueness, dates and foreign keys.

        Only an owner can change a document-sourced field (`field_requires_owner`).
        """
        car = self.repository.get_by_id_for_update(car_id)
        if not car or car.deleted_at is not None:
            raise CarNotFoundException(car_id)

        # exclude_unset keeps explicit nulls, which clear the nullable fields (the schema rejects the rest).
        changes = data.model_dump(exclude_unset=True, exclude={"associate_id"})

        locked, changes = protected_changes(user_role, "car", changes, car)
        if locked:
            raise FieldRequiresOwnerException(locked)

        owner_error = legal_owner_error(
            changes.get("legal_owner_type", car.legal_owner_type),
            changes.get("legal_owner_surnames", car.legal_owner_surnames),
        )
        if owner_error:
            raise CarLegalOwnerInvalidException(owner_error)

        new_type = changes.get("legal_owner_type", car.legal_owner_type)
        if new_type != car.legal_owner_type and "legal_owner_name" not in changes:
            raise CarLegalOwnerInvalidException("legalOwnerName is required when legalOwnerType changes")

        if data.vin is not None and self.repository.get_by_vin(data.vin, exclude_id=car.id):
            raise CarVinAlreadyExistsException(data.vin)

        if data.plate is not None and self.repository.get_by_plate(data.plate, exclude_id=car.id):
            raise CarPlateAlreadyExistsException(data.plate)

        associate = None
        if data.associate_id is not None:
            associate = self.repository.get_associate_by_id(data.associate_id)
            if not associate:
                raise AssociateNotFoundException(data.associate_id)

        # Validate the financing fields against the resulting state, not only the ones sent.
        resulting = {f: changes.get(f, getattr(car, f)) for f in _FINANCING_FIELDS}
        if resulting["is_financed_liquidated"] is False:
            missing = _missing_financing(resulting)
            if missing:
                raise CarFinancingDataRequiredException(missing)

        verify_new_images([changes.get("agency_image")], [car.agency_image], ImageEntityType.CAR_AGENCY_IMAGE, car.id)
        verify_new_images(changes.get("photos") or [], car.photos or [], ImageEntityType.CAR_PHOTO, car.id)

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
